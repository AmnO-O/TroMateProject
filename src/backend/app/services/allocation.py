import uuid
from dataclasses import dataclass
from decimal import Decimal

from app.db.enums import SplitType
from app.services.errors import ValidationError
from app.services.split_math import compute_custom_ratio_shares, compute_equal_shares


@dataclass(frozen=True, slots=True)
class CreatedSplitLine:
    member_id: uuid.UUID
    display_name: str
    share_amount: int
    share_ratio: Decimal | None = None


def allocate(total, payer, shares, method):
    """BR05: apply VND rounding to the payer or first listed participant."""
    ratios = {}
    if method == SplitType.EQUAL:
        shares = compute_equal_shares(total, list(shares), payer_member_id=payer)
    elif method == SplitType.CUSTOM_RATIO:
        if sum(shares.values()) != 10000:
            raise ValidationError(f"Còn {100 - sum(shares.values()) / 100:g}% cần phân bổ.")
        ratios = {key: Decimal(value) / 100 for key, value in shares.items()}
        shares = compute_custom_ratio_shares(total, shares, payer_member_id=payer)
    elif min(shares.values()) <= 0 or sum(shares.values()) != total:
        raise ValidationError(
            f"Mỗi phần phải dương, còn {total - sum(shares.values())} đ cần phân bổ."
        )
    return shares, ratios
