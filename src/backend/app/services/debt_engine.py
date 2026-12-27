"""DebtEngine: turn net room balances into a short list of suggested transfers.

Pure functions only (no database, no Telegram), so the rules can be unit-tested in isolation.

Sign convention matches ``LedgerEntry.amount_delta``: a positive balance means the room owes
the member (they should receive money), a negative balance means the member owes the room.
"""

from __future__ import annotations

from collections.abc import Hashable, Mapping
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Transfer[K: Hashable]:
    """``debtor`` pays ``creditor`` ``amount`` whole VND."""

    debtor: K
    creditor: K
    amount: int


_EXACT_SOLVER_LIMIT = 15


def _greedy_simplify[K: Hashable](balances: Mapping[K, int]) -> list[Transfer[K]]:
    order = {key: index for index, key in enumerate(balances)}
    debtors = [[-amount, key] for key, amount in balances.items() if amount < 0]
    creditors = [[amount, key] for key, amount in balances.items() if amount > 0]

    def largest_first(entry: list) -> tuple[int, int]:
        return -entry[0], order[entry[1]]

    transfers: list[Transfer[K]] = []
    while debtors and creditors:
        debtors.sort(key=largest_first)
        creditors.sort(key=largest_first)
        debtor, creditor = debtors[0], creditors[0]
        amount = min(debtor[0], creditor[0])
        transfers.append(Transfer(debtor=debtor[1], creditor=creditor[1], amount=amount))
        debtor[0] -= amount
        creditor[0] -= amount
        if debtor[0] == 0:
            debtors.pop(0)
        if creditor[0] == 0:
            creditors.pop(0)
    return transfers


def simplify_debts[K: Hashable](balances: Mapping[K, int]) -> list[Transfer[K]]:
    """Minimum-transfer debt simplification (exact zero-sum subset DP for n <= 15, greedy above).

    Balances are expected to sum to zero (double-entry ledger); non-zero-sum inputs or
    rooms with more than 15 non-zero balances fall back to greedy largest-first matching.
    """

    items = [(key, amount) for key, amount in balances.items() if amount != 0]
    n = len(items)
    if n <= 1:
        return []
    if n > _EXACT_SOLVER_LIMIT or sum(amount for _, amount in items) != 0:
        return _greedy_simplify(balances)

    full_mask = (1 << n) - 1
    subset_sum = [0] * (1 << n)
    for mask in range(1, 1 << n):
        lsb = mask & -mask
        subset_sum[mask] = subset_sum[mask ^ lsb] + items[lsb.bit_length() - 1][1]

    zero_masks = [m for m in range(1, 1 << n) if subset_sum[m] == 0]
    by_lsb: list[list[int]] = [[] for _ in range(n)]
    for z in zero_masks:
        by_lsb[(z & -z).bit_length() - 1].append(z)

    best = [0] * (1 << n)
    choice = [0] * (1 << n)
    for mask in zero_masks:
        best[mask] = 1
        choice[mask] = mask
        lsb_idx = (mask & -mask).bit_length() - 1
        for z in by_lsb[lsb_idx]:
            if z < mask and (z & mask) == z:
                rem = mask ^ z
                if best[rem] + 1 > best[mask]:
                    best[mask] = best[rem] + 1
                    choice[mask] = z

    transfers: list[Transfer[K]] = []
    cur = full_mask
    while cur:
        z = choice[cur]
        sub_balances = {items[i][0]: items[i][1] for i in range(n) if (z >> i) & 1}
        transfers.extend(_greedy_simplify(sub_balances))
        cur ^= z
    return transfers
