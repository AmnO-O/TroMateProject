"""Release features of the PA5 scope matrix, the denominator of functional coverage.

Each entry is one distinct function of a matrix row (docs/requirements/pa5-scope-matrix.md).
Functions the release does not offer stay in the list, so they lower the result.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import pytest

FEATURES: dict[str, tuple[str, str]] = {
    # ID: (use case, function)
    "R1.1": ("UC01", "Preview a text expense as a draft before anything is stored"),
    "R1.2": ("UC01", "Share a draft as one Pending expense that the payer already agreed to"),
    "R1.3": ("UC01", "Edit a draft before sharing"),
    "R1.4": ("UC01", "Cancel a draft without storing anything"),
    "R1.5": ("UC01", "Turn off auto-confirmation for one expense"),
    "R1.6": ("UC01", "Refuse entries without an amount or outside the room's group"),
    "R1.7": ("UC01", "Record an equal-split expense from the Mini App form"),
    "R1.8": ("UC01", "Tag the participants when an expense is shared"),
    "R2.1": ("UC03b", "Split equally and give the remainder to a participating payer"),
    "R2.2": ("UC03b", "Split by exact amounts, in the message or the Mini App"),
    "R2.3": ("UC03b", "Reject custom shares that do not add up to the total"),
    "R2.4": ("UC03b", "Understand Vietnamese amount formats"),
    "R2.5": ("UC03b", "Propose a category and use Other when none matches"),
    "R2.6": ("UC03b", "Refuse unknown participants and other members as payer"),
    "R2.7": ("UC03b", "Interpret messages with Gemini and fall back to the built-in parser"),
    "R2.8": ("UC03b", "Split by percentage in the Mini App"),
    "R2.9": ("UC03b", "Ask for a missing amount and continue"),
    "R2.10": ("UC03b", "Offer the member list when a name is not recognised"),
    "R2.11": ("UC03b", "Choose the category or participants of a text draft from a list"),
    "S12.1": ("UC03b", "Give the remainder to the first listed participant without the payer"),
    "R3.1": ("UC05", "Agree, and post to the ledger once when everyone agreed"),
    "R3.2": ("UC05", "Reject with a reason, which freezes the expense"),
    "R3.3": ("UC05", "Add a reason to a Disputed expense"),
    "R3.4": ("UC05", "Creator edits: other votes are cleared and a new version is reviewed"),
    "R3.5": ("UC05", "Creator cancels an unconfirmed expense"),
    "R3.6": ("UC05", "Offer and accept only the actions the member's role permits"),
    "R3.7": ("UC05", "Refuse actions on an outdated version or a closed expense"),
    "R3.8": ("UC05", "Notify members about rejections and about being added or removed"),
    "R3.9": ("UC05", "Remind the creator of a Disputed expense"),
    "R4.1": ("UC06", "Confirm an eligible overdue expense once and post it to the ledger"),
    "R4.2": ("UC06", "Leave expenses alone before their deadline, or once disputed or cancelled"),
    "R4.3": ("UC06", "Never auto-confirm manual-approval expenses"),
    "R4.4": ("UC06", "Restart the deadline after an edit with the window latched at sharing"),
    "R4.5": ("UC06", "Remind members who have not responded before the deadline"),
    "R4.6": ("UC06", "Confirm an overdue expense on the next bot or Mini App interaction"),
    "R4.7": ("UC06", "Post an auto-confirmation notice in the group"),
    "R5.1": ("UC07", "Show the same balances and transfers in /balance, /debts and the API"),
    "R5.2": ("UC07", "Settle all balances with the minimum number of transfers"),
    "R5.3": ("UC07", "Show no transfers in a room without debt"),
    "R5.4": ("UC07", "Leave unconfirmed expenses out of the plan and say so"),
    "R6.1": ("UC11", "Open the room for a valid Telegram session"),
    "R6.2": ("UC11", "Disclose nothing to invalid, expired or forged sessions"),
    "S1.1": ("UC03a", "Read merchant, items and total from a receipt photo sent to the bot"),
    "S1.2": ("UC03a", "Check and correct the reading beside the photo in the Mini App"),
    "S1.3": ("UC03a", "Ask for another photo when it is unreadable or not a receipt"),
    "S1.4": ("UC03a", "Ask for a total that could not be read"),
    "S1.5": ("UC03a", "Require manual approval for expenses from photos"),
    "S1.6": ("UC03a", "Stop at 10 monthly scans on the Free plan and offer text entry"),
    "S1.7": ("UC03a", "Not limit scans on the Pro plan"),
    "S1.8": ("UC03a", "Read photos locally when Gemini is unavailable"),
    "S2.1": ("UC07", "Show the member's own transfers and total due"),
    "S2.2": ("UC07", "Open the selected debt from a payment link"),
    "S2.3": ("UC07", "Recalculate after a settlement without changing other debts"),
    "S3.1": ("UC08", "Report a payment, which waits for confirmation and changes no balance"),
    "S3.2": ("UC08", "Attach a payment screenshot that only the room can open"),
    "S3.3": ("UC08", "Let only the recipient confirm, exactly once"),
    "S3.4": ("UC08", "Put a payment under review when it was not received"),
    "S3.5": ("UC08", "Cancel a payment that was not made"),
    "S3.6": ("UC08", "Remind the recipient after 24 hours without an answer"),
    "S3.7": ("UC08", "Notify both parties of payment status changes in Telegram"),
    "S3.8": ("UC08", "Pay and confirm from a Mini App screen"),
    "S3.9": ("UC08", "Advise a payer who is unsure whether the transfer succeeded"),
    "S4.1": ("UC09", "Encode bank, account, amount and reference in a valid VietQR payload"),
    "S4.2": ("UC09", "Return a scannable QR image with the readable payment details"),
    "S4.3": ("UC09", "Show no QR code when the recipient has no bank account"),
    "S4.4": ("UC09", "Withdraw the QR code when bank details are reported wrong"),
    "S4.5": ("UC09", "Manage own bank accounts and the default account"),
    "S4.6": ("UC09", "Show the QR code and bank accounts on a Mini App screen"),
    "S4.7": ("UC09", "Copy the payment details when the QR code cannot be scanned"),
    "S5.1": ("UC04", "Read an electricity or water meter photo"),
    "S5.2": ("UC04", "Calculate usage × tariff and share it for manual approval"),
    "S5.3": ("UC04", "Ask for a missing previous reading or tariff"),
    "S5.4": ("UC04", "Block negative usage"),
    "S5.5": ("UC04", "Block a second bill for the same period"),
    "S5.6": ("UC04", "Let only the Room Rep record bills"),
    "S5.7": ("UC04", "Carry a confirmed reading over as the next previous reading"),
    "S5.8": ("UC04", "Record a meter bill on a Mini App or bot screen"),
    "S6.1": ("UC04", "Itemise rent, utilities and surcharges of a landlord invoice"),
    "S6.2": ("UC04", "Flag differences from readings and from the printed total"),
    "S6.3": ("UC04", "Prefill the invoice form from a photo"),
    "S6.4": ("UC04", "Share the invoice as a Pending rent expense without a deadline"),
    "S6.5": ("UC04", "Change participants or shares of a bill before sharing"),
    "S7.1": ("UC10", "Send one reminder 24 hours after a debt appears"),
    "S7.2": ("UC10", "Send a second and last reminder at 48 hours"),
    "S7.3": ("UC10", "Skip debts whose payment is reported or settled"),
    "S8.1": ("UC10", "Address the debtor with recipient and amount, privately or in the group"),
    "S8.2": ("UC10", "Start the payment with its QR code from the reminder's Pay button"),
    "S8.3": ("UC10", "Offer the room balance when the recipient has no bank account"),
    "S8.4": ("UC10", "Show the expenses behind a debt from the reminder"),
    "S9.1": ("UC11", "Return room history and the member's outstanding transfers"),
    "S9.2": ("UC11", "Reject access to another room"),
    "S9.3": ("UC11", "Return zero and empty lists for an empty room"),
    "S10.1": ("UC11", "Show an overview that agrees with /balance"),
    "S10.2": ("UC11", "Show status and own share in the history, with filters"),
    "S10.3": ("UC11", "Open a Pending expense from the history for review"),
    "S11.1": ("UC11", "Show each member their own net balance and who owes whom"),
    "S11.2": ("UC11", "Show confirmed spending by category"),
}  # fmt: skip


RELEASE_USE_CASES = tuple(sorted({use_case for use_case, _ in FEATURES.values()}))


def scenario(id: str, path: str, *features: str, baseline: str = "") -> pytest.MarkDecorator:
    """Tag a test with its scenario ID, path type, covered features and baseline test cases.

    ``path`` is normal, alternative, boundary or error. ``baseline`` names the cases of
    ``docs/test/TestCases.xlsx`` that the scenario automates.
    """

    assert path in {"normal", "alternative", "boundary", "error"}
    details: dict[str, Any] = {
        "id": id, "path": path, "features": list(features), "baseline": baseline,
    }  # fmt: skip
    return pytest.mark.scenario(**details)


class KnownDefect(Exception):
    """The expectation inside ``specified()`` is not met."""


def known_defect(defect: str, reason: str) -> pytest.MarkDecorator:
    """Mark a scenario whose ``with specified():`` block the release does not satisfy yet.

    It is reported as failed and covers no feature. A failure anywhere else in the scenario is a
    normal failure. Once the defect is fixed the run fails until this marker is removed.
    """

    return pytest.mark.xfail(strict=True, raises=KnownDefect, reason=f"{defect}: {reason}")


@contextmanager
def specified() -> Iterator[None]:
    """Wrap the expectations that fail because of the scenario's known defect."""

    try:
        yield
    except AssertionError as error:
        raise KnownDefect(str(error)) from error
