from uuid import uuid4

import pytest
from pydantic import ValidationError as InvalidInput

from app.services.errors import ValidationError
from app.services.invoice import Invoice

PRICES = {"water": 15000}
IDS = [uuid4() for _ in range(4)]
NAMES = dict(zip(IDS, ["Minh", "Lan", "Huy", "An"], strict=True))


def bill(**values):
    return Invoice(period="2026-10", rent=4000000, **values)


def test_tc02_rent_invoice():
    data = bill(surcharges={"Phí dịch vụ": 200000}, printed_total=4200000)
    total = data.breakdown(PRICES)["total"]
    assert total == 4200000
    assert [s.share_amount for s in data.split(total, IDS[0], NAMES)] == [1050000] * 4


def test_tc04_correction_and_meter_comparison():
    data = bill(electricity=dict(previous=1250, current=1380), water=dict(previous=50, current=68))
    with pytest.raises(ValidationError, match="đơn giá"):
        data.breakdown(PRICES)
    data.electricity.unit_price = 5000
    result = data.breakdown(PRICES)
    assert result["total"] == 4920000
    assert result["water"]["amount"] == 270000
    data.electricity.amount = 640000
    result = data.breakdown(PRICES)
    assert result["total"] == 4910000 and result["warnings"]
    assert result["electricity"]["expected"] == 650000


@pytest.mark.parametrize(
    "values",
    [
        dict(printed_total=1),
        dict(water={}),
        dict(water=dict(previous=3, current=2)),
        dict(electricity=dict(current=1)),
        dict(surcharges={" ": 1}),
    ],
)
def test_invalid_charges(values):
    with pytest.raises(ValidationError):
        bill(**values).breakdown(PRICES)


@pytest.mark.parametrize("amount", [-1, 1.5, True, "5000"])
def test_strict_vnd(amount):
    with pytest.raises(InvalidInput):
        bill(water=dict(amount=amount))


def test_tc07_tc08_allocation():
    data = bill(split_type="CUSTOM_AMOUNT", shares=dict.fromkeys(IDS, 150000))
    with pytest.raises(ValidationError, match="50000"):
        data.split(650000, IDS[0], NAMES)
    data.shares[IDS[0]] = 200000
    assert [s.share_amount for s in data.split(650000, IDS[0], NAMES)] == [
        200000,
        150000,
        150000,
        150000,
    ]
    selected = bill(participants=IDS[:3])
    assert [s.share_amount for s in selected.split(650000, IDS[0], NAMES)] == [
        216668,
        216666,
        216666,
    ]


@pytest.mark.parametrize("participants", [[], IDS[:1], IDS * 2, [uuid4()]])
def test_invalid_selection(participants):
    with pytest.raises(ValidationError):
        bill(participants=participants).split(100, IDS[0], NAMES)


def test_invalid_custom_split():
    data = bill(split_type="CUSTOM_RATIO", shares=dict.fromkeys(IDS, 2000))
    with pytest.raises(ValidationError, match="20%"):
        data.split(100, IDS[0], NAMES)
    data.participants = IDS[:2]
    with pytest.raises(ValidationError):
        data.split(100, IDS[0], NAMES)


@pytest.mark.parametrize("extra", [{"unit_price": 5000}, {"current": 1380}, {"previous": 1250}])
def test_amount_survives_partial_meter_data(extra):
    line = dict(amount=650000, **extra)
    result = bill(electricity=line).breakdown(PRICES)
    assert result["electricity"] == line
    assert result["total"] == 4650000 and not result["warnings"]


@pytest.mark.parametrize("ratio", [False, True])
def test_nonparticipant_payer_remainder_follows_input_order(ratio):
    selected = IDS[:3]
    data = bill(
        participants=selected,
        **(
            dict(
                split_type="CUSTOM_RATIO",
                shares=dict(zip(selected, [3334, 3333, 3333], strict=True)),
            )
            if ratio
            else {}
        ),
    )
    assert [s.share_amount for s in data.split(100, IDS[3], NAMES)] == [34, 33, 33]
