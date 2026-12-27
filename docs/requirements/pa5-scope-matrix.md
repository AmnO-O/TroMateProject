# TroMate · PA5 implementation and test scope

Group 06 · SCRUM-146 · **Draft for QA review** · 12 December 2026

**Huỳnh Chí Tôn (Product Owner)** is the sole assignee for SCRUM-146. The matrix links the product scope to Sprint 5 work and the expected behaviour of each feature.

The PA5 baseline covers **11 use cases**. Six have working paths in v0.2.0 and five require new implementation. The team completes the planned features before formal testing. D1–D6 remain outside PA5. No additional features are included.

## Baseline and decision rules

- **Release evidence** comes from [v0.2.0](https://github.com/AmnO-O/TroMateProject/tree/v0.2.0/src/backend) (`54ef0d5`). Paths below are relative to `src/backend/app/` at that tag. This is a source review. Test results must come from the PA5 build.
- **Course requirements** come from `PA5-14A01.pdf`, §§a–c (pp. 1–3) and General Grading Criteria (pp. 4–5). The assignment sets the implementation and testing requirements. It does not enumerate TroMate features.
- **Product scope** follows `docs/requirements/vision.md` §§1.2, 5 and 8 and `docs/management/MVP_plan.md` Part I §2. SCRUM-146 maps this scope to the PA5 release.
- **Expected behaviour** follows `docs/usecase-specification/usecase-specification-v3.0.docx` §§1.3 and 2.1–2.15. Eligible text expenses use the adopted room window of 1–30 days, with manual approval when no window exists. This supersedes the Vision's fixed 60 seconds. The recipient confirms payment under BR07, even when someone else is treasurer.
- **Sprint commitments** are proposed from `docs/management/weekly-reports/weekly-report-08.md`, “Next week's goals”. T numbers refer to weekly reports. Week 06 supplies the individual split of T13–T15 grouped in Week 08. An asterisk marks a proposed assignment beyond those reports.

## Traceability matrix

**Implemented** covers only the behaviour named in the row. **Planned** means Sprint 5 work awaiting release evidence. **Deferred** excludes the row from delivery and routine testing. Each ID can be cited in implementation and QA issues. The acceptance column defines the expected result for that ID.

| ID | Vision / v3.0 / work item | Status and v0.2.0 evidence | Acceptance criteria or exclusion | Dependencies | Owner |
| --- | --- | --- | --- | --- | --- |
| R1 | F1 · UC01 text · SCRUM-123/136 | Implemented · `bots/aiogram_bot.py`, `services/expense_service.py` | The creator can preview, edit or cancel a draft. Sharing creates one Pending expense with the creator as payer and already agreed. Balances stay unchanged until confirmation. | R2, room membership | TVNKiet |
| R2 | F1 · UC03b · BR05–06 | Implemented in part · `services/expense_parser.py` supports equal and exact-amount splits. The payer-absent remainder correction is planned in S12. | Shares are positive and sum to the total. Invalid totals are rejected. The payer receives the remainder when participating. Full BR05 conformance also requires S12 to pass, assigning the remainder to the first listed participant when the payer is absent. | Active members, categories, S12 | TVNKiet |
| R3 | F2 · UC05 · SCRUM-124/137 | Implemented · `services/expense_service.py`, `api/mini_app.py` | A reasoned rejection freezes the expense. Only the creator can edit or cancel. Editing clears other votes. Final agreement posts once, even after a repeated action. | R1, versioned approvals, ledger | HCTon |
| R4 | F2 · UC06 · BR02–03 | Implemented · lazy resolution in `ExpenseService.resolve_room` | With room action CONFIRM, the next bot or Mini App interaction resolves an eligible overdue Pending item once. No early posting, stale deadline after edit, or automatic posting for manual-only items. | R3, configured room, controllable clock | NGHao* |
| R5 | F6 · UC07 · SCRUM-125/126 | Planned for completion · `services/debt_engine.py` and `services/balance_service.py` provide greedy settlement. The minimum-transfer target remains unimplemented. | The /balance command and API agree. Every plan settles all balances and uses the globally minimum number of transfers. For C1 +600, C2 +500, C3 +400, D1 −900 and D2 −600 VND, the fixture requires exactly 3 transfers (D2→C1 600, D1→C2 500, D1→C3 400), while tagged greedy returns 4. A zero-debt room shows no transfers. Minimum-transfer behaviour is complete only after the exact solver and its tests pass. | Confirmed ledger entries, exact settlement solver | NGHao |
| R6 | F10 · UC11 · SCRUM-125 | Implemented · `api/mini_app.py`, `core/init_data.py` | A valid Telegram session shows room balances, recent expense statuses and the caller's shares. Invalid credentials disclose no room data. | Telegram init data, R5 | NGHao |
| S1 | F1/F3 · UC01-AF01–02, UC03a · T13 | Planned · OCR spike only | The member sees receipt items and total beside the photo and can correct values or retry. Only confirmed values reach R2. Shared receipts require manual approval. After 10 monthly Free scans, the bot offers text entry. | Photo upload, OCR, scan counter, R1–R3 | NGHao |
| S2 | F6 · UC07 · T14 | Planned · extend R5 | The caller sees transfers and total due. Pay opens the selected debt. Settlement recalculates balances without changing unrelated obligations. | R5, stable transfer IDs, S3 for settlement | TVNKiet |
| S3 | F7 · UC08 · BR07 | Planned · payment model only | “I have paid” sets Awaiting confirmation. Evidence alone leaves balances unchanged. Non-receipt puts the transfer Under review. Only the recipient can settle it, exactly once. Notify both parties. | Transfer ID, S4 or bank details, ledger | TVNKiet* |
| S4 | F7 · UC09 · T15 | Planned · bank model only | Decoded VietQR matches the displayed bank, account, VND amount and transfer reference. Missing or disputed details suppress the QR code. Scanning leaves the debt Outstanding. | Recipient bank data, transfer ID, QR encoder | TVNKiet |
| S5 | F4 · UC04, UC03a · T17.1 | Planned · no meter flow | The Room Rep checks electricity or water digits. The bot requests missing prior readings or tariffs, blocks negative usage and duplicate periods, and displays usage × tariff before sharing for manual approval. | S1 image reader, period readings, tariff, R2–R3 | TVNKiet |
| S6 | F3/F4 · UC04-AF01 · T17.2 | Planned · no invoice flow | The invoice shows rent, utilities, surcharges and total, with discrepancies flagged against available readings. The Room Rep can correct charges and review the split before sharing a Pending rent expense without a deadline. | S1, S5 for comparison, R2–R3 | HCTon |
| S7 | F8 · UC10 · T18.1 | Planned · R3 dispute reminders serve a different purpose | The scheduler sends one reminder at each threshold (24 h and 48 h from first appearance in the plan) only for Outstanding transfers. Retries skip reported, disputed and settled payments. | Persisted transfer status, scheduler, S3 | NGHao |
| S8 | F8/F7 · UC10 · T18.2 | Planned · no debt reminder template | The reminder politely tags the debtor and shows recipient and amount. Pay opens the transfer’s UC08/VietQR flow. Viewing details leaves the debt unchanged. | S7, Telegram buttons, S3–S4 | PHNam |
| S9 | F10 · UC11 · T19.1 | Planned · extend R6 | The API returns room history and the caller’s outstanding transfers. It rejects tampered sessions and cross-room access. Empty rooms return zero and empty lists. | R6, membership, S2 | NGHao |
| S10 | F10 · UC11 · T19.2 | Planned · extend existing Mini App | Room overview agrees with /balance. History shows status and personal share. Opening a Pending item offers only the caller's permitted actions. | S9, R3 | PHNam |
| S11 | F10 · UC11 · T19.3 | Planned · initial dashboard only | Each member sees their own net balance, who owes whom and outstanding transfers. Two accounts show their respective values. An empty room shows zero. | S9, S2 | PHNam |
| S12 | F1 · UC03b · BR05 | Planned · proposed correction. The tagged parser selects the alphabetically first name when the payer is absent. | For 101 VND split between Zed then An, with a separate payer, Zed receives 51 and An receives 50. Preview and posting preserve input order. | R2, ordered participants | TVNKiet* |
| D1 | F10 · UC12 | Deferred | Custom category management is outside Week 08 goals. Keep existing category selection in R2. | — | — |
| D2 | F2/F10 · UC13 | Deferred | Room voting is outside the planned work. R4 tests use a preconfigured window. | — | — |
| D3 | F10 · UC14 | Deferred | Operator usage statistics have no Sprint 5 commitment. They are distinct from member spending reports. | — | — |
| D4 | F2/F10 · UC15 | Deferred | Window change requests depend on the deferred vote flow. | D2 | — |
| D5 | F5, F8, F9, F10 | Deferred | Exclusions include anomaly detection, meme generation, monthly analytics, full dashboard drill-down and general admin controls. The MVP plan defers monthly reporting despite the earlier development plan's Build 3 target. | — | — |
| D6 | Vision §§1.2, 5, 8 | Deferred / out of scope | Exclusions include chores and trash scheduling, shared room fund, move-in asset/deposit checklist, direct Zalo integration, automated transfers, multiple currencies and splits beyond equal/custom. | — | — |

Owner codes follow Week 08. NGHao is Nguyễn Gia Hảo, TVNKiet is Trịnh Võ Nam Kiệt, HCTon is Huỳnh Chí Tôn, PHNam is Phạm Hữu Nam and CQHung is Cao Quảng Hưng.

**Implementation notes.** R2 remains partially implemented until S12 corrects the BR05 discrepancy in the tagged parser. R5 retains the Vision/MVP minimum-transfer target. Although UC07 v3.0 describes greedy matching, completing R5 requires an exact algorithm, such as zero-sum partition dynamic programming, and tests for global optimality. S3 completes the settlement flow used by S2, S4 and S8. Week 08 names VietQR without assigning the full payment lifecycle. R4 covers interaction-triggered resolution only. Independent scheduling and pre-deadline notices remain deferred. Week 08 lists SCRUM-138 at 90%, so accelerated testing depends on verified duration settings. R2 excludes unverified percentage parsing from text.

## PA5 test requirements

| Use cases | Matrix IDs | Documented cases (§b) | Automated system/UI scenarios (§c.2) |
| --- | --- | ---: | ---: |
| UC01, UC03b, UC05, UC06, UC07, UC11 | R1–R6 plus S1, S2, S9–S12 | 6 × 3 = 18 | 6 × 5 = 30 |
| UC03a, UC04, UC08, UC09, UC10 | S1, S3–S8 | 5 × 3 = 15 | 5 × 5 = 25 |
| **Minimum for 11 use cases** | **R1–R6 and S1–S12** | **33** | **55** |

Each implemented use case requires at least three documented cases and five automated system/UI scenarios. QA tracks UC03a, UC03b and UC09 individually even when a parent flow exercises them. The figures above are planning minimums. A scenario may contribute to both columns when the evidence meets both requirements.

### Test cases and defect report · §b, p. 1

QA reuses applicable PA4 cases and documents steps and expected results for gaps. Testers execute every case in the PA5 suite, including reused cases beyond the minimum. The test case template records Actual Result, Status (Passed/Failed), Tester and Date Tested. The report lists all defects, including those still open at presentation, and totals the use cases tested, cases executed, passes, failures and defects.

### Automated testing and coverage · §§c.1–c.4, pp. 1–3

| Workstream | Required evidence |
| --- | --- |
| Unit testing | An agent for each main component generates, runs and reports tests unattended. Components include parsing and OCR adapters, expense and balance services, settlement, scheduling, API handlers and repositories. Tests mock external dependencies and assert normal, boundary and error outcomes. The README gives one command for the unit suite. |
| System/UI testing | Scenarios run against the working application through Telegram and the Mini App. Each scenario ID maps to its use case and features. The README lists the commands. |
| Functional coverage | QA counts each release feature once, including untested features, and separates distinct functions within a row. S12 belongs to the split feature. Automated system tests must exercise **at least 80%** of features (distinct features exercised ÷ total features × 100). |
| Code coverage | Unit and system runs each require **at least 80% statement coverage**. The running application collects coverage during system tests. Each suite reports statement/line, method/function and branch coverage separately. The rubric specifies no method or branch threshold. |
| Automated test report | One document contains the agent/component list, test names, scripts and Passed/Failed results, scenario-to-feature mapping, functional coverage calculation and both code coverage reports with screenshots or tool exports. |

## Test Plan alignment

The system Test Plan (`docs/test/TestPlan.docx`, Scope and Table 1) covers 15 use cases and calls for every basic and alternative flow before v1.0. This release matrix excludes UC12–UC15 (D1–D4) and limits some flows, including UC06 (R4) and UC11 (R6, S9–S11). The 11-use-case figures therefore cover a narrower scope than the current Test Plan.

**Cao Quảng Hưng (QA/Tester)** is the recommended reviewer for test coverage. The review focuses on the differences above, reusable PA4 cases in `docs/test/TestCases.xlsx`, and gaps in manual and automated coverage. Week 08 records system test execution for UC01 and UC05 only.

The Product Owner defines expected product behaviour. QA maintains the Test Plan and coordinates execution. Trịnh Võ Nam Kiệt (Scrum Master) tracks testing tasks and defects in Jira.

| Work | Matrix IDs | Coverage and evidence |
| --- | --- | --- |
| Implementation | R1–R6, S1–S12 | Feature owners identify the build, implemented flows and any unmet criteria by row ID. |
| Manual testing | R1–R4, S1, S5–S6, S12 | Testers compare chat and Mini App results for drafts, corrections, disputes, expiry and manual-only bills, including balances before and after approval. |
| Manual testing | R5–R6, S2–S4, S7–S11 | Two accounts exercise reminders, QR, payment reporting and receipt confirmation. Checks cover history, empty states and room isolation. |
| Automated testing | R1–R4, S1, S5–S6, S12 | Parser and image fixtures cover quotas, meter arithmetic, duplicate periods and rounding. Controlled clocks and ledger assertions cover expiry and stale votes. |
| Automated testing | R5–R6, S2–S4, S7–S11 | R5 tests assert the 3-transfer fixture and compare small balanced fixtures with an independent exhaustive optimum, as well as checking net conservation. Other scenarios cover QR payloads, recipient authorization, duplicate callbacks, reminder thresholds, session validation and per-user responses. |
