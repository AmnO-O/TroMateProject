"""UC04-AF01. All amounts are whole VND, ratios are hundredths of a percent."""

from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.db.enums import SplitType
from app.services.allocation import CreatedSplitLine, allocate
from app.services.errors import ValidationError

MAX = 9_007_199_254_740_991
Amount = Annotated[int, Field(strict=True, ge=0, le=MAX)]


class Utility(BaseModel):
    model_config = ConfigDict(extra="forbid")
    amount: Amount | None = None
    previous: Amount | None = None
    current: Amount | None = None
    unit_price: Amount | None = None

    def calculate(self, label, saved_price):
        if self.unit_price == 0:
            raise ValidationError(f"Nhập đơn giá {label} lớn hơn 0.")
        if self.amount is not None and (self.previous is None or self.current is None):
            return self.model_dump(exclude_none=True)
        if self.previous is None or self.current is None or self.current < self.previous:
            raise ValidationError(
                f"Kiểm tra chỉ số {label} cũ ({self.previous}) và mới ({self.current})."
            )
        price = self.unit_price if self.unit_price is not None else saved_price
        if not price:
            raise ValidationError(f"Nhập đơn giá {label}.")
        usage = self.current - self.previous
        expected = usage * price
        if expected > MAX:
            raise ValidationError(f"Tiền {label} vượt giới hạn.")
        return dict(
            previous=self.previous,
            current=self.current,
            usage=usage,
            unit_price=price,
            expected=expected,
            amount=expected if self.amount is None else self.amount,
        )


class Invoice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    period: str = Field(pattern=r"^[1-9][0-9]{3}-(0[1-9]|1[0-2])$")
    rent: Amount
    electricity: Utility | None = None
    water: Utility | None = None
    surcharges: dict[Annotated[str, Field(min_length=1, max_length=80)], Amount] = Field(
        default_factory=dict, max_length=30
    )
    printed_total: Amount | None = None
    participants: list[UUID] | None = None
    split_type: SplitType = SplitType.EQUAL
    shares: dict[UUID, Amount] = Field(default_factory=dict)

    def breakdown(self, prices):
        if any(not name.strip() for name in self.surcharges):
            raise ValidationError("Nhập tên phụ phí.")
        total = self.rent + sum(self.surcharges.values())
        result = self.model_dump(mode="json", exclude={"participants", "shares", "split_type"})
        warnings = []
        for key, label in (("electricity", "điện"), ("water", "nước")):
            line = getattr(self, key)
            if line is None:
                continue
            item = line.calculate(label, prices.get(key))
            result[key] = item
            total += item["amount"]
            if "expected" in item and item["expected"] != item["amount"]:
                warnings.append(f"Tiền {label} khác số tính từ công tơ ({item['expected']} đ).")
        if not 0 < total <= MAX:
            raise ValidationError("Tổng hóa đơn phải dương và trong giới hạn VND.")
        if self.printed_total is not None and self.printed_total != total:
            gap = total - self.printed_total
            added, off = (f"{amount:,}đ".replace(",", ".") for amount in (total, abs(gap)))
            raise ValidationError(
                f"Các khoản cộng lại là {added}, {'cao' if gap > 0 else 'thấp'} hơn "
                f"tổng in trên hóa đơn {off}."
            )
        return dict(result, total=total, warnings=warnings)

    def split(self, total, payer, names):
        ids = list(names) if self.participants is None else self.participants
        if not ids or len(set(ids)) != len(ids) or not set(ids) <= names.keys():
            raise ValidationError("Chọn thành viên trong phòng, không trùng tên người tham gia.")
        if set(ids) == {payer}:
            raise ValidationError("Chọn thêm thành viên để duyệt hóa đơn.")
        if self.split_type != SplitType.EQUAL and self.shares.keys() != set(ids):
            raise ValidationError("Nhập phần chia của từng người đã chọn.")
        values = {key: self.shares.get(key, 0) for key in ids}
        amounts, ratios = allocate(total, payer, values, self.split_type)
        return tuple(CreatedSplitLine(k, names[k], v, ratios.get(k)) for k, v in amounts.items())
