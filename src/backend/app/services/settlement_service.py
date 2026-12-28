"""Application service for UC07 (Settlement Plan), UC08 (Confirm Receipt), and UC09 (VietQR)."""

from __future__ import annotations

import logging
import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

from app.adapters.image_store import (
    IImageStore,
    ImageValidationError,
    StoredObject,
    build_object_key,
    validate_image_upload,
)
from app.adapters.vietqr import (
    MAX_VND_AMOUNT_DIGITS,
    VIETNAM_BANKS,
    IQrGenerator,
    VietQRAdapter,
    VietQRResult,
    format_transfer_memo,
    render_vietqr_png_data_uri,
    render_vietqr_svg,
    validate_account_number,
    validate_bank_bin,
)
from app.db.enums import LedgerEntryType, MemberStatus, PaymentStatus
from app.db.models import Attachment, BankAccount, LedgerEntry, Payment, Room, RoomMember, User
from app.db.unit_of_work import UnitOfWork, UnitOfWorkFactory
from app.repositories.payment_repository import PaymentRepository
from app.services.debt_engine import simplify_debts
from app.services.errors import ConflictError, NotFoundError, PermissionDeniedError, ValidationError
from app.services.scheduler_service import sync_room_debt_timers_in_uow

logger = logging.getLogger(__name__)

_MIME_TO_EXTENSION: dict[str, str] = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
}
_MAX_ACCOUNT_NAME_LENGTH = 128
_MAX_TRANSACTION_REF_LENGTH = 128
_MAX_DISPUTE_NOTE_LENGTH = 1000


@dataclass(frozen=True, slots=True)
class BankAccountInfo:
    id: uuid.UUID
    bank_bin: str
    bank_code: str
    bank_name: str
    account_number: str
    account_name: str
    is_default: bool
    created_at: datetime


@dataclass(frozen=True, slots=True)
class SettlementMemberBalance:
    member_id: uuid.UUID
    telegram_user_id: int
    display_name: str
    amount: int


@dataclass(frozen=True, slots=True)
class SettlementSuggestedTransfer:
    from_member_id: uuid.UUID
    from_name: str
    to_member_id: uuid.UUID
    to_name: str
    amount: int
    recipient_has_bank_account: bool


@dataclass(frozen=True, slots=True)
class PendingPaymentSummary:
    payment_id: uuid.UUID
    payer_member_id: uuid.UUID
    payer_name: str
    recipient_member_id: uuid.UUID
    recipient_name: str
    amount: int
    status: PaymentStatus
    reference_code: str
    transaction_ref: str | None
    dispute_note: str | None
    proof_attachment_id: uuid.UUID | None
    paid_at: datetime | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class SettlementPlan:
    room_id: uuid.UUID
    room_name: str
    telegram_chat_id: int
    viewer_member_id: uuid.UUID
    balances: tuple[SettlementMemberBalance, ...]
    suggested_transfers: tuple[SettlementSuggestedTransfer, ...]
    pending_payments: tuple[PendingPaymentSummary, ...]
    unconfirmed_expense_count: int
    is_settled: bool
    generated_at: datetime


@dataclass(frozen=True, slots=True)
class PaymentDetail:
    payment_id: uuid.UUID
    room_id: uuid.UUID
    payer_member_id: uuid.UUID
    payer_name: str
    payer_telegram_user_id: int
    recipient_member_id: uuid.UUID
    recipient_name: str
    recipient_telegram_user_id: int
    bank_account_id: uuid.UUID | None
    bank_bin: str | None
    bank_code: str | None
    bank_name: str | None
    account_number: str | None
    account_name: str | None
    amount: int
    reference_code: str
    vietqr_payload: str
    vietqr_svg: str
    vietqr_png_data_uri: str | None
    status: PaymentStatus
    proof_attachment_id: uuid.UUID | None
    transaction_ref: str | None
    dispute_note: str | None
    paid_at: datetime | None
    received_at: datetime | None
    cancelled_at: datetime | None
    cancelled_by_member_id: uuid.UUID | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class WrongBankNotice:
    payment: PaymentDetail
    notice: str


class PaymentNotifier(Protocol):
    """Outbound messages about payment status changes (UC08)."""

    async def notify_payment_status(
        self,
        *,
        chat_id: int,
        room_name: str,
        payment: PaymentDetail,
        proof: bytes | None = None,
    ) -> None: ...


