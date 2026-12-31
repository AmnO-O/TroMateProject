# TroMate · Project overview and individual contributions

[Ôn vấn đáp bằng tiếng Việt · Nội dung từng người và bài tập hỏi chéo](pa5-oral-review-vi.md)

Group 06 · PA5 oral exam · [Demo and rehearsal checklist](pa5-demo-script.md)

## What the team built

Students sharing a room often pay for groceries and utilities at different times. A group chat records what people said, but a message alone does not tell the room which amounts everyone accepted or who has repaid whom. TroMate keeps quick entry in Telegram and opens an embedded Mini App for review, history and settlement. The primary users are roommates, including the room representative who handles shared bills.

**Three different events change three different things.** Sharing creates a visible claim. Confirming the expense records what people owe. Confirming receipt of money settles a debt. A QR code, a screenshot or a payer’s report cannot replace the recipient’s confirmation.

### The 11 use cases in one workflow

| Stage | Requirement | What users can verify |
| --- | --- | --- |
| Capture · UC01, UC03a, UC03b | Enter an expense as text or send a photo. Parse the amount, participants and shares. | The sender checks the draft before sharing. With whole VND, a 100,000 split among three gives 33,334 to the participating payer and 33,333 to each other person. If the payer is excluded, the first listed participant takes the remainder. |
| Utilities · UC04 | The room representative records meter readings or checks a landlord invoice. | A meter bill uses the difference between readings times the tariff. An invoice combines rent, utilities and surcharges. Both require manual review. |
| Review · UC05, UC06 | A participant agrees or disputes with a reason. The creator can edit or cancel an unconfirmed purchase. | An edit clears other votes. A dispute freezes approval. Eligible pending text expenses may auto-confirm at the deadline. Photos and utility bills need manual approval. |
| Net balances · UC07 | Derive a transfer plan from confirmed ledger entries. | A pending expense does not change the plan. If Lan owes Minh 100,000 and Minh owes Huy 100,000, a single Lan-to-Huy transfer preserves all three net positions. |
| Repayment · UC08, UC09, UC10 | Generate payment details, let the debtor report payment, let the recipient confirm or dispute it, and remind debtors about outstanding transfers. | VietQR encodes payment details. Reporting a payment leaves balances unchanged. Only receipt confirmation posts settlement. |
| Visibility · UC11 | Show the room overview, balances and filtered history. | Users see spending by category, their own share and status. A member of another room cannot read the data. |

The [scope matrix](../../pa/PA5-Group06/requirements/pa5-scope-matrix.md) defines the release boundary. UC12–15 cover custom categories, voting, operator statistics and review-window changes. They are outside the 11-use-case baseline even where implementation or tests exist. The matrix records planning status. Use the linked reports for execution results.

### Follow one purchase through the code

1. **Input.** Huy sends `/new Mua đồ chợ 300k cho Lan, Minh và tôi`. FastAPI receives the Telegram update and hands it to aiogram. The parser resolves 300,000 VND and three people. `services/split_math.py` calculates the shares. An belongs to the room but is outside this expense.
2. **Draft and review.** Sharing creates a pending expense. Huy has already agreed. The Mini App sends the action to `api/mini_app.py`. The server validates the Telegram session and checks room, participant, expense version and action eligibility. A hidden button alone cannot enforce a permission.
3. **Commit.** In `services/expense_service.py`, follow `review` → `_review` → `_post_ledger`. Lan’s agreement makes 2/3 with zero balance change. Minh’s final agreement commits confirmation and ledger entries together through the unit of work. A failure rolls the transaction back. A replay of the closed action returns HTTP 409 in UC05-S01.
4. **Read.** PostgreSQL stores the entries. Huy’s credit is 300,000 − 100,000 = 200,000. Lan and Minh are each at −100,000. An stays at zero. The sum is zero. `services/balance_service.py` reads balances and `services/debt_engine.py` computes the transfers. Both debtors must pay, so two transfers are already minimal in this example.
5. **Settle.** If Lan reports paying Huy, the ledger still shows the debt. When Huy confirms receipt, Lan reaches zero, Huy is still owed 100,000 and Minh still owes 100,000. This last step is an example beyond the live demo.

