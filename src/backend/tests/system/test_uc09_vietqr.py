"""UC09 Generate Payment VietQR Code."""

from __future__ import annotations

import base64
import binascii
from typing import Any

import cv2
import numpy as np

from tests.system.features import scenario
from tests.system.harness import Room, confirmed_debts


def fields(payload: str) -> dict[str, str]:
    """Split an EMVCo string into its two-digit tags."""

    result, position = {}, 0
    while position < len(payload):
        length = int(payload[position + 2 : position + 4])
        result[payload[position : position + 2]] = payload[position + 4 : position + 4 + length]
        position += 4 + length
    return result


def scan_qr(data_uri: str) -> str:
    image = np.frombuffer(base64.b64decode(data_uri.split(",")[1]), np.uint8)
    text, _, _ = cv2.QRCodeDetector().detectAndDecode(cv2.imdecode(image, cv2.IMREAD_GRAYSCALE))
    return text


def pay(room: Room, payer: str, recipient: str, amount: int) -> Any:
    body = {"recipient_member_id": room[recipient].member_id, "amount": amount}
    return room[payer].api("POST", "/payments", json=body)


def assert_valid_qr(payment: dict[str, Any], bank: str, account: str, amount: str) -> None:
    payload = scan_qr(payment["vietqr_png_data_uri"])
    assert payload == payment["vietqr_payload"]
    # NAPAS uses CRC-16/CCITT-FALSE over everything before the checksum value.
    assert payload[-4:] == f"{binascii.crc_hqx(payload[:-4].encode(), 0xFFFF):04X}"
    top = fields(payload)
    assert (top["00"], top["01"], top["53"], top["58"]) == ("01", "12", "704", "VN")
    merchant = fields(top["38"])
    assert merchant["00"] == "A000000727"
    assert fields(merchant["01"]) == {"00": bank, "01": account}
    assert top["54"] == amount
    assert fields(top["62"])["08"] == payment["reference_code"]


@scenario("UC09-S01", "normal", "S4.1", "S4.2", baseline="UC09-TC01, UC09-TC03")
def test_qr_code(system):
    """The QR image decodes to Lan's Vietcombank account, 200,000 VND and the reference."""

    room = system.room()
    confirmed_debts(room)
    room["Lan"].add_bank()
    payment = pay(room, "Minh", "Lan", 200_000).json()["payment"]
    details = ("bank_name", "account_number", "account_name", "amount", "recipient_name")
    assert [payment[key] for key in details] == [
        "Vietcombank", "0123456789", "NGUYEN THI LAN", 200_000, "Lan",
    ]  # fmt: skip
    assert payment["reference_code"].startswith("TROMATE P203 MINH TRA LAN ")
    assert payment["vietqr_svg"].lstrip().startswith(("<svg", "<?xml"))
    assert_valid_qr(payment, "970436", "0123456789", "200000")
    assert room.balances()["Minh"] == -200_000


@scenario("UC09-S02", "boundary", "S4.1", baseline="UC09-TC04")
def test_exact_amounts(system):
    """Debts of 216,666 and 1 VND are encoded unrounded; zero and 14 digits are refused."""

    room = system.room()
    room["Minh"].add_bank("9876543210", "TRAN VAN MINH", "970422")
    for text, amount in (
        ("Mua nồi 650k cho Lan, Huy và tôi", 216_666),
        ("Mua kẹo 2đ cho An và tôi", 1),
    ):
        payer = "Lan" if amount > 1 else "An"
        room["Minh"].log(text).agree(*(("Lan", "Huy") if amount > 1 else ("An",)))
        assert (payer, "Minh", amount) in room.transfers()
        payment = pay(room, payer, "Minh", amount).json()["payment"]
        assert_valid_qr(payment, "970422", "9876543210", str(amount))
    for amount in (0, 10**13):
        assert pay(room, "Lan", "Minh", amount).status_code == 422


@scenario("UC09-S03", "error", "S4.3", baseline="UC09-TC05")
def test_recipient_without_bank_account(system):
    """An gets no QR code because Huy has no bank account; the debt stays."""

    room = system.room()
    confirmed_debts(room)
    refused = pay(room, "An", "Huy", 100_000)
    assert refused.status_code in (404, 409, 422)
    assert "ngân hàng" in refused.json()["detail"]["message"]
    assert "vietqr" not in refused.text
    plan = room["An"].api("GET", "/settlement-plan").json()
    assert plan["pending_payments"] == []
    assert not any(t["recipient_has_bank_account"] for t in plan["transfers"])
    assert room.balances()["An"] == -100_000


@scenario("UC09-S04", "alternative", "S4.4", baseline="UC09-TC06")
def test_wrong_bank_details(system):
    """Minh reports wrong details; the code is withdrawn and the next one uses the new account."""

    room = system.room()
    confirmed_debts(room)
    lan = room["Lan"]
    lan.add_bank()
    first = pay(room, "Minh", "Lan", 200_000).json()["payment"]
    report = room["Minh"].api("POST", f"/payments/{first['id']}/wrong-bank")
    assert report.status_code == 200
    assert "nhắc Lan" in report.json()["notice"]
    assert report.json()["payment"]["status"] == "CANCELLED"
    assert room["Minh"].api("POST", f"/payments/{first['id']}/paid").status_code == 409

    account = lan.add_bank("1111222233", "NGUYEN THI LAN", "970407")
    lan.api("POST", f"/bank-accounts/{account['id']}/default")
    second = pay(room, "Minh", "Lan", 200_000).json()["payment"]
    assert_valid_qr(second, "970407", "1111222233", "200000")
    assert ("Minh", "Lan", 200_000) in room.transfers()


@scenario("UC09-S05", "alternative", "S4.5")
def test_manage_bank_accounts(system):
    """Lan adds two accounts, switches the default and removes one; Huy cannot touch them."""

    room = system.room()
    lan, huy = room["Lan"], room["Huy"]
    codes = {bank["bin"]: bank["short_name"] for bank in lan.api("GET", "/banks").json()["banks"]}
    assert codes["970436"] == "Vietcombank"
    first = lan.add_bank()
    second = lan.add_bank("1111222233", bank="970407")

    def accounts() -> dict[str, bool]:
        listed = lan.api("GET", "/bank-accounts").json()["bank_accounts"]
        return {account["account_number"]: account["is_default"] for account in listed}

    lan.api("POST", f"/bank-accounts/{second['id']}/default")
    assert accounts() == {"0123456789": False, "1111222233": True}
    assert huy.api("DELETE", f"/bank-accounts/{first['id']}").status_code in (403, 404)
    assert huy.api("POST", f"/bank-accounts/{first['id']}/default").status_code in (403, 404)
    assert huy.api("GET", "/bank-accounts").json()["bank_accounts"] == []
    assert lan.api("DELETE", f"/bank-accounts/{first['id']}").status_code == 200
    assert accounts() == {"1111222233": True}


@scenario("UC09-S06", "error", "S4.5")
def test_invalid_bank_account(system):
    """An unknown bank, a five-digit number and an empty name are refused."""

    huy = system.room()["Huy"]
    valid = {"bank_bin": "970436", "account_number": "0123456789", "account_name": "HUY"}
    for change in ({"bank_bin": "000000"}, {"account_number": "12345"}, {"account_name": " "}):
        assert huy.api("POST", "/bank-accounts", json=valid | change).status_code == 422, change
    assert huy.api("GET", "/bank-accounts").json()["bank_accounts"] == []
