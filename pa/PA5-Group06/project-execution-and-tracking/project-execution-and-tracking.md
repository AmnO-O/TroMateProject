# PA5 — Project Execution and Tracking Record

**Project:** TroMate (CS300 · Group 06)  
**Issue:** [SCRUM-163](https://apcs24-cs300.atlassian.net/browse/SCRUM-163) (Epic: [SCRUM-145](https://apcs24-cs300.atlassian.net/browse/SCRUM-145))  
**Sprint:** Sprint 5 (2026-12-14 → 2026-12-28)  
**Snapshot Date:** 2026-12-26  
**Presentation:** 13:00, 2026-12-29 · **Moodle Submission Due:** 2026-12-31  
**Accountable Owner:** Kiệt Trịnh Võ Nam (Scrum Master)

---

## 1. Quick Index & Verification Links

Quick index of the repository, releases, collaboration tools, and evidence for TA/lecturer review of PA5 execution and Sprint 5 tracking.

| Item / Tool | Purpose | URL / Location | Access / Verification Note |
| --- | --- | --- | --- |
| GitHub Repository | Source code & documentation (`/src`, `/docs`, `/pa`) | https://github.com/AmnO-O/TroMateProject | **Public** repository (`main` branch) |
| Latest Tagged Release (`v0.2.0`) | PA4 baseline release (UC01 & UC05 working paths) | https://github.com/AmnO-O/TroMateProject/releases/tag/v0.2.0 | **Public** release tag (`54ef0d5`); PA5 baseline |
| PA5 Release Candidate Tag | PA5 release tag (e.g., `v0.3.0`) | _Pending_ ([SCRUM-154](https://apcs24-cs300.atlassian.net/browse/SCRUM-154)) | To be tagged after clean-clone verification |
| PA5 Demo Video (Google Drive) | PA5 working software demo recording | _Pending_ ([SCRUM-166](https://apcs24-cs300.atlassian.net/browse/SCRUM-166)) | To be uploaded during demo rehearsal |
| Jira (Sprint 5 Board) | Sprint 5 backlog, tasks, status, and defect tracking | https://apcs24-cs300.atlassian.net/jira | TA/lecturer sends a **join request** via group link |
| Slack | Team notifications, PR review pings & daily coordination | https://join.slack.com/t/cs300-se-tromate/shared_invite/zt-4dh1m05o5-LKBekZ~MCLww6Gh~3hNc4A | TA/lecturer joins via **shared invite link** |
| PA5 Scope Matrix | Traceability of 11 in-scope use cases & exclusions | `pa/PA5-Group06/requirements/pa5-scope-matrix.md` | Merged via [PR #35](https://github.com/AmnO-O/TroMateProject/pull/35) ([SCRUM-146](https://apcs24-cs300.atlassian.net/browse/SCRUM-146)) |
| Backend QA Report | Automated unit/DB/live verification for PR #37 | `docs/test/backend-qa-report.md` | Merged via [PR #37](https://github.com/AmnO-O/TroMateProject/pull/37) |
| Weekly Reports (W09–W12) | Fine-grained weekly progress & task breakdown | _In progress_ ([SCRUM-164](https://apcs24-cs300.atlassian.net/browse/SCRUM-164), branch `docs/SCRUM-164/pa5-weekly-reports`) | Drafted; pending PR merge into `main` |

---

## 2. Sprint 5 Scope & Goals

**Sprint 5 Goal (Jira):** Complete the approved PA5 MVP scope, validate implemented use cases, finish QA evidence, and prepare the presentation and submission package.

Per [SCRUM-146](https://apcs24-cs300.atlassian.net/browse/SCRUM-146) (`pa/PA5-Group06/requirements/pa5-scope-matrix.md`), the PA5 baseline covers **11 use cases** across four Jira epics:

- **In-scope (11 UCs):** UC01 (text expense), UC03a (photo OCR), UC03b (split rules, BR05–06), UC04 (meter & landlord invoice), UC05 (confirm/dispute), UC06 (interaction-triggered auto-confirm), UC07 (minimum-transfer settlement), UC08 (payment lifecycle), UC09 (dynamic VietQR), UC10 (debt reminders), UC11 (Mini App room overview & history).
- **Deferred (outside PA5):** UC12 (custom categories), UC13 (room voting), UC14 (operator usage stats), UC15 (window change requests), plus Vision D5–D6 exclusions (anomaly detection, monthly analytics, chores, shared fund, multi-currency).
- **Sprint 5 Epics:**
  - [SCRUM-142](https://apcs24-cs300.atlassian.net/browse/SCRUM-142) — PA5 — MVP Feature Completion & Release
  - [SCRUM-143](https://apcs24-cs300.atlassian.net/browse/SCRUM-143) — PA5 — Automated Testing & Coverage
  - [SCRUM-144](https://apcs24-cs300.atlassian.net/browse/SCRUM-144) — PA5 — Manual Testing & Defect Reporting
  - [SCRUM-145](https://apcs24-cs300.atlassian.net/browse/SCRUM-145) — PA5 — Project Tracking, Weekly Reports & Presentation

> **Note:** Although PR #37 delivered backend modules for UC01–UC15, formal PA5 testing and reporting remain bounded to the **11 approved use cases** defined in `pa5-scope-matrix.md`.

---

## 3. Team Roles & Ownership Summary

Every Sprint 5 work item is assigned to **one single accountable owner** in Jira.

| Member | Code | Primary Role | Assigned Issues | Done | In Progress | To Do | Story Points (Done / Total) |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| Kiệt Trịnh Võ Nam | TVNKiet | Scrum Master · Backend, Settlement & DevOps | 5 | 3 | 0 | 2 | 6 / 8 |
| Hào Nguyễn Gia | NGHao | Backend · OCR, Database & Scheduler | 4 | 1 | 0 | 3 | 3 / 9 |
| Nam Phạm Hữu | PHNam | Frontend · Mini App, Copy & Docs | 5 | 2 | 2 | 1 | 2 / 5 |
| Tôn Huỳnh Chí | HCTon | Product Owner · Scope, Invoice & Demo | 3 | 2 | 0 | 1 | 3 / 4 |
| Hưng Cao Quảng | CQHung | QA / Tester · Automated & Manual Testing | 5 | 1 | 1 | 3 | 4 / 9 |
| **Total** | | | **22** | **9** | **3** | **10** | **18 / 35** |

---

## 4. Fine-Grained Sprint 5 Task Breakdown

Live Jira snapshot taken on **2026-12-26** (`project = SCRUM AND sprint = 41`).

| Key | Epic | Summary | Owner | Priority | Pts | Due Date | Status | Evidence / PR |
| --- | --- | --- | --- | --- | ---: | --- | --- | --- |
| [SCRUM-146](https://apcs24-cs300.atlassian.net/browse/SCRUM-146) | SCRUM-142 | Freeze PA5 MVP scope and implementation-to-use-case matrix | Tôn Huỳnh Chí | Highest | 1 | 2026-12-15 | **Done** | [PR #35](https://github.com/AmnO-O/TroMateProject/pull/35) |
| [SCRUM-147](https://apcs24-cs300.atlassian.net/browse/SCRUM-147) | SCRUM-142 | Implement UC03a receipt and invoice photo OCR with multimodal input | Hào Nguyễn Gia | Highest | 3 | 2026-12-22 | **Done** | [PR #39](https://github.com/AmnO-O/TroMateProject/pull/39) |
| [SCRUM-148](https://apcs24-cs300.atlassian.net/browse/SCRUM-148) | SCRUM-142 | Implement UC04 electricity and water meter photo OCR | Kiệt Trịnh Võ Nam | High | 2 | 2026-12-22 | **Done** | [PR #37](https://github.com/AmnO-O/TroMateProject/pull/37) |
| [SCRUM-149](https://apcs24-cs300.atlassian.net/browse/SCRUM-149) | SCRUM-142 | Implement UC04 landlord invoice breakdown and review | Tôn Huỳnh Chí | High | 2 | 2026-12-22 | **Done** | [PR #36](https://github.com/AmnO-O/TroMateProject/pull/36) |
| [SCRUM-150](https://apcs24-cs300.atlassian.net/browse/SCRUM-150) | SCRUM-142 | Complete UC08 and UC09 debt settlement with dynamic VietQR | Kiệt Trịnh Võ Nam | Highest | 3 | 2026-12-24 | **Done** | [PR #37](https://github.com/AmnO-O/TroMateProject/pull/37) |
| [SCRUM-151](https://apcs24-cs300.atlassian.net/browse/SCRUM-151) | SCRUM-142 | Implement UC10 scheduled debt-reminder job | Hào Nguyễn Gia | High | 2 | 2026-12-23 | **To Do** _(overdue)_ | Backend scheduler core in [PR #37](https://github.com/AmnO-O/TroMateProject/pull/37); Jira update pending |
| [SCRUM-152](https://apcs24-cs300.atlassian.net/browse/SCRUM-152) | SCRUM-142 | Implement UC10 reminder copy and VietQR action button | Nam Phạm Hữu | Medium | 1 | 2026-12-23 | **Done** | [PR #38](https://github.com/AmnO-O/TroMateProject/pull/38) |
| [SCRUM-153](https://apcs24-cs300.atlassian.net/browse/SCRUM-153) | SCRUM-142 | Complete UC11 Mini App room overview and expense-history screens | Nam Phạm Hữu | High | 1 | 2026-12-24 | **Done** | [PR #41](https://github.com/AmnO-O/TroMateProject/pull/41) |
| [SCRUM-154](https://apcs24-cs300.atlassian.net/browse/SCRUM-154) | SCRUM-142 | Update README and verify the PA5 release candidate from a clean clone | Nam Phạm Hữu | High | 1 | 2026-12-26 | **To Do** _(due today)_ | — |
| [SCRUM-155](https://apcs24-cs300.atlassian.net/browse/SCRUM-155) | SCRUM-143 | Build PA5 unit-testing agents for all main components | Hào Nguyễn Gia | Highest | 3 | 2026-12-26 | **To Do** _(due today)_ | — |
| [SCRUM-156](https://apcs24-cs300.atlassian.net/browse/SCRUM-156) | SCRUM-143 | Automate system/UI scenarios for the PA5 implemented use cases | Hưng Cao Quảng | Highest | 4 | 2026-12-26 | **Done** | [PR #42](https://github.com/AmnO-O/TroMateProject/pull/42) |
| [SCRUM-157](https://apcs24-cs300.atlassian.net/browse/SCRUM-157) | SCRUM-143 | Add regression tests for Aiogram webhook update handoff | Kiệt Trịnh Võ Nam | High | 1 | 2026-12-26 | **Done** | [PR #40](https://github.com/AmnO-O/TroMateProject/pull/40) |
| [SCRUM-158](https://apcs24-cs300.atlassian.net/browse/SCRUM-158) | SCRUM-143 | Prepare the PA5 automated testing report and coverage evidence | Hưng Cao Quảng | High | 1 | 2026-12-27 | **To Do** | — |
| [SCRUM-159](https://apcs24-cs300.atlassian.net/browse/SCRUM-159) | SCRUM-144 | Update and execute the PA5 manual test-case workbook | Hưng Cao Quảng | Highest | 2 | 2026-12-26 | **In Progress** _(due today)_ | — |
| [SCRUM-160](https://apcs24-cs300.atlassian.net/browse/SCRUM-160) | SCRUM-144 | Complete the PA5 test summary and defect workbook | Hưng Cao Quảng | High | 1 | 2026-12-27 | **To Do** | — |
| [SCRUM-161](https://apcs24-cs300.atlassian.net/browse/SCRUM-161) | SCRUM-144 | Reconcile PA4 defects DEF-01 to DEF-04 against Use Case Spec v3.0 | Hưng Cao Quảng | High | 1 | 2026-12-18 | **To Do** _(overdue)_ | — |
| [SCRUM-162](https://apcs24-cs300.atlassian.net/browse/SCRUM-162) | SCRUM-144 | Triage and resolve PA5 release-blocking defects | Hào Nguyễn Gia | High | 1 | 2026-12-27 | **To Do** | — |
| [SCRUM-163](https://apcs24-cs300.atlassian.net/browse/SCRUM-163) | SCRUM-145 | Update PA5 project execution and tracking record | Kiệt Trịnh Võ Nam | High | 1 | 2026-12-27 | **To Do** | This document (branch `docs/SCRUM-163/pa5-project-tracking`) |
| [SCRUM-164](https://apcs24-cs300.atlassian.net/browse/SCRUM-164) | SCRUM-145 | Prepare final weekly reports W09–W12 for PA5 | Nam Phạm Hữu | High | 1 | 2026-12-28 | **In Progress** | Branch `docs/SCRUM-164/pa5-weekly-reports` |
| [SCRUM-165](https://apcs24-cs300.atlassian.net/browse/SCRUM-165) | SCRUM-145 | Prepare PA5 presentation deck and speaking allocation | Nam Phạm Hữu | Highest | 1 | 2026-12-24 | **In Progress** _(overdue)_ | — |
| [SCRUM-166](https://apcs24-cs300.atlassian.net/browse/SCRUM-166) | SCRUM-145 | Rehearse PA5 demo, timing, and individual oral answers | Tôn Huỳnh Chí | High | 1 | 2026-12-27 | **To Do** | — |
| [SCRUM-167](https://apcs24-cs300.atlassian.net/browse/SCRUM-167) | SCRUM-145 | Assemble and validate PA5-Group06.zip for Moodle | Kiệt Trịnh Võ Nam | Highest | 1 | 2026-12-28 | **To Do** | Blocked by SCRUM-163 and final deliverables |

---

## 5. Plan vs. Actual Progress (as of 2026-12-26)

| Metric | Planned (Sprint 5 Total) | Actual (2026-12-26) | Completion | Assessment |
| --- | ---: | ---: | ---: | --- |
| Issues Done | 22 | 9 | 40.9% | Feature implementation mostly complete; QA docs & packaging pending |
| Issues In Progress | — | 3 | 13.6% | Manual tests (`SCRUM-159`), weekly reports (`SCRUM-164`), slides (`SCRUM-165`) |
| Issues To Do | — | 10 | 45.5% | Heavy final-stretch concentration on 2026-12-26 → 2026-12-28 |
| Story Points Done | 35 | 18 | 51.4% | Higher-point implementation tasks merged ahead of 1-pt doc tasks |
| **Epic: MVP Completion (SCRUM-142)** | 9 tasks | 7 Done / 2 To Do | 77.8% | On track to close once `SCRUM-151` & `SCRUM-154` finish |
| **Epic: Automated Testing (SCRUM-143)** | 4 tasks | 2 Done / 2 To Do | 50.0% | System/UI tests & webhook regression merged; unit-test agents & report pending |
| **Epic: Manual Testing & Defects (SCRUM-144)** | 4 tasks | 0 Done / 1 In Progress / 3 To Do | 0.0% | **At risk** — `SCRUM-161` overdue; workbook & defect summary must close before 2026-12-28 |
| **Epic: Tracking, Reports & Slides (SCRUM-145)** | 5 tasks | 0 Done / 2 In Progress / 3 To Do | 0.0% | Active; `SCRUM-163` drafted here; `SCRUM-167` gated on final docs |

---

## 6. Collaboration & PR / Review Flow

- **Branching convention:** `<type>/SCRUM-<id>/<short-slug>` targeting `main`, merged via pull request with code review and follow-up fix commits where requested.
- **Communication:** Daily progress updates, review requests, and blocker triage happen in Slack; task ownership and due dates are tracked on the Jira Sprint 5 board.
- **Merged Sprint 5 PRs (8 PRs, 2026-12-18 → 2026-12-25):**

| PR | Author | Branch | Title | Merged (UTC) | Related Jira |
| --- | --- | --- | --- | --- | --- |
| [#35](https://github.com/AmnO-O/TroMateProject/pull/35) | `hikito-otikih` (HCTon) | `docs/SCRUM-146/pa5-scope-matrix` | [SCRUM-146] Define PA5 implementation and test scope | 2026-12-18 | SCRUM-146 |
| [#37](https://github.com/AmnO-O/TroMateProject/pull/37) | `namkiet` (TVNKiet) | `feat/backend-complete` | feat(backend): complete TroMate backend for UC01-UC15 | 2026-12-18 | SCRUM-148, 150, 151 |
| [#36](https://github.com/AmnO-O/TroMateProject/pull/36) | `hikito-otikih` (HCTon) | `feat/SCRUM-149/uc04-invoice-breakdown` | feat(SCRUM-149): Review and split UC04 landlord invoices | 2026-12-22 | SCRUM-149 |
| [#39](https://github.com/AmnO-O/TroMateProject/pull/39) | `hafonium` (NGHao) | `feat/scrum-147/uc03a-photo-ocr` | feat: UC03a receipt and invoice photo OCR with multimodal input | 2026-12-23 | SCRUM-147 |
| [#38](https://github.com/AmnO-O/TroMateProject/pull/38) | `AmnO-O` (PHNam) | `feat/SCRUM-152/uc10-reminder-copy` | feat(SCRUM-152): bilingual UC10 reminder copy and per-transfer VietQR button | 2026-12-23 | SCRUM-152 |
| [#41](https://github.com/AmnO-O/TroMateProject/pull/41) | `AmnO-O` (PHNam) | `feat/SCRUM-153/uc11-miniapp` | Feat/scrum 153/uc11 miniapp | 2026-12-23 | SCRUM-153 |
| [#42](https://github.com/AmnO-O/TroMateProject/pull/42) | `caoquanghung` (CQHung) | `test/SCRUM-156/pa5-system-tests` | pa5-system-test | 2026-12-25 | SCRUM-156 |
| [#40](https://github.com/AmnO-O/TroMateProject/pull/40) | `namkiet` (TVNKiet) | `test/SCRUM-157/aiogram-webhook-handoff` | test(SCRUM-157): add Aiogram webhook update handoff regression tests | 2026-12-25 | SCRUM-157 |

- **Open PRs requiring triage/disposition:**
  - [PR #34](https://github.com/AmnO-O/TroMateProject/pull/34) (`fix-uc-05`, HCTon) — UC05 review-form recovery & role-based action verification; confirm whether changes are superseded by PR #37 or still need merge.
  - [PR #9](https://github.com/AmnO-O/TroMateProject/pull/9) (`UC-spec`, CQHung) — stale open PR from earlier specification review; close or merge before submission freeze.
- **Review rigor examples:** PR #37 resolved findings C1–C11, S1–S5, A1/A3/A4 plus follow-ups (R5 exact debt solver, S12 payer-absent split order, S8 pay deep-link). PR #36 merged `main` and resolved 8 UC04 invoice review findings before merge.

---

## 7. Testing Progress & Defect Status

### Automated & Backend Verification
- **PR #37 Backend QA (`docs/test/backend-qa-report.md`, 2026-12-15):**
  - `ruff check .`: **PASS** (0 errors).
  - Unit & non-DB E2E (`pytest tests --ignore=tests/db`): **304 passed, 2 skipped** (live Gemini flag & max-window boundary).
  - Live Gemini API benchmark + real OCR images: **PASS** (4/4 extraction, 3/3 real image reads).
  - PostgreSQL integration (`pytest tests/db` on Neon): **63 passed**.
  - Alembic migration (`uc05soloshare -> 20261214core`): **PASS**.
  - Live webhook & server check (`/health`, `/miniapp`, Telegram events): **PASS**.
- **System/UI Automation:** [PR #42](https://github.com/AmnO-O/TroMateProject/pull/42) (`SCRUM-156`) merged 2026-12-25.
- **Webhook Regression Tests:** [PR #40](https://github.com/AmnO-O/TroMateProject/pull/40) (`SCRUM-157`) merged 2026-12-25.
- **Still pending for PA5 §c compliance:** Unit-testing agents (`SCRUM-155`), formal automated test report with >=80% statement coverage and >=80% functional coverage exports (`SCRUM-158`).

### Manual Testing & Defects
- **Manual test workbook (`SCRUM-159`):** **In Progress** — extending PA4 cases (`docs/test/TestCases.xlsx`) to reach >=3 executed cases per implemented use case (>=33 total for 11 UCs).
- **Defect reconciliation (`SCRUM-161`):** **To Do (overdue from 2026-12-18)** — PA4 defects `DEF-01` to `DEF-04` must be formally reconciled against Use Case Specification v3.0.
- **Test summary & defect workbook (`SCRUM-160`) / Triage (`SCRUM-162`):** **To Do** — finalize counts of UCs tested, executed/passed/failed cases, and open defects before presentation.

---

## 8. Key Decisions

| ID | Date | Decision | Rationale / Impact | Evidence |
| --- | --- | --- | --- | --- |
| DEC-01 | 2026-12-12 | Freeze PA5 scope at 11 use cases (D1–D6 deferred) | Keeps testing & reporting achievable and aligned with PA5.pdf | [PR #35](https://github.com/AmnO-O/TroMateProject/pull/35) (`pa5-scope-matrix.md`) |
| DEC-02 | 2026-12-18 | Replace greedy debt matching with exact minimum-transfer solver (R5) | Satisfies Vision/MVP optimality (e.g., 3 transfers instead of 4 on the benchmark fixture) | [PR #37](https://github.com/AmnO-O/TroMateProject/pull/37) (`31adb2b`) |
| DEC-03 | 2026-12-18 | Enforce BR05 input-order remainder when payer is absent (S12) | Fixes alphabetical tie discrepancy in tagged expense parser | [PR #37](https://github.com/AmnO-O/TroMateProject/pull/37) (`31adb2b`) |
| DEC-04 | 2026-12-18 | Keep UC06 auto-resolution confirm-only | Matches v3.0 specification and eliminates ambiguous decline branch | [PR #37](https://github.com/AmnO-O/TroMateProject/pull/37) (`967859d`) |

---

## 9. Risks & Mitigations

| ID | Severity | Risk Description | Status | Owner | Mitigation |
| --- | --- | --- | --- | --- | --- |
| RSK-01 | **High** | Automated testing agents (`SCRUM-155`) and >=80% coverage report (`SCRUM-158`) incomplete 3 days before presentation | Open | NGHao / CQHung | Prioritize pytest + `coverage.py` (branch enabled) runs for core modules and document exact commands in README |
| RSK-02 | **High** | Manual test execution (`SCRUM-159`), defect reconciliation (`SCRUM-161`, overdue), and summary workbook (`SCRUM-160`) clustered at sprint end | Open | CQHung | Execute >=3 cases/UC against latest `main`; log open defects accurately (PA5.pdf does not require fixing all defects before presentation) |
| RSK-03 | **Medium** | External integrations untested end-to-end (real Cloudflare R2 keys, real Vietnamese banking app VietQR scan, multi-account live Telegram group flows) | Open | TVNKiet / NGHao | Document local vs. live test status transparently in QA reports; run smoke pass during `SCRUM-154` / `SCRUM-166` |
| RSK-04 | **Medium** | Overdue Jira status drift (`SCRUM-151` code partly in PR #37, `SCRUM-165` overdue, open legacy PRs #9 & #34) | Open | TVNKiet | Sync Jira statuses during daily check-in; verify & close/merge PR #34 and PR #9 |
| RSK-05 | **Low** | Clean-clone README reproducibility & PA5 zip size limit (10 MB Moodle cap) | Open | PHNam / TVNKiet | Verify from fresh clone in `SCRUM-154`; if `PA5-Group06.zip` > 10 MB, provide shared Google Drive link document |

---

## 10. Remaining Work Before Presentation (2026-12-29) & Submission (2026-12-31)

1. **Close MVP & release readiness:** Verify/close `SCRUM-151` (debt-reminder job), update `README.md` and perform clean-clone check + tag PA5 release (`SCRUM-154`).
2. **Complete automated & manual QA evidence:** Deliver unit-testing agents (`SCRUM-155`), automated testing & coverage report (`SCRUM-158`), manual workbook execution (`SCRUM-159`), PA4 defect reconciliation (`SCRUM-161`), defect summary workbook (`SCRUM-160`), and release-blocker triage (`SCRUM-162`).
3. **Finalize tracking, reports & presentation:** Merge this record (`SCRUM-163`), finalize W09–W12 weekly reports (`SCRUM-164`), finish slides & speaking allocation (`SCRUM-165`), rehearse demo & individual oral exam Q&A (`SCRUM-166`).
4. **Package Moodle submission:** Assemble and validate `PA5-Group06.zip` (`SCRUM-167`), confirming only latest deliverable versions are included.

---

_Snapshot source: Jira Sprint 5 (`sprint = 41`) and GitHub PR history on 2026-12-26. Note: This branch was cut from local `origin/main` (`cf52aa4`); PRs #38–#42 were already merged on GitHub and are cited from live GitHub metadata._