Code paths below are relative to [src/backend](https://github.com/AmnO-O/TroMateProject/tree/1f3af72/src/backend). Scenario IDs refer to the [system report](../../pa/PA5-Group06/system-tests/report.md). The links identify work on a shared feature. They do not imply that one person wrote every component.

## Who contributed what from PA0 to PA5

The [Jira task list](https://apcs24-cs300.atlassian.net/jira/software/projects/SCRUM/list/VdSqdpb?jql=project%20%3D%20SCRUM%20AND%20issuetype%20%21%3D%20Epic%20ORDER%20BY%20key%20ASC) identifies assignees. The [weekly reports](https://github.com/AmnO-O/TroMateProject/tree/1f3af72/docs/management/weekly-reports) record work by week, including work shared across assignments. For later work, see [W09–W12](https://github.com/AmnO-O/TroMateProject/tree/c5a5a2a/docs/management/weekly-reports). A task assignment establishes responsibility. It does not establish sole authorship or prove delivery. The summaries below distinguish research, writing, design, implementation and testing.

### Huỳnh Chí Tôn · Product Owner and Business Analyst

- **PA0–PA1 · Problem and users.** Jira assigns Tôn the project idea, target users and environments, feature priorities and MVP selection (SCRUM-7, 8, 10, 19), plus repository access for members and TAs (SCRUM-3). W01 credits Tôn with the nine-response survey, kickoff with Kiệt and proposal consolidation and review with Hào. W02 credits Tôn and Hào jointly with the MVP scope decision.
- **PA1–PA2 · Vision and personas.** Tôn defined the roommate and room representative personas (SCRUM-67, 68), wrote and reviewed the [Vision](https://github.com/AmnO-O/TroMateProject/blob/1f3af72/docs/requirements/vision.md) and revised it for PA2 (SCRUM-85, 89, 95). The Vision connects the problem, target users, features and quality requirements. The two roles explain why a roommate can review an expense but only the representative can submit a landlord invoice.
- **PA2–PA3 · Requirements and design diagrams.** Tôn created the [use-case diagrams](https://github.com/AmnO-O/TroMateProject/blob/1f3af72/pa/PA2-Group06/use-case-specification/diagram.png) (SCRUM-103). W05 credits him with class, sequence and state diagrams (T12.2). He designed the [system context](https://github.com/AmnO-O/TroMateProject/blob/1f3af72/pa/PA3-Group06/system-context/system-context-description_v2.docx) (SCRUM-115). The context shows external actors and systems. Hào’s component diagram describes internal components.
- **PA4 · Architecture and specification alignment.** W07 records Tôn’s Sprint 4 use-case specification review. For SCRUM-139 he prepared sections 1–4 of the [Software Architecture Document](https://github.com/AmnO-O/TroMateProject/blob/1f3af72/pa/PA4-Group06/sad/TroMate_SAD.docx) covering Introduction, Architectural Goals and Constraints, Use-Case Model and Logical View. SCRUM-124 and 137 connect UC05 implementation to the revised specification.

- **Release scope.** [PR #35](https://github.com/AmnO-O/TroMateProject/pull/35) mapped the use cases to implementation, acceptance criteria and tests. One concrete distinction is that a valid debt plan must preserve each member’s net position. The minimum-transfer criterion also checks whether a shorter valid plan exists.
- **Landlord invoice.** [PR #36](https://github.com/AmnO-O/TroMateProject/pull/36) connected itemized review to the Mini App and expense workflow. `app/services/invoice.py` calculates rent plus electricity, water and surcharges. A charge that differs from the meter estimate produces a warning. A printed total that differs from the sum blocks submission. The representative corrects the invoice before sharing it for manual approval.
- **Expense review.** [PR #27](https://github.com/AmnO-O/TroMateProject/pull/27) and [PR #34](https://github.com/AmnO-O/TroMateProject/pull/34) cover creator agreement and role-based review actions. If Huy changes 300,000 to 360,000 after Lan agrees, her old vote cannot authorize a new 120,000 share. The edited version requires a fresh review.
- **Evidence.** UC04-S06 checks the representative restriction on invoices. UC04-S08 covers a wrong printed total. UC05-S04 checks vote reset and UC05-S07 rejects stale actions. SCRUM-166 covers this rehearsal package. The oral review connects the Vision, use cases and tested outcomes.

### Phạm Hữu Nam · User research, UI design, documentation and Mini App

- **PA0–PA1.** Nam prepared interview questions, recruited participants, conducted interviews and documented evidence (SCRUM-6, 13, 15). Jira also records repository setup (2, 26) and dashboard design (69). W02 credits him with user flows, screen inventory and six wireframes.
- **PA2–PA4.** Nam explored Mini App authentication (102), shared prototype work with Kiệt (W04), designed two options per key screen (118) and finalized the UC01/UC05 UI specification (121). Jira assigns SAD sections 5–6 to Nam (141), and W09 credits Nam with the two views. W08 records the team. The writing and review split is unconfirmed.
- **Reporting and submission.** Jira assigns weekly reporting across W01–08 (86, 91, 106–108, 119, 134), PA2 and PA4 packaging (105, 135) and the PA5 deck (165). W02 credits Kiệt with preparing the first two reports. The writing and review split is unconfirmed. Nam also covers W09–12 reporting (164) and README / release verification (154).

- **User interface.** [PR #41](https://github.com/AmnO-O/TroMateProject/pull/41) connected the three Mini App tabs, quick creation, history filters and review links. `app/web/miniapp.html` refreshes overview and balance information when the range changes. A stale total would make two screens disagree about the same room.
- **History policy.** A Free room limits older settled history while keeping unresolved expenses available for review. UC11-S05 contrasts 29 and 31 days. UC11-S03 follows a pending item from history into review. UC11-S07 checks server-side room isolation.
- **Reminders.** [PR #38](https://github.com/AmnO-O/TroMateProject/pull/38) supplied bilingual messages and per-transfer payment actions. With usable recipient details, the deep link opens the selected transfer. Missing bank details lead to the room balance view. The scheduler decides when a reminder is due.
- **Presentation.** [PR #54](https://github.com/AmnO-O/TroMateProject/pull/54) contains the presentation deck. The later SCRUM-165 revision updates the description of the Mini App and separates the system-test baseline from fixes. Use the test figures below when discussing the current package.

### Nguyễn Gia Hào · Project planning, architecture, backend and test automation

- **PA0–PA2.** Hào handled registration, proposal preparation and submission (11, 14, 17), Jira / Slack setup (1, 27), the detailed schedule, plan review and revision (83, 88, 94). W01–02 also record shared proposal and MVP work with Tôn. The OCR evaluation (99) preceded the PA5 photo implementation.
- **PA3–PA4.** W05 credits Hào with the bot and webhook skeleton, early parsing work and the initial SAD overview. He designed the component diagram (116), packaged PA3 (120), worked on PostgreSQL storage and migrations (122), connected live balances (125), made test durations configurable (138) and recorded the PA4 demo (140).

- **Photo entry.** [PR #39](https://github.com/AmnO-O/TroMateProject/pull/39) connected receipt and invoice images to the OCR adapter and draft flow. `app/adapters/image_ocr.py` calls Gemini when configured and can use local OCR on failure. `app/services/bill_and_draft_service.py` turns the result into a reviewable draft. The user can correct a wrong total before sharing.
- **Scheduled work.** [PR #49](https://github.com/AmnO-O/TroMateProject/pull/49) handles outstanding-debt reminders. In `app/services/scheduler_service.py`, the scheduler claims a due reminder so concurrent workers do not both send it. UC10-S02 checks the 24-hour and 48-hour boundaries. UC10-S03 and S04 cover reported and settled debts.
- **Unit automation.** [PR #48](https://github.com/AmnO-O/TroMateProject/pull/48) organized component tests into 13 agents. A unit agent can isolate parsing or a service rule. It cannot establish that the deployed bot reaches Telegram.
- **Release fixes.** [PR #51](https://github.com/AmnO-O/TroMateProject/pull/51) addressed percentage rounding, the room representative check for meter bills and duplicate payment reports. It also added the Mini App payment screen. UC03a-S02 illustrates a correction from 248,000 to 245,000. The scripted reading demonstrates the correction flow. Live recognition accuracy needs a separate check.

### Cao Quảng Hưng · Requirements, research and quality assurance

- **PA1–PA3.** Hưng designed the expense confirmation screen (73), assessed e-wallet feasibility with a focus on MoMo (101) and wrote and revised the textual [Use-Case Specification](https://github.com/AmnO-O/TroMateProject/blob/1f3af72/pa/PA3-Group06/use-case-specification/usecase-specification-v2.0.docx) (104, 114). The feasibility study does not establish a deployed wallet integration. W05 also credits him with CI, a chat-message test corpus and the initial test plan.
- **PA4–PA5.** SCRUM-128–131 cover planning, case design, UC01/UC05 execution and the PA4 report. PA5 work spans system automation (156), automated evidence (158), workbook execution (159), reporting (160) and reconciling earlier defects (161).

- **Requirements and test plan.** [PR #17](https://github.com/AmnO-O/TroMateProject/pull/17) established the test plan. The [v3.0 role update](https://github.com/AmnO-O/TroMateProject/commit/d1b465b) clarified who can act in UC01 and UC11. Those rules give QA expected outcomes for authorized and unauthorized users.
- **System automation.** [PR #42](https://github.com/AmnO-O/TroMateProject/pull/42) exercises the running backend through webhook, API and Chromium scenarios. In `tests/system/test_uc05_review.py`, `test_everyone_agrees` checks intermediate balances, final postings and a repeated approval. A final screenshot alone would miss premature posting.
- **Workbook execution.** [PR #44](https://github.com/AmnO-O/TroMateProject/pull/44) records results for 114 cases. UC01-TC03 isolates the review window. UC01-TC13 separately checks whether “Tiền nước uống” is misclassified as a utility. Splitting those checks lets the team distinguish a timing failure from a category failure.
- **Reporting.** [PR #50](https://github.com/AmnO-O/TroMateProject/pull/50) documents automation and coverage. [PR #45](https://github.com/AmnO-O/TroMateProject/pull/45) summarizes workbook results and tracks defects. UC08-S09 exposed duplicate payment reports. The original failed run remains part of the evidence after a later fix.

### Trịnh Võ Nam Kiệt · Scrum coordination, planning, data design and integration

- **PA0–PA2.** Kiệt analyzed interview results (9), organized communication and roles (12, 59, 60), created Jira templates and working rules (66, 82), reviewed UI sketches and packaged PA1 (90, 87). W02 records the Software Development Plan including phases, builds, schedule and risks. He updated the UI prototype (97) and researched QR payments (110).
- **PA3–PA4.** W05 credits Kiệt with early database setup and Vietnamese amount normalization. He designed the ERD (117), implemented and aligned text logging (123, 136), and handled pytest and the PA4 release (126). His coordination work includes PA5 tracking (163) and package assembly (167).

- **Text entry.** [PR #16](https://github.com/AmnO-O/TroMateProject/pull/16) covers the Telegram expense flow, including Vietnamese amounts and draft handling. In the demonstration, `300k` means 300,000 VND and the named participants exclude An. [PR #40](https://github.com/AmnO-O/TroMateProject/pull/40) tests the handoff of incoming updates to aiogram in `tests/test_aiogram_webhook_handoff.py`.
- **Utilities.** The meter path in [PR #37](https://github.com/AmnO-O/TroMateProject/pull/37) calculates consumption before charging the room. UC04-S01 uses (1,380 − 1,250) × 5,000 = 650,000 VND. UC04-S03 rejects a decreasing reading. This calculation feeds the invoice comparison handled by Tôn’s review flow.
- **Debt simplification.** [Commit 31adb2b](https://github.com/AmnO-O/TroMateProject/commit/31adb2b) implements the exact solver. For up to 15 nonzero balances summing to zero, `simplify_debts` finds the largest number of independent zero-sum groups. A group of k people can settle in k − 1 transfers. More groups mean fewer transfers. Larger inputs fall back to greedy matching. UC07-S02 needs three transfers where largest-first matching takes four.
- **Settlement and QR.** In `app/services/settlement_service.py`, `create_payment`, `mark_paid` and `confirm_received` are separate actions. UC09-S01 decodes the generated QR. UC08-S01 verifies that only confirmation changes the balance. The [tracking draft](https://github.com/AmnO-O/TroMateProject/pull/43) records project coordination separately from implementation.

## Test results everyone should know

| Evidence | Recorded result | What it establishes |
| --- | --- | --- |
| [Workbook](../../pa/PA5-Group06/test/TestCases.xlsx) and [summary](../../pa/PA5-Group06/test/TestReport.xlsx) | 114 cases across 11 use cases. 74 passed, 40 failed, zero blocked. | Each row compares an expected outcome with an observed one. Multiple cases can expose the same defect. The earlier PA4 total of 153 covers 15 use cases. |
| [Unit report](../../pa/PA5-Group06/unit-tests/report.md) · `04ae0dc` | 686 tests across 13 agents. 684 passed, two skipped. Statement / method / branch coverage of 91.6% / 96.0% / 75.9%. | Component behavior and code exercised by this run. |
| Database test inventory · `1f3af72` | 82 collected tests in 14 files. The initial slide build had 73. | Collection counts available tests. A run log is needed for pass counts. |
| [System report](../../pa/PA5-Group06/system-tests/report.md) · `d22bada` | 105 of 111 passed. Six known failures. Statement / method / branch coverage of 81.5% / 83.9% / 57.6%. | FastAPI, PostgreSQL and Chromium ran with stand-ins for Telegram Bot API and Gemini. Real OCR accuracy and live delivery still need separate checks. |

**Coverage and failures measure different things.** The 111 scenarios map to 97 features. At least one scenario passed for 85 features, giving 87.6% functional coverage. Statement coverage counts executed statements. Neither measure implies every tested behavior passed.

**Defect history.** PR #51 addressed three of the six recorded failures. [Commit 07e84fb](https://github.com/AmnO-O/TroMateProject/commit/07e84fb) later added the UC06 and UC08 notifications. UC13 falls outside the release scope. Code changes alone cannot establish a new pass count.

**Shared engineering work.** W10 records backend and migration planning by Hào and Kiệt. W11 credits Kiệt, Hào and Tôn with backend and migration work, Hưng with backend QA, and Hào and Nam with reviews. W12 connects features with their test and reporting evidence.
