"""Unit tests of the split arithmetic (BR05)."""

from __future__ import annotations

import uuid

import pytest

from app.services.errors import ValidationError
from app.services.split_math import (
    compute_custom_ratio_shares,
    compute_equal_shares,
    pick_remainder_absorber,
)

A, B, C = (uuid.UUID(int=n) for n in range(1, 4))


@pytest.mark.parametrize(
    ("total", "payer", "expected"),
    [(3, A, [1, 1, 1]), (100, A, [34, 33, 33]), (100, C, [33, 33, 34]), (101, None, [35, 33, 33])],
)
def test_equal_split_gives_the_remainder_to_the_payer_or_the_first(total, payer, expected) -> None:
    shares = compute_equal_shares(total, [A, B, C], payer_member_id=payer or uuid.uuid4())
    assert list(shares.values()) == expected


def test_split_needs_people_and_at_least_one_dong_each() -> None:
    with pytest.raises(ValidationError):
        compute_equal_shares(2, [A, B, C], payer_member_id=A)
    with pytest.raises(ValidationError):
        compute_equal_shares(2, [], payer_member_id=A)
    with pytest.raises(ValidationError):
        pick_remainder_absorber([], A)


@pytest.mark.parametrize("ratios", [{}, {A: 10_000, B: 0}, {A: 5_000, B: 4_999}, {A: 10_001}])
def test_ratios_must_be_positive_and_total_100_percent(ratios) -> None:
    with pytest.raises(ValidationError):
        compute_custom_ratio_shares(100, ratios, payer_member_id=A)


def test_ratio_split_keeps_the_total_and_refuses_an_empty_share() -> None:
    shares = compute_custom_ratio_shares(100, {A: 3_333, B: 6_667}, payer_member_id=A)
    assert shares == {A: 33, B: 67}
    with pytest.raises(ValidationError):
        compute_custom_ratio_shares(1, {A: 1, B: 9_999}, payer_member_id=A)
