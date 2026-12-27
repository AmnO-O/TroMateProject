"""Shared pure split-math helpers (BR05 / S12)."""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence

from app.services.errors import ValidationError


def pick_remainder_absorber(
    participant_ids: Sequence[uuid.UUID],
    payer_member_id: uuid.UUID,
) -> uuid.UUID:
    """Return ``payer_member_id`` if participating, otherwise the first listed participant (S12)."""

    if not participant_ids:
        raise ValidationError("Cần ít nhất một người tham gia chia tiền.")
    if payer_member_id in participant_ids:
        return payer_member_id
    return participant_ids[0]


def compute_equal_shares(
    total_amount: int,
    participant_ids: Sequence[uuid.UUID],
    *,
    payer_member_id: uuid.UUID,
) -> dict[uuid.UUID, int]:
    """Split ``total_amount`` equally across ordered ``participant_ids`` (whole VND >= 1đ)."""

    ordered = list(dict.fromkeys(participant_ids))
    if not ordered:
        raise ValidationError("Cần ít nhất một người tham gia chia tiền.")
    base, remainder = divmod(total_amount, len(ordered))
    if base <= 0:
        raise ValidationError("Phần chia của mỗi người phải ít nhất 1đ.")
    shares = dict.fromkeys(ordered, base)
    if remainder > 0:
        shares[pick_remainder_absorber(ordered, payer_member_id)] += remainder
    return shares


def compute_custom_ratio_shares(
    total_amount: int,
    ratios_bps: Mapping[uuid.UUID, int],
    *,
    payer_member_id: uuid.UUID,
) -> dict[uuid.UUID, int]:
    """Split ``total_amount`` by basis-point ratios summing to 10_000 (100.00%).

    BR05: every share is rounded down and the remainder goes to one participant.
    """

    if not ratios_bps or min(ratios_bps.values()) <= 0 or sum(ratios_bps.values()) != 10_000:
        raise ValidationError("Tổng tỷ lệ phải bằng 100%.")
    ordered = list(ratios_bps.keys())
    absorber = pick_remainder_absorber(ordered, payer_member_id)
    shares = {mid: total_amount * ratio // 10_000 for mid, ratio in ratios_bps.items()}
    shares[absorber] += total_amount - sum(shares.values())
    if min(shares.values()) <= 0 or sum(shares.values()) != total_amount:
        raise ValidationError("Tổng các phần chia dương phải bằng tổng tiền.")
    return shares
