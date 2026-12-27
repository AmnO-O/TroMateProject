# UC05 regression verification — SCRUM-130

Date: 2026-12-12. Branch: `fix-uc-05`.

## Scope and behavior

DEF-02 was reported against v0.2.0 (`54ef0d5`). The current branch already includes
the group card's single **Xem khoản chi** link from `3d188e9`. Each member opens
their own Mini App review screen, which offers the actions below. Backend
authorization applies independently of which buttons are visible.

| Expense state | Creator | Participant | Other room member |
|---|---|---|---|
| Pending | Edit, Cancel | Agree, Reject | Read only |
| Disputed | Edit, Cancel | Add reason | Read only |
| Confirmed / Cancelled | Read only | Read only | Read only |

This update corrects the misleading creator Agree/Reject error and resets form
visibility, validation, submit state and existing edit rows when the review screen
reloads after HTTP 409. Reject with Other also requires a note in the browser.

## Test case correspondence

| QA cases | Automated coverage |
|---|---|
| TC01, TC06, TC08, TC10, TC12, TC14 (DEF-02) | `test_uc05_browser.py::test_review_actions_follow_role_and_status` covers all 12 state/role combinations. `tests/db/test_uc05_review.py::test_review_role_permissions_and_forged_actions` verifies the real service's permission flags and rejects unauthorized actions without changing the version/status. |
| TC02–05, TC07, TC11, TC13, TC15 | Browser tests submit Agree, Reject, Add reason, Edit and Cancel from the shared review link; required reasons prevent empty submissions. Existing DB tests verify approval changes, rejection reasons, editing, cancellation and balances. |
| TC09, TC19, TC20 | Browser tests cover stale links, latest revision links, read-only closed expenses and conflicts that change permissions. DB tests cover stale votes and closed-state conflicts. |
| TC16, TC17 | Existing DB tests cover manual categories and restarting the expense's saved window. |
| TC18, TC21 | Existing DB tests cover added/removed-member notices, additional dispute reasons and creator notifications. |
| TC22 | The reminder test uses a 10-minute interval, verifies no early reminder, two deliveries while the expense remains Disputed, and stops reminders after either creator Edit or Cancel. Due times are advanced in the test DB; this is not a wall-clock Telegram test. |

## Reproduction and commands

Before the form fix, Chromium reproduced an invisible Edit form following HTTP
409: `test_conflict_reopens_edit_without_duplicate_rows_or_disabled_submit`
failed, while the other 19 initial browser cases passed.

Run from `src/backend`:

```bash
uv sync --all-extras
uv run playwright install chromium
uv run pytest --ignore=tests/db -k 'not e2e_latency_fallback_vs_gemini' -q
uv run pytest tests/db --run-db-tests -q
uv run ruff check .
```

The DB fixture reads `TEST_DATABASE_URL` from the process environment first, then
the backend `.env`. Schema reset requires explicit `--run-db-tests` on that run.
It refuses application DB aliases after normalizing Neon pooler/direct endpoints,
loopback addresses and default PostgreSQL ports. Other aliases may not be detectable;
the opt-in must only be used with a separate disposable database.

PR #34 safety-review follow-up: 12 safety tests passed; the 54 DB cases skipped
without opt-in even with a URL configured. With opt-in, all four real PostgreSQL
migration tests passed in 39.60 seconds. Safety tests mock reset/migration calls
to verify absent consent and application aliases cannot reach destructive work.

## Results

- Non-DB suite: **218 passed, 2 skipped, 1 deselected** in 39.75 seconds.
  The skipped cases are the opt-in live Gemini benchmark and a duration parameter
  that equals the production default. The separate Gemini latency benchmark was
  deselected. No UC05 browser test was skipped.
- Chromium: **23 passed** in 11.23 seconds on the final browser test assertions.
- PostgreSQL full run: **50 passed, 4 failed** in 439.28 seconds. The four new
  permission cases initially assumed that every denied action used the same
  error message; Edit/Cancel already have their own role-specific errors.
  After correcting that test assertion, all four states passed on rerun:
  **4 passed, 15 deselected** in 84.76 seconds. All 54 database cases have thus
  passed across the full run and targeted rerun; this was not one clean full run.
- Ruff check, formatting for changed Python files and `git diff --check` passed.

## Evidence limits

Chromium runs the shipped HTML with mocked Telegram initialization and API
responses. PostgreSQL tests separately exercise real migrations, transactions,
permissions, delivery jobs and ledger behavior. This does not establish Telegram
client rendering or actual Bot API delivery on the tester's QA deployment.

The two historical `TestCases.xlsx` files retain their original Actual Result,
Fail/Blocked statuses and pending-retest remarks. A QA retest of the deployed
build must supply new screenshots/logs before changing those results. UC01
DEF-01, DEF-03 and DEF-04 are outside this UC05 update.