class SettlementService:
    """Manages user bank accounts, UC07 settlement plans, and UC08/UC09 VietQR payments."""

    def __init__(
        self,
        uow_factory: UnitOfWorkFactory = UnitOfWork,
        qr_generator: IQrGenerator | None = None,
        image_store: IImageStore | None = None,
        notifier: PaymentNotifier | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._qr_generator: IQrGenerator = qr_generator or VietQRAdapter()
        self._image_store = image_store
        self._notifier = notifier

    # --- Bank accounts -------------------------------------------------------

    async def list_bank_accounts(self, telegram_user_id: int) -> list[BankAccountInfo]:
        async with self._uow_factory() as uow:
            user = await uow.rooms.get_user_by_telegram_id(telegram_user_id)
            if user is None:
                return []
            accounts = await _payments(uow).list_bank_accounts_by_user(user.id)
            return [_to_bank_account_info(acc, user.default_bank_account_id) for acc in accounts]

    async def add_bank_account(
        self,
        telegram_user_id: int,
        bank_bin: str,
        account_number: str,
        account_name: str,
        *,
        set_default: bool = True,
    ) -> BankAccountInfo:
        validated_bin, validated_account, cleaned_name = _validate_bank_inputs(
            bank_bin, account_number, account_name
        )

        async with self._uow_factory() as uow:
            user = await _require_user(uow, telegram_user_id)
            repo = _payments(uow)
            account = BankAccount(
                user_id=user.id,
                bank_bin=validated_bin,
                account_number=validated_account,
                account_name=cleaned_name,
            )
            await repo.add_bank_account(account)
            if set_default:
                await repo.set_user_default_bank_account(user.id, account.id)
                default_id = account.id
            else:
                default_id = user.default_bank_account_id
            await uow.commit()
            return _to_bank_account_info(account, default_id)

    async def set_default_bank_account(
        self, telegram_user_id: int, bank_account_id: uuid.UUID
    ) -> BankAccountInfo:
        async with self._uow_factory() as uow:
            user = await _require_user(uow, telegram_user_id)
            repo = _payments(uow)
            account = await _require_owned_bank_account(repo, user, bank_account_id)
            await repo.set_user_default_bank_account(user.id, account.id)
            await uow.commit()
            return _to_bank_account_info(account, account.id)

    async def delete_bank_account(
        self, telegram_user_id: int, bank_account_id: uuid.UUID
    ) -> None:
        async with self._uow_factory() as uow:
            user = await _require_user(uow, telegram_user_id)
            repo = _payments(uow)
            account = await _require_owned_bank_account(repo, user, bank_account_id)
            if user.default_bank_account_id == account.id:
                await repo.set_user_default_bank_account(user.id, None)
            await repo.delete_bank_account(account)
            await uow.commit()

    # --- UC07 Enhanced Settlement Plan ---------------------------------------

    async def get_settlement_plan(
        self, telegram_chat_id: int, telegram_user_id: int
    ) -> SettlementPlan:
        async with self._uow_factory() as uow:
            room, viewer = await _load_room_and_member(uow, telegram_chat_id, telegram_user_id)
            if viewer.status == MemberStatus.LEFT:
                raise PermissionDeniedError("Bạn đã rời phòng.")
            net = await uow.ledger.net_balances(room.id)
            repo = _payments(uow)
            in_flight = await repo.list_in_flight_payments_for_room(room.id)
            unconfirmed_count = await repo.count_unconfirmed_expenses(room.id)

        members_by_id = {member.id: member for member in room.members}
        balances = sorted(
            (
                SettlementMemberBalance(
                    member_id=member.id,
                    telegram_user_id=member.user.telegram_user_id,
                    display_name=member.user.display_name,
                    amount=net.get(member.id, 0),
                )
                for member in room.members
            ),
            key=lambda item: (-item.amount, item.display_name.casefold(), str(item.member_id)),
        )

        working_balances = _without_in_flight(
            {item.member_id: item.amount for item in balances}, in_flight
        )

        names = {member.id: member.user.display_name for member in room.members}
        suggested_transfers = tuple(
            SettlementSuggestedTransfer(
                from_member_id=t.debtor,
                from_name=names.get(t.debtor, "Thành viên"),
                to_member_id=t.creditor,
                to_name=names.get(t.creditor, "Thành viên"),
                amount=t.amount,
                recipient_has_bank_account=(
                    creditor.user.default_bank_account_id is not None
                    if (creditor := members_by_id.get(t.creditor)) is not None
                    else False
                ),
            )
            for t in simplify_debts(working_balances)
        )

        pending_payments = tuple(
            PendingPaymentSummary(
                payment_id=p.id,
                payer_member_id=p.payer_member_id,
                payer_name=names.get(p.payer_member_id, "Thành viên"),
                recipient_member_id=p.recipient_member_id,
                recipient_name=names.get(p.recipient_member_id, "Thành viên"),
                amount=p.amount,
                status=p.status,
                reference_code=p.reference_code,
                transaction_ref=p.transaction_ref,
                dispute_note=p.dispute_note,
                proof_attachment_id=p.proof_attachment_id,
                paid_at=p.paid_at,
                created_at=p.created_at,
            )
            for p in in_flight
        )

        is_settled = all(item.amount == 0 for item in balances) and not pending_payments
        return SettlementPlan(
            room_id=room.id,
            room_name=room.name,
            telegram_chat_id=room.telegram_chat_id,
            viewer_member_id=viewer.id,
            balances=tuple(balances),
            suggested_transfers=suggested_transfers,
            pending_payments=pending_payments,
            unconfirmed_expense_count=unconfirmed_count,
            is_settled=is_settled,
            generated_at=datetime.now(UTC),
        )

    # --- UC08 + UC09 Payment Lifecycle ---------------------------------------

    async def create_payment(
        self,
        chat_id: int,
        payer_tg_id: int,
        recipient_member_id: uuid.UUID,
        amount: int,
    ) -> PaymentDetail:
        _validate_payment_amount(amount)

        async with self._uow_factory() as uow:
            room, payer = await _load_room_and_member(uow, chat_id, payer_tg_id, lock_room=True)
            if payer.status == MemberStatus.LEFT:
                raise PermissionDeniedError("Bạn đã rời phòng.")

            recipient = next((m for m in room.members if m.id == recipient_member_id), None)
            if recipient is None:
                raise NotFoundError("Không tìm thấy người nhận tiền trong phòng này.")
            if recipient.id == payer.id:
                raise ValidationError("Không thể tự tạo thanh toán cho chính mình.")
            if recipient.status == MemberStatus.LEFT:
                raise ValidationError("Người nhận đã rời phòng.")

            repo = _payments(uow)
            outstanding = await _outstanding_balances(uow, repo, room)
            _ensure_covers_debt(
                amount, min(-outstanding.get(payer.id, 0), outstanding.get(recipient.id, 0))
            )
            bank_account = await _require_recipient_bank_account(repo, recipient)

            payment_id = uuid.uuid4()
            memo = format_transfer_memo(
                room.name,
                payer.user.display_name,
                recipient.user.display_name,
                payment_id.hex[:6].upper(),
            )
            try:
                qr = self._qr_generator.generate(
                    bank_bin=bank_account.bank_bin,
                    account_number=bank_account.account_number,
                    amount=amount,
                    memo=memo,
                    account_name=bank_account.account_name,
                )
            except ValueError as exc:
                raise ValidationError(str(exc)) from exc

            payment = Payment(
                id=payment_id,
                room_id=room.id,
                payer_member_id=payer.id,
                recipient_member_id=recipient.id,
                bank_account_id=bank_account.id,
                amount=amount,
                reference_code=memo,
                vietqr_payload=qr.payload,
                status=PaymentStatus.PENDING,
            )
            await repo.add_payment(payment)
            await uow.commit()
            return _build_payment_detail(
                payment,
                payer=payer,
                recipient=recipient,
                bank_account=bank_account,
                qr_result=qr,
            )

    async def get_payment(
        self, payment_id: uuid.UUID, chat_id: int, actor_tg_id: int
    ) -> PaymentDetail:
        async with self._uow_factory() as uow:
            room, _ = await _load_room_and_member(uow, chat_id, actor_tg_id)
            repo = _payments(uow)
            payment = await _require_room_payment(repo, payment_id, room.id)
            return await _load_payment_detail(repo, room, payment)

    async def report_wrong_bank_details(
        self, payment_id: uuid.UUID, chat_id: int, payer_tg_id: int
    ) -> WrongBankNotice:
        async with self._uow_factory() as uow:
            room, payer = await _load_room_and_member(uow, chat_id, payer_tg_id)
            repo = _payments(uow)
            payment = await _require_room_payment(repo, payment_id, room.id, for_update=True)
            if payment.payer_member_id != payer.id:
                raise PermissionDeniedError("Chỉ người chuyển tiền mới có thể báo sai tài khoản.")
            if payment.status != PaymentStatus.PENDING:
                raise ConflictError(
                    "Chỉ có thể báo sai tài khoản khi thanh toán đang ở trạng thái chờ chuyển."
                )

            now = datetime.now(UTC)
            payment.status = PaymentStatus.CANCELLED
            payment.cancelled_at = now
            payment.cancelled_by_member_id = payer.id
            payment.dispute_note = "Thông tin ngân hàng người nhận chưa chính xác."
            await uow.commit()

            detail = await _load_payment_detail(repo, room, payment)
            notice = (
                f"Đã hủy thanh toán. Vui lòng nhắc {detail.recipient_name} "
                "kiểm tra và cập nhật lại thông tin tài khoản ngân hàng."
            )
            return WrongBankNotice(payment=detail, notice=notice)

    async def mark_paid(
        self,
        payment_id: uuid.UUID,
        chat_id: int,
        payer_tg_id: int,
        *,
        proof_bytes: bytes | None = None,
        proof_content_type: str | None = None,
    ) -> PaymentDetail:
        proof: StoredObject | None = None
        if proof_bytes is not None:
            # The upload can be slow, so it runs before the transaction that locks the room.
            async with self._uow_factory() as uow:
                room, _, _ = await _load_reportable_payment(uow, payment_id, chat_id, payer_tg_id)
                room_id = room.id
            proof = await self._store_proof(room_id, proof_bytes, proof_content_type)

        try:
            async with self._uow_factory() as uow:
                room, payer, payment = await _load_reportable_payment(
                    uow, payment_id, chat_id, payer_tg_id, for_update=True
                )
                repo = _payments(uow)
                if proof is not None:
                    attachment = Attachment(
                        room_id=room.id,
                        uploaded_by_member_id=payer.id,
                        object_key=proof.object_key,
                        content_type=proof.content_type,
                        size_bytes=proof.size_bytes,
                        sha256_hash=proof.sha256_hash,
                    )
                    await repo.add_attachment(attachment)
                    payment.proof_attachment_id = attachment.id
                payment.status = PaymentStatus.PAID
                payment.paid_at = datetime.now(UTC)
                await uow.commit()
                proof = None  # The saved payment owns the image from here on.
                return await _load_payment_detail(repo, room, payment)
        except Exception:
            if proof is not None and self._image_store is not None:
                await self._image_store.delete(proof.object_key)
            raise

    async def _store_proof(
        self, room_id: uuid.UUID, data: bytes, content_type: str | None
    ) -> StoredObject:
        if not content_type or not content_type.strip():
            raise ValidationError("Content-Type của ảnh chứng từ là bắt buộc.")
        try:
            normalized_mime = validate_image_upload(data, content_type)
        except ImageValidationError as exc:
            raise ValidationError(str(exc)) from exc
        if self._image_store is None:
            raise ValidationError("Chức năng lưu ảnh chứng từ chưa được cấu hình.")
        extension = _MIME_TO_EXTENSION[normalized_mime]
        object_key = build_object_key(str(room_id), "payment_proofs", extension)
        return await self._image_store.put(object_key, data, normalized_mime)

    async def cancel_payment_report(
        self, payment_id: uuid.UUID, chat_id: int, payer_tg_id: int
    ) -> PaymentDetail:
        async with self._uow_factory() as uow:
            room, payer = await _load_room_and_member(uow, chat_id, payer_tg_id)
            repo = _payments(uow)
            payment = await _require_room_payment(repo, payment_id, room.id, for_update=True)
            if payment.payer_member_id != payer.id:
                raise PermissionDeniedError("Chỉ người chuyển tiền mới có thể hủy báo đã chuyển.")
            if payment.status not in {PaymentStatus.PENDING, PaymentStatus.PAID}:
                raise ConflictError("Chỉ có thể hủy thanh toán ở trạng thái PENDING hoặc PAID.")

            now = datetime.now(UTC)
            payment.status = PaymentStatus.CANCELLED
            payment.cancelled_at = now
            payment.cancelled_by_member_id = payer.id
            await sync_room_debt_timers_in_uow(uow, room.id, now)
            await uow.commit()
            return await _load_payment_detail(repo, room, payment)

    async def confirm_received(
        self, payment_id: uuid.UUID, chat_id: int, recipient_tg_id: int
    ) -> PaymentDetail:
        async with self._uow_factory() as uow:
            # Locked so that a payment moving from in-flight to the ledger is never missed by
            # a concurrent report that reads both.
            room, recipient = await _load_room_and_member(
                uow, chat_id, recipient_tg_id, lock_room=True
            )
            repo = _payments(uow)
            payment = await _require_room_payment(repo, payment_id, room.id, for_update=True)
            if payment.recipient_member_id != recipient.id:
                raise PermissionDeniedError("Chỉ người nhận tiền mới có quyền xác nhận đã nhận.")
            if payment.status not in {PaymentStatus.PAID, PaymentStatus.UNDER_REVIEW}:
                raise ConflictError("Thanh toán chưa được đánh dấu đã chuyển hoặc đã xử lý xong.")

            now = datetime.now(UTC)
            payment.status = PaymentStatus.RECEIVED
            payment.received_at = now

            # Double-entry settlement: debtor (+amount toward 0), creditor (-amount toward 0).
            await uow.ledger.append_many(
                (
                    LedgerEntry(
                        room_id=room.id,
                        member_id=payment.payer_member_id,
                        entry_type=LedgerEntryType.SETTLEMENT,
                        payment_id=payment.id,
                        amount_delta=payment.amount,
                        effective_at=now,
                    ),
                    LedgerEntry(
                        room_id=room.id,
                        member_id=payment.recipient_member_id,
                        entry_type=LedgerEntryType.SETTLEMENT,
                        payment_id=payment.id,
                        amount_delta=-payment.amount,
                        effective_at=now,
                    ),
                )
            )

            net = await uow.ledger.net_balances(room.id)
            members_by_id = {m.id: m for m in room.members}
            for member_id in (payment.payer_member_id, payment.recipient_member_id):
                member = members_by_id.get(member_id)
                if member is None:
                    continue
                if net.get(member_id, 0) >= 0:
                    member.debt_since = None
                    member.debt_reminder_stage = 0

            await sync_room_debt_timers_in_uow(uow, room.id, now)
            await uow.commit()
            return await _load_payment_detail(repo, room, payment)

    async def mark_not_received(
        self,
        payment_id: uuid.UUID,
        chat_id: int,
        recipient_tg_id: int,
        note: str | None = None,
    ) -> PaymentDetail:
        cleaned_note = _clean_optional_note(note, _MAX_DISPUTE_NOTE_LENGTH, "Ghi chú")
        async with self._uow_factory() as uow:
            room, recipient = await _load_room_and_member(uow, chat_id, recipient_tg_id)
            repo = _payments(uow)
            payment = await _require_room_payment(repo, payment_id, room.id, for_update=True)
            if payment.recipient_member_id != recipient.id:
                raise PermissionDeniedError("Chỉ người nhận tiền mới có thể báo chưa nhận được.")
            if payment.status != PaymentStatus.PAID:
                raise ConflictError(
                    "Chỉ có thể báo chưa nhận khi thanh toán đang ở trạng thái PAID."
                )

            payment.status = PaymentStatus.UNDER_REVIEW
            payment.dispute_note = cleaned_note
            await uow.commit()
            return await _load_payment_detail(repo, room, payment)

    async def submit_transaction_ref(
        self,
        payment_id: uuid.UUID,
        chat_id: int,
        payer_tg_id: int,
        transaction_ref: str,
    ) -> PaymentDetail:
        cleaned_ref = transaction_ref.strip() if isinstance(transaction_ref, str) else ""
        if not cleaned_ref:
            raise ValidationError("Mã giao dịch không được để trống.")
        if len(cleaned_ref) > _MAX_TRANSACTION_REF_LENGTH:
            raise ValidationError(
                f"Mã giao dịch không được vượt quá {_MAX_TRANSACTION_REF_LENGTH} ký tự."
            )

        async with self._uow_factory() as uow:
            room, payer = await _load_room_and_member(uow, chat_id, payer_tg_id)
            repo = _payments(uow)
            payment = await _require_room_payment(repo, payment_id, room.id, for_update=True)
            if payment.payer_member_id != payer.id:
                raise PermissionDeniedError("Chỉ người chuyển tiền mới có thể gửi mã giao dịch.")
            if payment.status != PaymentStatus.UNDER_REVIEW:
                raise ConflictError(
                    "Chỉ có thể bổ sung mã giao dịch khi thanh toán đang ở trạng thái UNDER_REVIEW."
                )

            payment.transaction_ref = cleaned_ref
            await uow.commit()
            return await _load_payment_detail(repo, room, payment)

    async def cancel_under_review(
        self,
        payment_id: uuid.UUID,
        chat_id: int,
        actor_tg_id: int,
        note: str | None = None,
    ) -> PaymentDetail:
        cleaned_note = _clean_optional_note(note, _MAX_DISPUTE_NOTE_LENGTH, "Ghi chú")
        async with self._uow_factory() as uow:
            room, actor = await _load_room_and_member(uow, chat_id, actor_tg_id)
            repo = _payments(uow)
            payment = await _require_room_payment(repo, payment_id, room.id, for_update=True)
            if actor.id not in {payment.payer_member_id, payment.recipient_member_id}:
                raise PermissionDeniedError(
                    "Chỉ người chuyển hoặc người nhận mới có quyền hủy thanh toán đang đối soát."
                )
            if payment.status != PaymentStatus.UNDER_REVIEW:
                raise ConflictError("Thanh toán không ở trạng thái UNDER_REVIEW.")

            now = datetime.now(UTC)
            payment.status = PaymentStatus.CANCELLED
            payment.cancelled_at = now
            payment.cancelled_by_member_id = actor.id
            if cleaned_note is not None:
                payment.dispute_note = cleaned_note
            await sync_room_debt_timers_in_uow(uow, room.id, now)
            await uow.commit()
            return await _load_payment_detail(repo, room, payment)

    async def cancel_payment(
        self,
        payment_id: uuid.UUID,
        chat_id: int,
        actor_tg_id: int,
        note: str | None = None,
    ) -> PaymentDetail:
        """Unified cancellation helper for API routes supporting PENDING, PAID, and UNDER_REVIEW."""

        async with self._uow_factory() as uow:
            room, actor = await _load_room_and_member(uow, chat_id, actor_tg_id)
            repo = _payments(uow)
            payment = await _require_room_payment(repo, payment_id, room.id, for_update=True)
            if payment.status == PaymentStatus.UNDER_REVIEW:
                if actor.id not in {payment.payer_member_id, payment.recipient_member_id}:
                    raise PermissionDeniedError(
                        "Chỉ người chuyển hoặc người nhận mới có quyền hủy "
                        "thanh toán đang đối soát."
                    )
                cleaned_note = _clean_optional_note(note, _MAX_DISPUTE_NOTE_LENGTH, "Ghi chú")
                if cleaned_note is not None:
                    payment.dispute_note = cleaned_note
            elif payment.status in {PaymentStatus.PENDING, PaymentStatus.PAID}:
                if payment.payer_member_id != actor.id:
                    raise PermissionDeniedError(
                        "Chỉ người chuyển tiền mới có thể hủy báo đã chuyển."
                    )
            else:
                raise ConflictError("Thanh toán này không thể hủy ở trạng thái hiện tại.")

            now = datetime.now(UTC)
            payment.status = PaymentStatus.CANCELLED
            payment.cancelled_at = now
            payment.cancelled_by_member_id = actor.id
            await sync_room_debt_timers_in_uow(uow, room.id, now)
            await uow.commit()
            return await _load_payment_detail(repo, room, payment)

    async def notify_status(self, chat_id: int, payment: PaymentDetail) -> None:
        """Tell the parties about a saved status change. A failure never affects the payment."""

        if self._notifier is None:
            return
        try:
            async with self._uow_factory() as uow:
                room = await uow.rooms.get_room_by_chat_id(chat_id)
                attachment = (
                    await _payments(uow).get_attachment(payment.proof_attachment_id)
                    if payment.status == PaymentStatus.PAID and payment.proof_attachment_id
                    else None
                )
                room_name = room.name if room is not None else ""
                proof_key = attachment.object_key if attachment is not None else None
            await self._notifier.notify_payment_status(
                chat_id=chat_id,
                room_name=room_name,
                payment=payment,
                proof=await self._load_proof(proof_key),
            )
        except Exception:
            logger.exception("Payment notification failed (%s)", payment.payment_id)

    async def _load_proof(self, object_key: str | None) -> bytes | None:
        if object_key is None or self._image_store is None:
            return None
        try:
            data, _ = await self._image_store.get(object_key)
        except Exception:
            logger.exception("Payment proof could not be loaded; notifying without it")
            return None
        return data


# --- Helpers -----------------------------------------------------------------


def _payments(uow: UnitOfWork) -> PaymentRepository:
    existing = getattr(uow, "payments", None)
    if existing is not None:
        return existing
    session = uow._require_session() if hasattr(uow, "_require_session") else uow._session
    return PaymentRepository(session)


def _validate_bank_inputs(
    bank_bin: str, account_number: str, account_name: str
) -> tuple[str, str, str]:
    try:
        validated_bin = validate_bank_bin(bank_bin, require_known=True)
        validated_account = validate_account_number(account_number)
    except ValueError as exc:
        raise ValidationError(str(exc)) from exc

    if not isinstance(account_name, str) or not account_name.strip():
        raise ValidationError("Tên chủ tài khoản không được để trống.")
    cleaned_name = account_name.strip()
    if len(cleaned_name) > _MAX_ACCOUNT_NAME_LENGTH:
        raise ValidationError(
            f"Tên chủ tài khoản không được vượt quá {_MAX_ACCOUNT_NAME_LENGTH} ký tự."
        )
    return validated_bin, validated_account, cleaned_name


def _validate_payment_amount(amount: int) -> None:
    if isinstance(amount, bool) or not isinstance(amount, int) or amount <= 0:
        raise ValidationError("Số tiền thanh toán phải là số nguyên dương (VND).")
    if len(str(amount)) > MAX_VND_AMOUNT_DIGITS:
        raise ValidationError(f"Số tiền vượt quá tối đa {MAX_VND_AMOUNT_DIGITS} chữ số.")


def _clean_optional_note(note: str | None, max_len: int, label: str) -> str | None:
    if note is None:
        return None
    if not isinstance(note, str):
        raise ValidationError(f"{label} phải là chuỗi ký tự.")
    cleaned = note.strip()
    if not cleaned:
        return None
    if len(cleaned) > max_len:
        raise ValidationError(f"{label} không được vượt quá {max_len} ký tự.")
    return cleaned


def _to_bank_account_info(
    account: BankAccount, default_bank_account_id: uuid.UUID | None
) -> BankAccountInfo:
    bank = VIETNAM_BANKS.get(account.bank_bin)
    return BankAccountInfo(
        id=account.id,
        bank_bin=account.bank_bin,
        bank_code=bank.code if bank is not None else account.bank_bin,
        bank_name=bank.short_name if bank is not None else account.bank_bin,
        account_number=account.account_number,
        account_name=account.account_name,
        is_default=account.id == default_bank_account_id,
        created_at=account.created_at,
    )


async def _require_user(uow: UnitOfWork, telegram_user_id: int) -> User:
    user = await uow.rooms.get_user_by_telegram_id(telegram_user_id)
    if user is None:
        raise NotFoundError("Không tìm thấy tài khoản người dùng.")
    return user


async def _require_owned_bank_account(
    repo: PaymentRepository, user: User, bank_account_id: uuid.UUID
) -> BankAccount:
    account = await repo.get_bank_account(bank_account_id)
    if account is None:
        raise NotFoundError("Không tìm thấy tài khoản ngân hàng.")
    if account.user_id != user.id:
        raise PermissionDeniedError("Bạn không có quyền thao tác tài khoản ngân hàng này.")
    return account


def _without_in_flight(
    net: Mapping[uuid.UUID, int], in_flight: Iterable[Payment]
) -> dict[uuid.UUID, int]:
    """Net balances as if every reported but unsettled payment had already been received."""

    balances = dict(net)
    for payment in in_flight:
        balances[payment.payer_member_id] = (
            balances.get(payment.payer_member_id, 0) + payment.amount
        )
        balances[payment.recipient_member_id] = (
            balances.get(payment.recipient_member_id, 0) - payment.amount
        )
    return balances


async def _outstanding_balances(
    uow: UnitOfWork, repo: PaymentRepository, room: Room
) -> dict[uuid.UUID, int]:
    return _without_in_flight(
        await uow.ledger.net_balances(room.id),
        await repo.list_in_flight_payments_for_room(room.id),
    )


def _ensure_covers_debt(amount: int, outstanding: int) -> None:
    """One debt is settled at most once: a payment never exceeds what is still owed (BR07)."""

    if outstanding <= 0:
        raise ConflictError(
            "Khoản nợ này đã được thanh toán hoặc đang chờ xác nhận.", code="NO_OUTSTANDING_DEBT"
        )
    if amount > outstanding:
        raise ConflictError(
            f"Khoản nợ hiện chỉ còn {outstanding:,}đ. Hãy mở lại thanh toán.",
            code="EXCEEDS_OUTSTANDING_DEBT",
        )


async def _load_reportable_payment(
    uow: UnitOfWork,
    payment_id: uuid.UUID,
    chat_id: int,
    payer_tg_id: int,
    *,
    for_update: bool = False,
) -> tuple[Room, RoomMember, Payment]:
    """The payment, if this member can report it as paid now."""

    room, payer = await _load_room_and_member(uow, chat_id, payer_tg_id, lock_room=for_update)
    repo = _payments(uow)
    payment = await _require_room_payment(repo, payment_id, room.id, for_update=for_update)
    if payment.payer_member_id != payer.id:
        raise PermissionDeniedError("Chỉ người chuyển tiền mới có thể xác nhận đã chuyển.")
    if payment.status != PaymentStatus.PENDING:
        raise ConflictError("Thanh toán này không còn ở trạng thái chờ chuyển.")
    # Another payment may have covered this debt since the QR code was opened (BR07).
    # Only the payer's side is checked: the money may already have reached the recipient.
    outstanding = await _outstanding_balances(uow, repo, room)
    _ensure_covers_debt(payment.amount, -outstanding.get(payer.id, 0))
    return room, payer, payment


async def _load_room_and_member(
    uow: UnitOfWork, telegram_chat_id: int, telegram_user_id: int, *, lock_room: bool = False
) -> tuple[Room, RoomMember]:
    room = await uow.rooms.get_room_by_chat_id(telegram_chat_id, for_update=lock_room)
    if room is None:
        raise NotFoundError("Không tìm thấy phòng.")
    member = next((m for m in room.members if m.user.telegram_user_id == telegram_user_id), None)
    if member is None:
        raise PermissionDeniedError("Bạn không thuộc phòng này.")
    return room, member


async def _require_room_payment(
    repo: PaymentRepository,
    payment_id: uuid.UUID,
    room_id: uuid.UUID,
    *,
    for_update: bool = False,
) -> Payment:
    payment = await repo.get_payment(payment_id, for_update=for_update)
    if payment is None or payment.room_id != room_id:
        raise NotFoundError("Không tìm thấy giao dịch thanh toán.")
    return payment


async def _require_recipient_bank_account(
    repo: PaymentRepository, recipient: RoomMember
) -> BankAccount:
    default_id = recipient.user.default_bank_account_id
    if default_id is None:
        raise ValidationError(
            f"{recipient.user.display_name} chưa thêm tài khoản ngân hàng nhận tiền. "
            "Hãy nhắc họ thêm tài khoản ngân hàng trong Mini App.",
            code="RECIPIENT_NO_BANK_ACCOUNT",
        )
    bank_account = await repo.get_bank_account(default_id)
    if bank_account is None:
        raise ValidationError(
            f"{recipient.user.display_name} chưa có tài khoản ngân hàng hợp lệ. "
            "Hãy nhắc họ cập nhật tài khoản ngân hàng trong Mini App.",
            code="RECIPIENT_NO_BANK_ACCOUNT",
        )
    return bank_account


async def _load_payment_detail(
    repo: PaymentRepository, room: Room, payment: Payment
) -> PaymentDetail:
    members_by_id = {m.id: m for m in room.members}
    payer = members_by_id[payment.payer_member_id]
    recipient = members_by_id[payment.recipient_member_id]
    bank_account = (
        await repo.get_bank_account(payment.bank_account_id)
        if payment.bank_account_id is not None
        else None
    )
    return _build_payment_detail(
        payment,
        payer=payer,
        recipient=recipient,
        bank_account=bank_account,
    )


def _build_payment_detail(
    payment: Payment,
    *,
    payer: RoomMember,
    recipient: RoomMember,
    bank_account: BankAccount | None,
    qr_result: VietQRResult | None = None,
) -> PaymentDetail:
    bank_info = VIETNAM_BANKS.get(bank_account.bank_bin) if bank_account is not None else None
    svg = qr_result.svg if qr_result is not None else render_vietqr_svg(payment.vietqr_payload)
    png_data_uri = (
        qr_result.png_data_uri
        if qr_result is not None
        else render_vietqr_png_data_uri(payment.vietqr_payload)
    )
    return PaymentDetail(
        payment_id=payment.id,
        room_id=payment.room_id,
        payer_member_id=payment.payer_member_id,
        payer_name=payer.user.display_name,
        payer_telegram_user_id=payer.user.telegram_user_id,
        recipient_member_id=payment.recipient_member_id,
        recipient_name=recipient.user.display_name,
        recipient_telegram_user_id=recipient.user.telegram_user_id,
        bank_account_id=payment.bank_account_id,
        bank_bin=bank_account.bank_bin if bank_account is not None else None,
        bank_code=(
            bank_info.code
            if bank_info is not None
            else (bank_account.bank_bin if bank_account is not None else None)
        ),
        bank_name=(
            bank_info.short_name
            if bank_info is not None
            else (bank_account.bank_bin if bank_account is not None else None)
        ),
        account_number=bank_account.account_number if bank_account is not None else None,
        account_name=bank_account.account_name if bank_account is not None else None,
        amount=payment.amount,
        reference_code=payment.reference_code,
        vietqr_payload=payment.vietqr_payload,
        vietqr_svg=svg,
        vietqr_png_data_uri=png_data_uri,
        status=payment.status,
        proof_attachment_id=payment.proof_attachment_id,
        transaction_ref=payment.transaction_ref,
        dispute_note=payment.dispute_note,
        paid_at=payment.paid_at,
        received_at=payment.received_at,
        cancelled_at=payment.cancelled_at,
        cancelled_by_member_id=payment.cancelled_by_member_id,
        created_at=payment.created_at,
    )
