"""Room settings, custom categories (UC12), window voting (UC13/UC15), and BR09/BR12."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.exc import IntegrityError

from app.core.config import DurationSettings, get_duration_settings
from app.db.enums import (
    MemberRole,
    MemberStatus,
    PlanType,
    WindowRequestStatus,
    WindowVoteStatus,
)
from app.db.models import (
    Category,
    Expense,
    Payment,
    Room,
    RoomMember,
    WindowChangeAgreement,
    WindowChangeRequest,
    WindowVote,
    WindowVoteBallot,
    WindowVoteProposal,
)
from app.db.unit_of_work import UnitOfWork, UnitOfWorkFactory
from app.repositories.window_vote_repository import WindowVoteRepository
from app.services.durations import validate_review_window
from app.services.errors import (
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    ValidationError,
)

MAX_ACTIVE_CUSTOM_CATEGORIES = 20
CATEGORY_NAME_MIN_LEN = 2
CATEGORY_NAME_MAX_LEN = 30


@dataclass(frozen=True, slots=True)
class UserRoomSummary:
    room_id: uuid.UUID
    telegram_chat_id: int
    name: str
    role: MemberRole
    plan_type: PlanType
    review_timeout_minutes: int | None
    scans_remaining: int
    joined_at: datetime


@dataclass(frozen=True, slots=True)
class RoomMemberSummary:
    member_id: uuid.UUID
    user_id: uuid.UUID
    telegram_user_id: int
    display_name: str
    username: str | None
    role: MemberRole
    status: MemberStatus
    joined_at: datetime
    left_at: datetime | None


@dataclass(frozen=True, slots=True)
class CategorySummary:
    id: uuid.UUID
    name: str
    is_default: bool
    is_archived: bool
    expense_count: int
    created_by_member_id: uuid.UUID | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class VoteProposalSummary:
    id: uuid.UUID
    proposed_minutes: int
    created_by_member_id: uuid.UUID
    ballot_count: int
    voted_by_me: bool
    voter_member_ids: tuple[uuid.UUID, ...]


@dataclass(frozen=True, slots=True)
class WindowVoteSummary:
    id: uuid.UUID
    room_id: uuid.UUID
    opened_by_member_id: uuid.UUID
    source: str
    voting_period_minutes: int
    status: WindowVoteStatus
    ends_at: datetime
    closed_at: datetime | None
    adopted_window_minutes: int | None
    proposals: tuple[VoteProposalSummary, ...]
    active_member_count: int
    voted_member_count: int


@dataclass(frozen=True, slots=True)
class ProposalResult:
    vote: WindowVoteSummary
    proposal: VoteProposalSummary
    already_exists: bool
    early_closed: bool


@dataclass(frozen=True, slots=True)
class WindowChangeRequestSummary:
    id: uuid.UUID
    room_id: uuid.UUID
    requested_by_member_id: uuid.UUID
    reason: str
    status: WindowRequestStatus
    ends_at: datetime
    closed_at: datetime | None
    agreement_count: int
    required_count: int
    active_member_count: int
    agreed_by_me: bool
    agreed_member_ids: tuple[uuid.UUID, ...]


@dataclass(frozen=True, slots=True)
class ChangeRequestResult:
    request: WindowChangeRequestSummary
    opened_vote: WindowVoteSummary | None


@dataclass(frozen=True, slots=True)
class RoomSettingsOverview:
    room_id: uuid.UUID
    telegram_chat_id: int
    name: str
    plan_type: PlanType
    scans_remaining: int
    review_timeout_minutes: int | None
    viewer_member_id: uuid.UUID
    viewer_role: MemberRole
    members: tuple[RoomMemberSummary, ...]
    active_vote: WindowVoteSummary | None
    active_change_request: WindowChangeRequestSummary | None
    cooldown_until: datetime | None
    review_window_min_minutes: int
    review_window_max_minutes: int


@dataclass(frozen=True, slots=True)
class LeaveRoomResult:
    room_id: uuid.UUID
    member_id: uuid.UUID
    status: MemberStatus
    left_at: datetime
    new_rep_member_id: uuid.UUID | None


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value


def _vote_repo(uow: Any) -> WindowVoteRepository:
    existing = getattr(uow, "window_votes", None)
    if existing is not None:
        return existing
    return WindowVoteRepository(uow._session)


def _validate_category_name(name: str) -> str:
    cleaned = name.strip()
    if not CATEGORY_NAME_MIN_LEN <= len(cleaned) <= CATEGORY_NAME_MAX_LEN:
        raise ValidationError(
            f"Tên danh mục phải từ {CATEGORY_NAME_MIN_LEN} đến {CATEGORY_NAME_MAX_LEN} ký tự."
        )
    return cleaned


def _format_blockers(
    expenses: list[Expense], payments: list[Payment], net_balance: int
) -> str:
    parts: list[str] = []
    if expenses:
        titles = ", ".join(f"{exp.description} ({exp.status.value})" for exp in expenses[:5])
        suffix = f" và {len(expenses) - 5} khoản khác" if len(expenses) > 5 else ""
        parts.append(f"khoản chi chưa hoàn tất: {titles}{suffix}")
    if payments:
        pay_items = ", ".join(f"{pay.amount:,}đ ({pay.status.value})" for pay in payments[:5])
        suffix = f" và {len(payments) - 5} giao dịch khác" if len(payments) > 5 else ""
        parts.append(f"thanh toán đang xử lý: {pay_items}{suffix}")
    if net_balance != 0:
        parts.append(f"số dư chưa về 0 ({net_balance:+,}đ)")
    return "Không thể rời phòng vì còn " + "; ".join(parts) + "."


class RoomSettingsService:
    """Use cases for room overview, UC12 categories, UC13/UC15 window voting, and BR09/BR12."""

    def __init__(
        self,
        uow_factory: UnitOfWorkFactory = UnitOfWork,
        durations: DurationSettings | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._durations = durations or get_duration_settings()

    # --- Multi-room & Overview -----------------------------------------------

    async def list_user_rooms(self, telegram_user_id: int) -> list[UserRoomSummary]:
        async with self._uow_factory() as uow:
            repo = _vote_repo(uow)
            rows = await repo.list_active_rooms_for_user(telegram_user_id)
        return [
            UserRoomSummary(
                room_id=room.id,
                telegram_chat_id=room.telegram_chat_id,
                name=room.name,
                role=member.role,
                plan_type=room.plan_type,
                review_timeout_minutes=room.review_timeout_minutes,
                scans_remaining=room.scans_remaining,
                joined_at=member.joined_at,
            )
            for room, member in rows
        ]

    async def get_room_settings(
        self, chat_id: int, telegram_user_id: int, *, now: datetime | None = None
    ) -> RoomSettingsOverview:
        effective_now = now or datetime.now(UTC)
        async with self._uow_factory() as uow:
            repo = _vote_repo(uow)
            room, viewer = await self._require_active_member(uow, chat_id, telegram_user_id)
            active_members = await repo.list_active_members(room.id)
            active_ids = {m.id for m in active_members}

            open_vote = await repo.get_open_vote(room.id)
            vote_summary = (
                await self._build_vote_summary(repo, open_vote, active_ids, viewer.id)
                if open_vote is not None
                else None
            )

            open_req = await repo.get_open_change_request(room.id)
            req_summary = (
                await self._build_request_summary(repo, open_req, active_ids, viewer.id)
                if open_req is not None
                else None
            )

            last_closed = await repo.get_last_closed_window_event_at(room.id)
            cooldown_until: datetime | None = None
            if last_closed is not None:
                candidate = _as_utc(last_closed) + self._durations.proposal_cooldown
                if candidate > _as_utc(effective_now):
                    cooldown_until = candidate

            members_summary = tuple(
                RoomMemberSummary(
                    member_id=m.id,
                    user_id=m.user_id,
                    telegram_user_id=m.user.telegram_user_id,
                    display_name=m.user.display_name,
                    username=m.user.username,
                    role=m.role,
                    status=m.status,
                    joined_at=m.joined_at,
                    left_at=m.left_at,
                )
                for m in room.members
            )

            return RoomSettingsOverview(
                room_id=room.id,
                telegram_chat_id=room.telegram_chat_id,
                name=room.name,
                plan_type=room.plan_type,
                scans_remaining=room.scans_remaining,
                review_timeout_minutes=room.review_timeout_minutes,
                viewer_member_id=viewer.id,
                viewer_role=viewer.role,
                members=members_summary,
                active_vote=vote_summary,
                active_change_request=req_summary,
                cooldown_until=cooldown_until,
                review_window_min_minutes=self._durations.review_window_min_minutes,
                review_window_max_minutes=self._durations.review_window_max_minutes,
            )

    # --- UC12 Custom Categories ----------------------------------------------

    async def list_categories(
        self,
        chat_id: int,
        telegram_user_id: int,
        *,
        include_archived: bool = False,
    ) -> list[CategorySummary]:
        async with self._uow_factory() as uow:
            repo = _vote_repo(uow)
            room, _ = await self._require_active_member(uow, chat_id, telegram_user_id)
            categories = await uow.rooms.list_categories(room.id, include_archived=include_archived)
            counts = await repo.category_expense_counts(room.id)
        return [
            CategorySummary(
                id=cat.id,
                name=cat.name,
                is_default=cat.is_default,
                is_archived=cat.is_archived,
                expense_count=counts.get(cat.id, 0),
                created_by_member_id=cat.created_by_member_id,
                created_at=cat.created_at,
            )
            for cat in categories
        ]

    async def create_category(
        self, chat_id: int, rep_tg_id: int, name: str
    ) -> CategorySummary:
        cleaned = _validate_category_name(name)
        async with self._uow_factory() as uow:
            repo = _vote_repo(uow)
            room, rep = await self._require_room_rep(uow, chat_id, rep_tg_id)
            existing = await uow.rooms.get_category_by_name(room.id, cleaned)
            if existing is not None and not existing.is_archived:
                raise ConflictError("Tên danh mục đã tồn tại trong phòng.")
            active_custom_count = await repo.count_active_custom_categories(room.id)
            if active_custom_count >= MAX_ACTIVE_CUSTOM_CATEGORIES:
                raise ValidationError(
                    f"Mỗi phòng chỉ có tối đa {MAX_ACTIVE_CUSTOM_CATEGORIES} danh mục tùy chỉnh."
                )
            if existing is not None:
                existing.is_archived = False
                existing.name = cleaned
                counts = await repo.category_expense_counts(room.id)
                await uow.commit()
                return CategorySummary(
                    id=existing.id,
                    name=existing.name,
                    is_default=existing.is_default,
                    is_archived=existing.is_archived,
                    expense_count=counts.get(existing.id, 0),
                    created_by_member_id=existing.created_by_member_id,
                    created_at=existing.created_at,
                )
            category = Category(
                room_id=room.id,
                created_by_member_id=rep.id,
                name=cleaned,
                is_default=False,
                is_archived=False,
            )
            try:
                [saved] = await uow.rooms.add_categories([category])
            except IntegrityError as exc:
                raise ConflictError("Tên danh mục đã tồn tại trong phòng.") from exc
            await uow.commit()
            return CategorySummary(
                id=saved.id,
                name=saved.name,
                is_default=saved.is_default,
                is_archived=saved.is_archived,
                expense_count=0,
                created_by_member_id=saved.created_by_member_id,
                created_at=saved.created_at,
            )

    async def rename_category(
        self, chat_id: int, rep_tg_id: int, category_id: uuid.UUID, new_name: str
    ) -> CategorySummary:
        cleaned = _validate_category_name(new_name)
        async with self._uow_factory() as uow:
            repo = _vote_repo(uow)
            room, _ = await self._require_room_rep(uow, chat_id, rep_tg_id)
            category = await uow.rooms.get_category(category_id)
            if category is None or category.room_id != room.id:
                raise NotFoundError("Không tìm thấy danh mục.")
            if category.is_default:
                raise ValidationError("Không thể đổi tên danh mục mặc định.")
            existing = await uow.rooms.get_category_by_name(room.id, cleaned)
            if existing is not None and existing.id != category.id:
                raise ConflictError("Tên danh mục đã tồn tại trong phòng.")
            category.name = cleaned
            try:
                await uow.flush()
            except IntegrityError as exc:
                raise ConflictError("Tên danh mục đã tồn tại trong phòng.") from exc
            counts = await repo.category_expense_counts(room.id)
            await uow.commit()
            return CategorySummary(
                id=category.id,
                name=category.name,
                is_default=category.is_default,
                is_archived=category.is_archived,
                expense_count=counts.get(category.id, 0),
                created_by_member_id=category.created_by_member_id,
                created_at=category.created_at,
            )

    async def archive_category(
        self, chat_id: int, rep_tg_id: int, category_id: uuid.UUID
    ) -> CategorySummary:
        async with self._uow_factory() as uow:
            repo = _vote_repo(uow)
            room, _ = await self._require_room_rep(uow, chat_id, rep_tg_id)
            category = await uow.rooms.get_category(category_id)
            if category is None or category.room_id != room.id:
                raise NotFoundError("Không tìm thấy danh mục.")
            if category.is_default:
                raise ValidationError("Không thể lưu trữ danh mục mặc định.")
            category.is_archived = True
            counts = await repo.category_expense_counts(room.id)
            await uow.commit()
            return CategorySummary(
                id=category.id,
                name=category.name,
                is_default=category.is_default,
                is_archived=category.is_archived,
                expense_count=counts.get(category.id, 0),
                created_by_member_id=category.created_by_member_id,
                created_at=category.created_at,
            )

    # --- UC13 Window Vote ----------------------------------------------------

    async def open_initial_vote(
        self,
        chat_id: int,
        rep_tg_id: int,
        voting_period_hours: int,
        *,
        now: datetime | None = None,
    ) -> WindowVoteSummary:
        effective_now = now or datetime.now(UTC)
        try:
            period = self._durations.rep_vote_period(voting_period_hours)
        except ValueError as exc:
            raise ValidationError("Thời gian bỏ phiếu phải là 12, 24, 48 hoặc 72 giờ.") from exc
        voting_period_minutes = max(1, int(period.total_seconds() // 60))

        async with self._uow_factory() as uow:
            repo = _vote_repo(uow)
            room, rep = await self._require_room_rep(uow, chat_id, rep_tg_id)
            if room.review_timeout_minutes is not None:
                raise ConflictError("Phòng đã có thời gian tự động xác nhận.")
            if await repo.get_open_vote(room.id) is not None:
                raise ConflictError("Phòng đang có cuộc bỏ phiếu chưa kết thúc.")

            active_members = await repo.list_active_members(room.id)
            active_ids = {m.id for m in active_members}
            try:
                vote = await repo.add_vote(
                    WindowVote(
                        room_id=room.id,
                        opened_by_member_id=rep.id,
                        source="REP_INIT",
                        voting_period_minutes=voting_period_minutes,
                        status=WindowVoteStatus.OPEN,
                        ends_at=effective_now + period,
                    )
                )
            except IntegrityError as exc:
                raise ConflictError("Phòng đang có cuộc bỏ phiếu chưa kết thúc.") from exc
            summary = await self._build_vote_summary(repo, vote, active_ids, rep.id)
            try:
                await uow.commit()
            except IntegrityError as exc:
                raise ConflictError("Phòng đang có cuộc bỏ phiếu chưa kết thúc.") from exc
            return summary

    async def add_proposal(
        self,
        chat_id: int,
        voter_tg_id: int,
        proposed_minutes: int,
        *,
        now: datetime | None = None,
    ) -> ProposalResult:
        validate_review_window(proposed_minutes, self._durations)
        effective_now = now or datetime.now(UTC)

        async with self._uow_factory() as uow:
            repo = _vote_repo(uow)
            room, voter = await self._require_active_member(uow, chat_id, voter_tg_id)
            vote = await repo.get_open_vote(room.id, for_update=True)
            if vote is None:
                raise NotFoundError("Hiện không có cuộc bỏ phiếu nào đang mở.")

            active_members = await repo.list_active_members(room.id)
            active_ids = {m.id for m in active_members}

            existing = await repo.get_proposal_by_minutes(vote.id, proposed_minutes)
            if existing is not None:
                summary = await self._build_vote_summary(repo, vote, active_ids, voter.id)
                proposal_summary = next(p for p in summary.proposals if p.id == existing.id)
                return ProposalResult(
                    vote=summary,
                    proposal=proposal_summary,
                    already_exists=True,
                    early_closed=False,
                )

            proposal = await repo.add_proposal(
                WindowVoteProposal(
                    vote_id=vote.id,
                    proposed_minutes=proposed_minutes,
                    created_by_member_id=voter.id,
                )
            )
            await repo.add_ballot(
                WindowVoteBallot(
                    vote_id=vote.id,
                    proposal_id=proposal.id,
                    member_id=voter.id,
                )
            )
            early_closed = await self._maybe_early_close_vote_in_uow(
                repo, room, vote, active_ids, now=effective_now
            )
            summary = await self._build_vote_summary(repo, vote, active_ids, voter.id)
            proposal_summary = next(p for p in summary.proposals if p.id == proposal.id)
            await uow.commit()
            return ProposalResult(
                vote=summary,
                proposal=proposal_summary,
                already_exists=False,
                early_closed=early_closed,
            )

    async def cast_vote(
        self,
        chat_id: int,
        voter_tg_id: int,
        proposal_id: uuid.UUID,
        *,
        now: datetime | None = None,
    ) -> WindowVoteSummary:
        effective_now = now or datetime.now(UTC)
        async with self._uow_factory() as uow:
            repo = _vote_repo(uow)
            room, voter = await self._require_active_member(uow, chat_id, voter_tg_id)
            vote = await repo.get_open_vote(room.id, for_update=True)
            if vote is None:
                raise NotFoundError("Hiện không có cuộc bỏ phiếu nào đang mở.")
            proposal = await repo.get_proposal(proposal_id)
            if proposal is None or proposal.vote_id != vote.id:
                raise NotFoundError("Không tìm thấy phương án bỏ phiếu.")

            existing_ballot = await repo.get_ballot(proposal.id, voter.id)
            if existing_ballot is None:
                await repo.add_ballot(
                    WindowVoteBallot(
                        vote_id=vote.id,
                        proposal_id=proposal.id,
                        member_id=voter.id,
                    )
                )

            active_members = await repo.list_active_members(room.id)
            active_ids = {m.id for m in active_members}
            await self._maybe_early_close_vote_in_uow(
                repo, room, vote, active_ids, now=effective_now
            )
            summary = await self._build_vote_summary(repo, vote, active_ids, voter.id)
            await uow.commit()
            return summary

    async def remove_vote(
        self, chat_id: int, voter_tg_id: int, proposal_id: uuid.UUID
    ) -> WindowVoteSummary:
        async with self._uow_factory() as uow:
            repo = _vote_repo(uow)
            room, voter = await self._require_active_member(uow, chat_id, voter_tg_id)
            vote = await repo.get_open_vote(room.id, for_update=True)
            if vote is None:
                raise NotFoundError("Hiện không có cuộc bỏ phiếu nào đang mở.")
            proposal = await repo.get_proposal(proposal_id)
            if proposal is None or proposal.vote_id != vote.id:
                raise NotFoundError("Không tìm thấy phương án bỏ phiếu.")

            await repo.delete_ballot(proposal.id, voter.id)
            active_members = await repo.list_active_members(room.id)
            active_ids = {m.id for m in active_members}
            summary = await self._build_vote_summary(repo, vote, active_ids, voter.id)
            await uow.commit()
            return summary

    async def finalize_vote(
        self, vote_id: uuid.UUID, now: datetime | None = None
    ) -> WindowVoteSummary:
        effective_now = now or datetime.now(UTC)
        async with self._uow_factory() as uow:
            repo = _vote_repo(uow)
            vote = await repo.get_vote(vote_id, for_update=True)
            if vote is None:
                raise NotFoundError("Không tìm thấy cuộc bỏ phiếu.")
            room = await uow.rooms.get_room(vote.room_id)
            if room is None:
                raise NotFoundError("Không tìm thấy phòng.")
            active_members = await repo.list_active_members(room.id)
            active_ids = {m.id for m in active_members}
            if vote.status == WindowVoteStatus.OPEN:
                await self._finalize_vote_in_uow(repo, room, vote, active_ids, now=effective_now)
            summary = await self._build_vote_summary(repo, vote, active_ids, viewer_member_id=None)
            await uow.commit()
            return summary

    # --- UC15 Window Change Request ------------------------------------------

    async def create_change_request(
        self,
        chat_id: int,
        requester_tg_id: int,
        reason: str | None = None,
        *,
        now: datetime | None = None,
    ) -> ChangeRequestResult:
        effective_now = now or datetime.now(UTC)
        cleaned_reason = (reason or "").strip()

        async with self._uow_factory() as uow:
            repo = _vote_repo(uow)
            room, requester = await self._require_active_member(uow, chat_id, requester_tg_id)
            if room.review_timeout_minutes is None:
                raise ConflictError("Phòng chưa thiết lập thời gian tự động xác nhận.")
            if await repo.get_open_change_request(room.id) is not None:
                raise ConflictError("Đang có một yêu cầu thay đổi thời gian chờ duyệt.")
            if await repo.get_open_vote(room.id) is not None:
                raise ConflictError("Phòng đang có cuộc bỏ phiếu chưa kết thúc.")

            last_closed = await repo.get_last_closed_window_event_at(room.id)
            if last_closed is not None:
                elapsed = _as_utc(effective_now) - _as_utc(last_closed)
                if elapsed < self._durations.proposal_cooldown:
                    raise ConflictError(
                        "Chưa hết thời gian chờ giữa các lần đề xuất thay đổi."
                    )

            try:
                req = await repo.add_change_request(
                    WindowChangeRequest(
                        room_id=room.id,
                        requested_by_member_id=requester.id,
                        reason=cleaned_reason,
                        status=WindowRequestStatus.OPEN,
                        ends_at=effective_now + self._durations.change_request_open_period,
                    )
                )
            except IntegrityError as exc:
                raise ConflictError("Đang có một yêu cầu thay đổi thời gian chờ duyệt.") from exc
            await repo.add_agreement(
                WindowChangeAgreement(request_id=req.id, member_id=requester.id)
            )

            active_members = await repo.list_active_members(room.id)
            active_ids = {m.id for m in active_members}
            opened_vote = await self._maybe_approve_change_request_in_uow(
                repo, room, req, active_ids, now=effective_now
            )
            req_summary = await self._build_request_summary(repo, req, active_ids, requester.id)
            vote_summary = (
                await self._build_vote_summary(repo, opened_vote, active_ids, requester.id)
                if opened_vote is not None
                else None
            )
            try:
                await uow.commit()
            except IntegrityError as exc:
                raise ConflictError("Đang có một yêu cầu thay đổi thời gian chờ duyệt.") from exc
            return ChangeRequestResult(request=req_summary, opened_vote=vote_summary)

    async def agree_change_request(
        self,
        chat_id: int,
        member_tg_id: int,
        request_id: uuid.UUID,
        *,
        now: datetime | None = None,
    ) -> ChangeRequestResult:
        effective_now = now or datetime.now(UTC)
        async with self._uow_factory() as uow:
            repo = _vote_repo(uow)
            room, member = await self._require_active_member(uow, chat_id, member_tg_id)
            req = await repo.get_change_request(request_id, for_update=True)
            if req is None or req.room_id != room.id:
                raise NotFoundError("Không tìm thấy yêu cầu thay đổi.")
            if req.status != WindowRequestStatus.OPEN:
                raise ConflictError("Yêu cầu thay đổi này đã kết thúc.")

            if await repo.get_agreement(req.id, member.id) is None:
                await repo.add_agreement(
                    WindowChangeAgreement(request_id=req.id, member_id=member.id)
                )

            active_members = await repo.list_active_members(room.id)
            active_ids = {m.id for m in active_members}
            opened_vote = await self._maybe_approve_change_request_in_uow(
                repo, room, req, active_ids, now=effective_now
            )
            req_summary = await self._build_request_summary(repo, req, active_ids, member.id)
            vote_summary = (
                await self._build_vote_summary(repo, opened_vote, active_ids, member.id)
                if opened_vote is not None
                else None
            )
            try:
                await uow.commit()
            except IntegrityError as exc:
                raise ConflictError("Phòng đang có cuộc bỏ phiếu chưa kết thúc.") from exc
            return ChangeRequestResult(request=req_summary, opened_vote=vote_summary)

    async def expire_change_request(
        self, request_id: uuid.UUID, *, now: datetime | None = None
    ) -> WindowChangeRequestSummary:
        effective_now = now or datetime.now(UTC)
        async with self._uow_factory() as uow:
            repo = _vote_repo(uow)
            req = await repo.get_change_request(request_id, for_update=True)
            if req is None:
                raise NotFoundError("Không tìm thấy yêu cầu thay đổi.")
            if req.status == WindowRequestStatus.OPEN and _as_utc(effective_now) >= _as_utc(
                req.ends_at
            ):
                req.status = WindowRequestStatus.EXPIRED
                req.closed_at = effective_now

            active_members = await repo.list_active_members(req.room_id)
            active_ids = {m.id for m in active_members}
            summary = await self._build_request_summary(
                repo, req, active_ids, viewer_member_id=None
            )
            await uow.commit()
            return summary

    # --- BR09 & BR12 Membership & Room Rep Transfer --------------------------

    async def transfer_room_rep(
        self, chat_id: int, current_rep_tg_id: int, new_rep_member_id: uuid.UUID
    ) -> RoomMemberSummary:
        async with self._uow_factory() as uow:
            room, current_rep = await self._require_room_rep(uow, chat_id, current_rep_tg_id)
            target = await uow.rooms.get_member(new_rep_member_id)
            if target is None or target.room_id != room.id:
                raise NotFoundError("Không tìm thấy thành viên nhận quyền Trưởng phòng.")
            if target.status != MemberStatus.ACTIVE:
                raise ValidationError("Thành viên nhận quyền Trưởng phòng phải đang hoạt động.")
            if target.id == current_rep.id:
                raise ValidationError("Thành viên này đã là Trưởng phòng.")

            # Demote + flush first so partial unique index uq_room_members_one_room_rep stays valid.
            current_rep.role = MemberRole.MEMBER
            await uow.flush()
            target.role = MemberRole.ROOM_REP
            await uow.commit()
            return RoomMemberSummary(
                member_id=target.id,
                user_id=target.user_id,
                telegram_user_id=target.user.telegram_user_id,
                display_name=target.user.display_name,
                username=target.user.username,
                role=target.role,
                status=target.status,
                joined_at=target.joined_at,
                left_at=target.left_at,
            )

    async def leave_room(
        self,
        chat_id: int,
        member_tg_id: int,
        successor_member_id: uuid.UUID | None = None,
        *,
        now: datetime | None = None,
    ) -> LeaveRoomResult:
        effective_now = now or datetime.now(UTC)
        async with self._uow_factory() as uow:
            repo = _vote_repo(uow)
            room, member = await self._require_member(uow, chat_id, member_tg_id)
            if member.status == MemberStatus.LEFT:
                raise ConflictError("Bạn đã rời phòng này rồi.")

            expenses = await repo.list_blocking_expenses_for_member(room.id, member.id)
            payments = await repo.list_blocking_payments_for_member(room.id, member.id)
            net_balance = (await uow.ledger.net_balances(room.id)).get(member.id, 0)
            if expenses or payments or net_balance != 0:
                raise ValidationError(_format_blockers(expenses, payments, net_balance))

            new_rep_id = await self._depart_member_in_uow(
                uow,
                repo,
                room,
                member,
                new_status=MemberStatus.LEFT,
                successor_member_id=successor_member_id,
                now=effective_now,
            )
            await uow.commit()
            return LeaveRoomResult(
                room_id=room.id,
                member_id=member.id,
                status=MemberStatus.LEFT,
                left_at=effective_now,
                new_rep_member_id=new_rep_id,
            )

    async def handle_telegram_member_left(
        self,
        chat_id: int,
        telegram_user_id: int,
        *,
        now: datetime | None = None,
    ) -> LeaveRoomResult | None:
        effective_now = now or datetime.now(UTC)
        async with self._uow_factory() as uow:
            repo = _vote_repo(uow)
            room = await uow.rooms.get_room_by_chat_id(chat_id)
            if room is None:
                return None
            member = next(
                (m for m in room.members if m.user.telegram_user_id == telegram_user_id),
                None,
            )
            if member is None or member.status in {
                MemberStatus.LEFT,
                MemberStatus.LEFT_PENDING_SETTLEMENT,
            }:
                return None

            expenses = await repo.list_blocking_expenses_for_member(room.id, member.id)
            payments = await repo.list_blocking_payments_for_member(room.id, member.id)
            net_balance = (await uow.ledger.net_balances(room.id)).get(member.id, 0)
            is_clear = not expenses and not payments and net_balance == 0
            new_status = (
                MemberStatus.LEFT if is_clear else MemberStatus.LEFT_PENDING_SETTLEMENT
            )

            new_rep_id = await self._depart_member_in_uow(
                uow,
                repo,
                room,
                member,
                new_status=new_status,
                successor_member_id=None,
                now=effective_now,
            )
            await uow.commit()
            return LeaveRoomResult(
                room_id=room.id,
                member_id=member.id,
                status=new_status,
                left_at=effective_now,
                new_rep_member_id=new_rep_id,
            )

    # --- Internal helpers ----------------------------------------------------

    async def _require_member(
        self, uow: UnitOfWork, chat_id: int, telegram_user_id: int
    ) -> tuple[Room, RoomMember]:
        room = await uow.rooms.get_room_by_chat_id(chat_id)
        if room is None:
            raise NotFoundError("Không tìm thấy phòng.")
        member = next(
            (m for m in room.members if m.user.telegram_user_id == telegram_user_id),
            None,
        )
        if member is None:
            raise PermissionDeniedError("Bạn không thuộc phòng này.")
        return room, member

    async def _require_active_member(
        self, uow: UnitOfWork, chat_id: int, telegram_user_id: int
    ) -> tuple[Room, RoomMember]:
        room, member = await self._require_member(uow, chat_id, telegram_user_id)
        if member.status != MemberStatus.ACTIVE:
            raise PermissionDeniedError("Bạn không còn là thành viên đang hoạt động của phòng.")
        return room, member

    async def _require_room_rep(
        self, uow: UnitOfWork, chat_id: int, telegram_user_id: int
    ) -> tuple[Room, RoomMember]:
        room, member = await self._require_active_member(uow, chat_id, telegram_user_id)
        if member.role != MemberRole.ROOM_REP:
            raise PermissionDeniedError("Chỉ Trưởng phòng mới có quyền thực hiện thao tác này.")
        return room, member

    async def _depart_member_in_uow(
        self,
        uow: UnitOfWork,
        repo: WindowVoteRepository,
        room: Room,
        member: RoomMember,
        *,
        new_status: MemberStatus,
        successor_member_id: uuid.UUID | None,
        now: datetime,
    ) -> uuid.UUID | None:
        active_members = await repo.list_active_members(room.id)
        others = [m for m in active_members if m.id != member.id]
        new_rep_id: uuid.UUID | None = None

        if member.role == MemberRole.ROOM_REP:
            successor: RoomMember | None = None
            if others:
                if successor_member_id is not None:
                    successor = next((m for m in others if m.id == successor_member_id), None)
                    if successor is None:
                        raise ValidationError(
                            "Người kế nhiệm Trưởng phòng phải là thành viên đang hoạt động."
                        )
                else:
                    successor = others[0]
            member.role = MemberRole.MEMBER
            await uow.flush()
            if successor is not None:
                successor.role = MemberRole.ROOM_REP
                new_rep_id = successor.id

        member.status = new_status
        member.left_at = now
        await uow.flush()

        remaining_ids = {m.id for m in others}

        open_vote = await repo.get_open_vote(room.id, for_update=True)
        if open_vote is not None:
            await repo.delete_member_ballots_in_vote(open_vote.id, member.id)
            if remaining_ids:
                await self._maybe_early_close_vote_in_uow(
                    repo, room, open_vote, remaining_ids, now=now
                )

        open_req = await repo.get_open_change_request(room.id, for_update=True)
        if open_req is not None:
            await repo.delete_member_agreements_in_request(open_req.id, member.id)
            if remaining_ids:
                await self._maybe_approve_change_request_in_uow(
                    repo, room, open_req, remaining_ids, now=now
                )

        return new_rep_id

    async def _maybe_early_close_vote_in_uow(
        self,
        repo: WindowVoteRepository,
        room: Room,
        vote: WindowVote,
        active_ids: set[uuid.UUID],
        *,
        now: datetime,
    ) -> bool:
        if vote.status != WindowVoteStatus.OPEN or not active_ids:
            return False
        ballots = await repo.list_ballots_for_vote(vote.id)
        voted_ids = {b.member_id for b in ballots if b.member_id in active_ids}
        if active_ids <= voted_ids:
            await self._finalize_vote_in_uow(repo, room, vote, active_ids, now=now)
            return True
        return False

    async def _finalize_vote_in_uow(
        self,
        repo: WindowVoteRepository,
        room: Room,
        vote: WindowVote,
        active_ids: set[uuid.UUID],
        *,
        now: datetime,
    ) -> None:
        proposals = await repo.list_proposals_for_vote(vote.id)
        ballots = await repo.list_ballots_for_vote(vote.id)
        active_ballots = [b for b in ballots if b.member_id in active_ids]

        if not active_ballots or not proposals:
            vote.status = WindowVoteStatus.FAILED
            vote.closed_at = now
            vote.adopted_window_minutes = None
            return

        counts: dict[uuid.UUID, int] = {}
        for ballot in active_ballots:
            counts[ballot.proposal_id] = counts.get(ballot.proposal_id, 0) + 1

        max_votes = max(counts.values())
        tied_minutes = sorted(
            p.proposed_minutes for p in proposals if counts.get(p.id, 0) == max_votes
        )
        n = len(tied_minutes)
        if n % 2 == 1:
            winning_minutes = tied_minutes[n // 2]
        else:
            a, b = tied_minutes[n // 2 - 1], tied_minutes[n // 2]
            winning_minutes = round((a + b) / 2)

        vote.status = WindowVoteStatus.ADOPTED
        vote.closed_at = now
        vote.adopted_window_minutes = winning_minutes
        room.review_timeout_minutes = winning_minutes

    async def _maybe_approve_change_request_in_uow(
        self,
        repo: WindowVoteRepository,
        room: Room,
        req: WindowChangeRequest,
        active_ids: set[uuid.UUID],
        *,
        now: datetime,
    ) -> WindowVote | None:
        if req.status != WindowRequestStatus.OPEN or not active_ids:
            return None
        agreements = await repo.list_agreements_for_request(req.id)
        active_agreements = {a.member_id for a in agreements if a.member_id in active_ids}
        if len(active_agreements) * 2 <= len(active_ids):
            return None

        req.status = WindowRequestStatus.APPROVED
        req.closed_at = now
        period = self._durations.change_request_vote_period
        voting_period_minutes = max(1, int(period.total_seconds() // 60))
        try:
            return await repo.add_vote(
                WindowVote(
                    room_id=room.id,
                    opened_by_member_id=req.requested_by_member_id,
                    source="CHANGE_REQUEST",
                    voting_period_minutes=voting_period_minutes,
                    status=WindowVoteStatus.OPEN,
                    ends_at=now + period,
                )
            )
        except IntegrityError as exc:
            raise ConflictError("Phòng đang có cuộc bỏ phiếu chưa kết thúc.") from exc

    async def _build_vote_summary(
        self,
        repo: WindowVoteRepository,
        vote: WindowVote,
        active_ids: set[uuid.UUID],
        viewer_member_id: uuid.UUID | None,
    ) -> WindowVoteSummary:
        proposals = await repo.list_proposals_for_vote(vote.id)
        ballots = await repo.list_ballots_for_vote(vote.id)
        voters_by_proposal: dict[uuid.UUID, list[uuid.UUID]] = {}
        all_voters: set[uuid.UUID] = set()
        for b in ballots:
            if b.member_id in active_ids:
                voters_by_proposal.setdefault(b.proposal_id, []).append(b.member_id)
                all_voters.add(b.member_id)

        proposal_summaries = tuple(
            VoteProposalSummary(
                id=p.id,
                proposed_minutes=p.proposed_minutes,
                created_by_member_id=p.created_by_member_id,
                ballot_count=len(voters_by_proposal.get(p.id, ())),
                voted_by_me=(
                    viewer_member_id is not None
                    and viewer_member_id in voters_by_proposal.get(p.id, ())
                ),
                voter_member_ids=tuple(voters_by_proposal.get(p.id, ())),
            )
            for p in proposals
        )
        return WindowVoteSummary(
            id=vote.id,
            room_id=vote.room_id,
            opened_by_member_id=vote.opened_by_member_id,
            source=vote.source,
            voting_period_minutes=vote.voting_period_minutes,
            status=vote.status,
            ends_at=vote.ends_at,
            closed_at=vote.closed_at,
            adopted_window_minutes=vote.adopted_window_minutes,
            proposals=proposal_summaries,
            active_member_count=len(active_ids),
            voted_member_count=len(all_voters),
        )

    async def _build_request_summary(
        self,
        repo: WindowVoteRepository,
        req: WindowChangeRequest,
        active_ids: set[uuid.UUID],
        viewer_member_id: uuid.UUID | None,
    ) -> WindowChangeRequestSummary:
        agreements = await repo.list_agreements_for_request(req.id)
        agreed_ids = tuple(a.member_id for a in agreements if a.member_id in active_ids)
        active_count = len(active_ids)
        required_count = (active_count // 2) + 1 if active_count > 0 else 1
        return WindowChangeRequestSummary(
            id=req.id,
            room_id=req.room_id,
            requested_by_member_id=req.requested_by_member_id,
            reason=req.reason,
            status=req.status,
            ends_at=req.ends_at,
            closed_at=req.closed_at,
            agreement_count=len(agreed_ids),
            required_count=required_count,
            active_member_count=active_count,
            agreed_by_me=(viewer_member_id is not None and viewer_member_id in agreed_ids),
            agreed_member_ids=agreed_ids,
        )
