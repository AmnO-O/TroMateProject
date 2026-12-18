import uuid
from dataclasses import dataclass
from decimal import Decimal

from app.db.enums import SplitType
from app.services.errors import ValidationError


@dataclass(frozen=True, slots=True)
class CreatedSplitLine:
    member_id: uuid.UUID
    display_name: str
    share_amount: int
    share_ratio: Decimal | None = None


def allocate(total, payer, shares, method, names):
    """BR05: apply VND rounding to the payer or first selected name."""
    first = payer if payer in shares else min(shares, key=lambda k: (names[k].casefold(), k))
    ratios = {}
    if method == SplitType.EQUAL:
        share, remainder = divmod(total, len(shares))
        shares = dict.fromkeys(shares, share)
        shares[first] += remainder
    elif method == SplitType.CUSTOM_RATIO:
        # The form sends hundredths of a percent to avoid binary float rounding.
        if min(shares.values()) <= 0 or sum(shares.values()) != 10_000:
            raise ValidationError(
                f"Tỷ lệ phải dương, còn {100 - sum(shares.values()) / 100:g}% cần phân bổ."
            )
        ratios = {k: Decimal(v) / 100 for k, v in shares.items()}
        shares = {k: (total * v + 5000) // 10000 for k, v in shares.items()}
        shares[first] += total - sum(shares.values())
    if min(shares.values()) <= 0 or sum(shares.values()) != total:
        raise ValidationError(
            f"Mỗi phần phải dương, còn {total - sum(shares.values())} đ cần phân bổ."
        )
    return shares, ratios
