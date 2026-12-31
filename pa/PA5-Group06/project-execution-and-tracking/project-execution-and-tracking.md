# PA5 — Project Execution and Tracking Record

**Project:** TroMate (CS300 · Group 06)  
**Issue:** [SCRUM-163](https://apcs24-cs300.atlassian.net/browse/SCRUM-163) (Epic: [SCRUM-145](https://apcs24-cs300.atlassian.net/browse/SCRUM-145))  
**Sprint:** Sprint 5 (2026-12-14 → 2026-12-28) — **Completed**  
**Last Updated:** 2026-12-31  
**Presentation:** 13:00, 2026-12-29 · **Moodle Submission Due:** 2026-12-31  
**Accountable Owner:** Kiệt Trịnh Võ Nam (Scrum Master)

---

## 1. Quick Index & Verification Links

Quick index of the repository, releases, collaboration tools, and evidence for TA/lecturer review of PA5 execution and Sprint 5 tracking.

| Item / Tool | Purpose | URL / Location | Access / Verification Note |
| --- | --- | --- | --- |
| GitHub Repository | Source code & documentation (`/src`, `/docs`, `/pa`) | https://github.com/AmnO-O/TroMateProject | **Public** repository (`main` branch) |
| Baseline Release (`v0.2.0`) | PA4 baseline release (UC01 & UC05 working paths) | https://github.com/AmnO-O/TroMateProject/releases/tag/v0.2.0 | **Public** release tag (`54ef0d5`) |
| Final Release (`v1.0.0`) | PA5 final release (11 in-scope UCs + tests & reports) | https://github.com/AmnO-O/TroMateProject/releases/tag/v1.0.0 | **Public** release tag (`b9d1ee0`); README verified via [PR #62](https://github.com/AmnO-O/TroMateProject/pull/62) |
| PA5 Demo Video (Google Drive) | PA5 working software demo recording | https://drive.google.com/file/d/177tzqX4J1cU7gXayN2yQju_0Jrti6jAP/view ([SCRUM-166](https://apcs24-cs300.atlassian.net/browse/SCRUM-166)) | Shared Google Drive link (anyone with link) |
| Jira (Sprint 5 Board) | Sprint 5 backlog, tasks, status, and defect tracking | https://apcs24-cs300.atlassian.net/jira | TA/lecturer sends a **join request** via group link |
| Slack | Team notifications, PR review pings & daily coordination | https://join.slack.com/t/cs300-se-tromate/shared_invite/zt-4dh1m05o5-LKBekZ~MCLww6Gh~3hNc4A | TA/lecturer joins via **shared invite link** |
| PA5 Scope Matrix | Traceability of 11 in-scope use cases & exclusions | `pa/PA5-Group06/requirements/pa5-scope-matrix.md` | Merged via [PR #35](https://github.com/AmnO-O/TroMateProject/pull/35) ([SCRUM-146](https://apcs24-cs300.atlassian.net/browse/SCRUM-146)) |
| Automated Test & Coverage Report | Unit-testing agents, system/UI scenarios & coverage exports | `pa/PA5-Group06/test/AutomatedTestReport.docx` | Merged via [PR #50](https://github.com/AmnO-O/TroMateProject/pull/50) ([SCRUM-158](https://apcs24-cs300.atlassian.net/browse/SCRUM-158)) |
| Manual Test Cases & Report | 114 executed cases, summary metrics, 35 defects & screenshots | `pa/PA5-Group06/test/TestCases.xlsx`, `TestReport.xlsx` | Merged via [PR #44](https://github.com/AmnO-O/TroMateProject/pull/44) & [PR #45](https://github.com/AmnO-O/TroMateProject/pull/45) |
| Backend QA Report | Automated unit/DB/live verification for PR #37 | `docs/test/backend-qa-report.md` | Merged via [PR #37](https://github.com/AmnO-O/TroMateProject/pull/37) |
| Presentation & Oral Guides | 18-slide deck, demo script, overview & oral exam guide | `pa/PA5-Group06/presentation/` | Merged via [PR #54](https://github.com/AmnO-O/TroMateProject/pull/54), [#55](https://github.com/AmnO-O/TroMateProject/pull/55) & [#61](https://github.com/AmnO-O/TroMateProject/pull/61) |
| Weekly Reports (W09–W12) | Fine-grained weekly progress & task breakdown | `docs/management/weekly-reports/` ([SCRUM-164](https://apcs24-cs300.atlassian.net/browse/SCRUM-164)) | Completed |

---

## 2. Sprint 5 Scope & Goals

**Sprint 5 Goal (Jira):** Complete the approved PA5 MVP scope, validate implemented use cases, finish QA evidence, and prepare the presentation and submission package.

Per [SCRUM-146](https://apcs24-cs300.atlassian.net/browse/SCRUM-146) (`pa/PA5-Group06/requirements/pa5-scope-matrix.md`), the PA5 baseline covers **11 use cases** across four Jira epics:

- **In-scope (11 UCs):** UC01 (text expense), UC03a (photo OCR), UC03b (split rules, BR05–06), UC04 (meter & landlord invoice), UC05 (confirm/dispute), UC06 (interaction-triggered auto-confirm), UC07 (minimum-transfer settlement), UC08 (payment lifecycle), UC09 (dynamic VietQR), UC10 (debt reminders), UC11 (Mini App room overview & history).
- **Deferred (outside PA5):** UC12 (custom categories), UC13 (room voting), UC14 (operator usage stats), UC15 (window change requests), plus Vision D5–D6 exclusions (anomaly detection, monthly analytics, chores, shared fund, multi-currency).
- **Sprint 5 Epics:**
  - [SCRUM-142](https://apcs24-cs300.atlassian.net/browse/SCRUM-142) — PA5 — MVP Feature Completion & Release (**Completed**)
  - [SCRUM-143](https://apcs24-cs300.atlassian.net/browse/SCRUM-143) — PA5 — Automated Testing & Coverage (**Completed**)
  - [SCRUM-144](https://apcs24-cs300.atlassian.net/browse/SCRUM-144) — PA5 — Manual Testing & Defect Reporting (**Completed**)
  - [SCRUM-145](https://apcs24-cs300.atlassian.net/browse/SCRUM-145) — PA5 — Project Tracking, Weekly Reports & Presentation (**Completed**)

> **Note:** Although PR #37 delivered backend modules for UC01–UC15, formal PA5 testing and reporting remain bounded to the **11 approved use cases** defined in `pa5-scope-matrix.md`.

---

## 3. Team Roles & Ownership Summary

Every Sprint 5 work item is assigned to **one single accountable owner** in Jira.

| Member | Code | Primary Role | Assigned Issues | Done | In Progress | To Do | Story Points (Done / Total) |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| Kiệt Trịnh Võ Nam | TVNKiet | Scrum Master · Backend, Settlement & DevOps | 5 | 5 | 0 | 0 | 8 / 8 |
| Hào Nguyễn Gia | NGHao | Backend · OCR, Database & Scheduler | 4 | 4 | 0 | 0 | 9 / 9 |
| Nam Phạm Hữu | PHNam | Frontend · Mini App, Copy & Docs | 5 | 5 | 0 | 0 | 5 / 5 |
| Tôn Huỳnh Chí | HCTon | Product Owner · Scope, Invoice & Demo | 3 | 3 | 0 | 0 | 4 / 4 |
| Hưng Cao Quảng | CQHung | QA / Tester · Automated & Manual Testing | 5 | 5 | 0 | 0 | 9 / 9 |
| **Total** | | | **22** | **22** | **0** | **0** | **35 / 35** |

---

## 4. Fine-Grained Sprint 5 Task Breakdown

Sprint 5 baseline task breakdown (`project = SCRUM AND sprint = 41`).

| Key | Epic | Summary | Owner | Priority | Pts | Due Date | Status | Evidence / PR |
| --- | --- | --- | --- | --- | ---: | --- | --- | --- |
| [SCRUM-146](https://apcs24-cs300.atlassian.net/browse/SCRUM-146) | SCRUM-142 | Freeze PA5 MVP scope and implementation-to-use-case matrix | Tôn Huỳnh Chí | Highest | 1 | 2026-12-15 | **Done** | [PR #35](https://github.com/AmnO-O/TroMateProject/pull/35) |
| [SCRUM-147](https://apcs24-cs300.atlassian.net/browse/SCRUM-147) | SCRUM-142 | Implement UC03a receipt and invoice photo OCR with multimodal input | Hào Nguyễn Gia | Highest | 3 | 2026-12-22 | **Done** | [PR #39](https://github.com/AmnO-O/TroMateProject/pull/39) |
| [SCRUM-148](https://apcs24-cs300.atlassian.net/browse/SCRUM-148) | SCRUM-142 | Implement UC04 electricity and water meter photo OCR | Kiệt Trịnh Võ Nam | High | 2 | 2026-12-22 | **Done** | [PR #37](https://github.com/AmnO-O/TroMateProject/pull/37) |
| [SCRUM-149](https://apcs24-cs300.atlassian.net/browse/SCRUM-149) | SCRUM-142 | Implement UC04 landlord invoice breakdown and review | Tôn Huỳnh Chí | High | 2 | 2026-12-22 | **Done** | [PR #36](https://github.com/AmnO-O/TroMateProject/pull/36) |
| [SCRUM-150](https://apcs24-cs300.atlassian.net/browse/SCRUM-150) | SCRUM-142 | Complete UC08 and UC09 debt settlement with dynamic VietQR | Kiệt Trịnh Võ Nam | Highest | 3 | 2026-12-24 | **Done** | [PR #37](https://github.com/AmnO-O/TroMateProject/pull/37) |
| [SCRUM-151](https://apcs24-cs300.atlassian.net/browse/SCRUM-151) | SCRUM-142 | Implement UC10 scheduled debt-reminder job | Hào Nguyễn Gia | High | 2 | 2026-12-23 | **Done** | [PR #37](https://github.com/AmnO-O/TroMateProject/pull/37), [PR #49](https://github.com/AmnO-O/TroMateProject/pull/49) |
| [SCRUM-152](https://apcs24-cs300.atlassian.net/browse/SCRUM-152) | SCRUM-142 | Implement UC10 reminder copy and VietQR action button | Nam Phạm Hữu | Medium | 1 | 2026-12-23 | **Done** | [PR #38](https://github.com/AmnO-O/TroMateProject/pull/38) |
| [SCRUM-153](https://apcs24-cs300.atlassian.net/browse/SCRUM-153) | SCRUM-142 | Complete UC11 Mini App room overview and expense-history screens | Nam Phạm Hữu | High | 1 | 2026-12-24 | **Done** | [PR #41](https://github.com/AmnO-O/TroMateProject/pull/41) |
| [SCRUM-154](https://apcs24-cs300.atlassian.net/browse/SCRUM-154) | SCRUM-142 | Update README and verify the PA5 release candidate from a clean clone | Nam Phạm Hữu | High | 1 | 2026-12-26 | **Done** | [PR #62](https://github.com/AmnO-O/TroMateProject/pull/62), tag [`v1.0.0`](https://github.com/AmnO-O/TroMateProject/releases/tag/v1.0.0) |
| [SCRUM-155](https://apcs24-cs300.atlassian.net/browse/SCRUM-155) | SCRUM-143 | Build PA5 unit-testing agents for all main components | Hào Nguyễn Gia | Highest | 3 | 2026-12-26 | **Done** | [PR #48](https://github.com/AmnO-O/TroMateProject/pull/48) |
| [SCRUM-156](https://apcs24-cs300.atlassian.net/browse/SCRUM-156) | SCRUM-143 | Automate system/UI scenarios for the PA5 implemented use cases | Hưng Cao Quảng | Highest | 4 | 2026-12-26 | **Done** | [PR #42](https://github.com/AmnO-O/TroMateProject/pull/42) |
| [SCRUM-157](https://apcs24-cs300.atlassian.net/browse/SCRUM-157) | SCRUM-143 | Add regression tests for Aiogram webhook update handoff | Kiệt Trịnh Võ Nam | High | 1 | 2026-12-26 | **Done** | [PR #40](https://github.com/AmnO-O/TroMateProject/pull/40) |
| [SCRUM-158](https://apcs24-cs300.atlassian.net/browse/SCRUM-158) | SCRUM-143 | Prepare the PA5 automated testing report and coverage evidence | Hưng Cao Quảng | High | 1 | 2026-12-27 | **Done** | [PR #50](https://github.com/AmnO-O/TroMateProject/pull/50) |
| [SCRUM-159](https://apcs24-cs300.atlassian.net/browse/SCRUM-159) | SCRUM-144 | Update and execute the PA5 manual test-case workbook | Hưng Cao Quảng | Highest | 2 | 2026-12-26 | **Done** | [PR #44](https://github.com/AmnO-O/TroMateProject/pull/44) |
| [SCRUM-160](https://apcs24-cs300.atlassian.net/browse/SCRUM-160) | SCRUM-144 | Complete the PA5 test summary and defect workbook | Hưng Cao Quảng | High | 1 | 2026-12-27 | **Done** | [PR #45](https://github.com/AmnO-O/TroMateProject/pull/45) |
| [SCRUM-161](https://apcs24-cs300.atlassian.net/browse/SCRUM-161) | SCRUM-144 | Reconcile PA4 defects DEF-01 to DEF-04 against Use Case Spec v3.0 | Hưng Cao Quảng | High | 1 | 2026-12-18 | **Done** | Reconciled in `TestReport.xlsx` |
| [SCRUM-162](https://apcs24-cs300.atlassian.net/browse/SCRUM-162) | SCRUM-144 | Triage and resolve PA5 release-blocking defects | Hào Nguyễn Gia | High | 1 | 2026-12-27 | **Done** | [PR #51](https://github.com/AmnO-O/TroMateProject/pull/51), [PR #53](https://github.com/AmnO-O/TroMateProject/pull/53) |
| [SCRUM-163](https://apcs24-cs300.atlassian.net/browse/SCRUM-163) | SCRUM-145 | Update PA5 project execution and tracking record | Kiệt Trịnh Võ Nam | High | 1 | 2026-12-27 | **Done** | This document ([PR #43](https://github.com/AmnO-O/TroMateProject/pull/43)) |
| [SCRUM-164](https://apcs24-cs300.atlassian.net/browse/SCRUM-164) | SCRUM-145 | Prepare final weekly reports W09–W12 for PA5 | Nam Phạm Hữu | High | 1 | 2026-12-28 | **Done** | Weekly reports W09–W12 |
| [SCRUM-165](https://apcs24-cs300.atlassian.net/browse/SCRUM-165) | SCRUM-145 | Prepare PA5 presentation deck and speaking allocation | Nam Phạm Hữu | Highest | 1 | 2026-12-24 | **Done** | [PR #54](https://github.com/AmnO-O/TroMateProject/pull/54), [PR #55](https://github.com/AmnO-O/TroMateProject/pull/55) |
| [SCRUM-166](https://apcs24-cs300.atlassian.net/browse/SCRUM-166) | SCRUM-145 | Rehearse PA5 demo, timing, and individual oral answers | Tôn Huỳnh Chí | High | 1 | 2026-12-27 | **Done** | [PR #61](https://github.com/AmnO-O/TroMateProject/pull/61) |
| [SCRUM-167](https://apcs24-cs300.atlassian.net/browse/SCRUM-167) | SCRUM-145 | Assemble and validate PA5-Group06.zip for Moodle | Kiệt Trịnh Võ Nam | Highest | 1 | 2026-12-28 | **Done** | Submission package (Drive link attached on Moodle) |

> **Post-test fix follow-ups:** Additional defect fixes and UI polish after initial QA execution were delivered in PRs [#46](https://github.com/AmnO-O/TroMateProject/pull/46) (`SCRUM-168`), [#47](https://github.com/AmnO-O/TroMateProject/pull/47) (reverted by [#56](https://github.com/AmnO-O/TroMateProject/pull/56)), [#57](https://github.com/AmnO-O/TroMateProject/pull/57) (`SCRUM-174`), [#58](https://github.com/AmnO-O/TroMateProject/pull/58), and [#60](https://github.com/AmnO-O/TroMateProject/pull/60).

---

## 5. Plan vs. Actual Progress

| Metric | Planned (Sprint 5 Total) | Actual (Completed) | Completion | Assessment |
| --- | ---: | ---: | ---: | --- |
| Issues Done | 22 | 22 | 100.0% | All Sprint 5 deliverables completed |
| Issues In Progress | — | 0 | 0.0% | No work remaining in progress |
| Issues To Do | — | 0 | 0.0% | Backlog cleared for Sprint 5 |
| Story Points Done | 35 | 35 | 100.0% | Full committed velocity delivered |
| **Epic: MVP Completion (SCRUM-142)** | 9 tasks | 9 Done | 100.0% | All 11 in-scope UCs delivered and verified |
| **Epic: Automated Testing (SCRUM-143)** | 4 tasks | 4 Done | 100.0% | Unit-testing agents, system/UI tests, regression tests & coverage report completed |
| **Epic: Manual Testing & Defects (SCRUM-144)** | 4 tasks | 4 Done | 100.0% | Manual test execution, DEF-01–04 reconciliation, triage & summary workbook completed |
| **Epic: Tracking, Reports & Slides (SCRUM-145)** | 5 tasks | 5 Done | 100.0% | Tracking doc, W09–W12 reports, slides, rehearsal & submission package completed |

---

## 6. Collaboration & PR / Review Flow

- **Branching convention:** `<type>/SCRUM-<id>/<short-slug>` targeting `main`, merged via pull request with code review and follow-up fix commits where requested.
- **Communication:** Daily progress updates, review requests, and blocker triage happen in Slack; task ownership and due dates are tracked on the Jira Sprint 5 board.
- **Merged Sprint 5 PRs (2026-12-12 → 2026-12-31):**

| PR | Author | Branch | Title | Merged (UTC) | Related Jira |
| --- | --- | --- | --- | --- | --- |
| [#34](https://github.com/AmnO-O/TroMateProject/pull/34) | `hikito-otikih` (HCTon) | `fix-uc-05` | fix(uc05): recover review forms and verify role-based actions | 2026-12-12 | UC05 |
| [#35](https://github.com/AmnO-O/TroMateProject/pull/35) | `hikito-otikih` (HCTon) | `docs/SCRUM-146/pa5-scope-matrix` | [SCRUM-146] Define PA5 implementation and test scope | 2026-12-18 | SCRUM-146 |
| [#37](https://github.com/AmnO-O/TroMateProject/pull/37) | `namkiet` (TVNKiet) | `feat/backend-complete` | feat(backend): complete TroMate backend for UC01-UC15 | 2026-12-18 | SCRUM-148, 150, 151 |
| [#36](https://github.com/AmnO-O/TroMateProject/pull/36) | `hikito-otikih` (HCTon) | `feat/SCRUM-149/uc04-invoice-breakdown` | feat(SCRUM-149): Review and split UC04 landlord invoices | 2026-12-22 | SCRUM-149 |
| [#39](https://github.com/AmnO-O/TroMateProject/pull/39) | `hafonium` (NGHao) | `feat/scrum-147/uc03a-photo-ocr` | feat: UC03a receipt and invoice photo OCR with multimodal input | 2026-12-23 | SCRUM-147 |
| [#38](https://github.com/AmnO-O/TroMateProject/pull/38) | `AmnO-O` (PHNam) | `feat/SCRUM-152/uc10-reminder-copy` | feat(SCRUM-152): bilingual UC10 reminder copy and per-transfer VietQR button | 2026-12-23 | SCRUM-152 |
| [#41](https://github.com/AmnO-O/TroMateProject/pull/41) | `AmnO-O` (PHNam) | `feat/SCRUM-153/uc11-miniapp` | Feat/scrum 153/uc11 miniapp | 2026-12-23 | SCRUM-153 |
| [#40](https://github.com/AmnO-O/TroMateProject/pull/40) | `namkiet` (TVNKiet) | `test/SCRUM-157/aiogram-webhook-handoff` | test(SCRUM-157): add Aiogram webhook update handoff regression tests | 2026-12-25 | SCRUM-157 |
| [#42](https://github.com/AmnO-O/TroMateProject/pull/42) | `caoquanghung` (CQHung) | `test/SCRUM-156/pa5-system-tests` | pa5-system-test | 2026-12-25 | SCRUM-156 |
| [#44](https://github.com/AmnO-O/TroMateProject/pull/44) | `caoquanghung` (CQHung) | `test/SCRUM-159/pa5-manual-test-cases` | test(SCRUM-159): update and execute PA5 manual test-case workbook | 2026-12-26 | SCRUM-159 |
| [#45](https://github.com/AmnO-O/TroMateProject/pull/45) | `caoquanghung` (CQHung) | `docs/SCRUM-160/pa5-test-report` | docs(SCRUM-160): complete PA5 system test summary and defect report | 2026-12-26 | SCRUM-160 |
| [#46](https://github.com/AmnO-O/TroMateProject/pull/46) | `namkiet` (TVNKiet) | `fix/SCRUM-168/def-01-tag-participants` | fix(SCRUM-168): tag participants on pending and disputed expense cards | 2026-12-26 | SCRUM-168 |
| [#48](https://github.com/AmnO-O/TroMateProject/pull/48) | `hafonium` (NGHao) | `test/SCRUM-155/pa5-unit-agents` | test(SCRUM-155): add PA5 unit-testing agents with coverage | 2026-12-26 | SCRUM-155 |
| [#49](https://github.com/AmnO-O/TroMateProject/pull/49) | `hafonium` (NGHao) | `feat/SCRUM-151/uc10-reminder-scheduler` | fix(SCRUM-151): send each UC10 debt reminder at most once | 2026-12-26 | SCRUM-151 |
| [#50](https://github.com/AmnO-O/TroMateProject/pull/50) | `caoquanghung` (CQHung) | `docs/SCRUM-158/automated-test-report` | docs(SCRUM-158): add PA5 automated testing and coverage report | 2026-12-27 | SCRUM-158 |
| [#53](https://github.com/AmnO-O/TroMateProject/pull/53) | `hafonium` (NGHao) | `docs/SCRUM-162/slide-defect-status` | docs(SCRUM-162): update known defects on slide 14 | 2026-12-27 | SCRUM-162 |
| [#54](https://github.com/AmnO-O/TroMateProject/pull/54) | `AmnO-O` (PHNam) | `docs/SCRUM-165/pa5-presentation` | Docs/scrum 165/pa5 presentation | 2026-12-27 | SCRUM-165 |
| [#51](https://github.com/AmnO-O/TroMateProject/pull/51) | `hafonium` (NGHao) | `fix/SCRUM-162/release-blocking-defects` | fix(SCRUM-162): resolve PA5 release-blocking defects | 2026-12-27 | SCRUM-162 |
| [#55](https://github.com/AmnO-O/TroMateProject/pull/55) | `AmnO-O` (PHNam) | `docs/SCRUM-165/pa5-presentation` | Docs/scrum 165/pa5 presentation | 2026-12-27 | SCRUM-165 |
| [#47](https://github.com/AmnO-O/TroMateProject/pull/47) | `namkiet` (TVNKiet) | `fix/SCRUM-169/def-04-draft-edit-menu` | fix(SCRUM-169): add inline edit menu for text expense drafts | 2026-12-27 | SCRUM-169 |
| [#56](https://github.com/AmnO-O/TroMateProject/pull/56) | `caoquanghung` (CQHung) | `revert/pr-47-draft-edit-menu` | Revert "fix(SCRUM-169): add inline edit menu for text expense drafts" (#47) | 2026-12-27 | SCRUM-169 |
| [#57](https://github.com/AmnO-O/TroMateProject/pull/57) | `hafonium` (NGHao) | `fix/SCRUM-174/review-screen-and-notifications` | fix(SCRUM-174): review screen layout and missing UC06/UC08 notifications | 2026-12-27 | SCRUM-174 |
| [#58](https://github.com/AmnO-O/TroMateProject/pull/58) | `AmnO-O` (PHNam) | `fix/miniapp-form-buttons` | style(miniapp): style invoice, draft, and file-picker buttons | 2026-12-27 | UI polish |
| [#60](https://github.com/AmnO-O/TroMateProject/pull/60) | `AmnO-O` (PHNam) | `feat/uc14-operator-console-room-settings` | Feat/Fix and add missing UI component | 2026-12-28 | UI fixes |
| [#62](https://github.com/AmnO-O/TroMateProject/pull/62) | `hafonium` (NGHao) | `docs/SCRUM-154/pa5-readme` | docs(SCRUM-154): update README and verify the PA5 release candidate | 2026-12-29 | SCRUM-154 |
| [#61](https://github.com/AmnO-O/TroMateProject/pull/61) | `hikito-otikih` (HCTon) | `docs/SCRUM-166/pa5-demo-rehearsal` | docs(SCRUM-166): Add PA5 demo rehearsal and individual oral exam guides | 2026-12-31 | SCRUM-166 |
| [#43](https://github.com/AmnO-O/TroMateProject/pull/43) | `namkiet` (TVNKiet) | `docs/SCRUM-163/pa5-project-tracking` | docs(SCRUM-163): add PA5 project execution and tracking record | 2026-12-31 | SCRUM-163 |

- **Review rigor examples:** PR #37 resolved findings C1–C11, S1–S5, A1/A3/A4 plus follow-ups (R5 exact debt solver, S12 payer-absent split order, S8 pay deep-link). PR #36 merged `main` and resolved 8 UC04 invoice review findings before merge. PR #51 and PR #57 resolved release-blocking defects after manual and automated testing.

---

## 7. Testing Progress & Defect Status

### Automated Testing & Coverage (`pa/PA5-Group06/test/AutomatedTestReport.docx`)
- **Unit testing (`SCRUM-155`, [PR #48](https://github.com/AmnO-O/TroMateProject/pull/48)):** **13 testing agents** ran **686 tests** (**684 passed, 0 failed, 2 skipped**) with mocked external dependencies.
  - Coverage over `app/`: **91.6% statements** (8,056 / 8,793) · **96.0% methods** (691 / 720) · **75.9% branches** (1,704 / 2,246).
- **System/UI testing (`SCRUM-156`, [PR #42](https://github.com/AmnO-O/TroMateProject/pull/42)):** **111 scenarios** (**105 passed, 6 failed on known defects, 0 unexpected failures**), at least 6 scenarios per implemented use case.
  - Functional coverage: **87.6%** (85 / 97 release features).
  - Code coverage over `app/` (all scenarios): **81.5% statements** (7,161 / 8,788; release scenarios only: 70.0%) · **83.9% methods** (604 / 720) · **57.6% branches** (1,294 / 2,246). Mini App JS functions called: **85.0%** (125 / 147).
- **Webhook regression tests (`SCRUM-157`, [PR #40](https://github.com/AmnO-O/TroMateProject/pull/40)):** Merged 2026-12-25.
- **Earlier PR #37 backend QA (`docs/test/backend-qa-report.md`, 2026-12-15):** `ruff check .` passed, 304 unit/E2E passed, 63 DB integration passed on Neon, Alembic migration and live webhook checks passed.

### Manual Testing & Defects (`pa/PA5-Group06/test/TestCases.xlsx`, `TestReport.xlsx`)
- **Manual test workbook (`SCRUM-159`, [PR #44](https://github.com/AmnO-O/TroMateProject/pull/44)):** **114 executed test cases** across all 11 in-scope use cases (minimum **6 cases/UC**): **74 Passed, 40 Failed**, 0 blank Actual Result/Status/Tester/Date fields.
- **Test summary & defect workbook (`SCRUM-160`, [PR #45](https://github.com/AmnO-O/TroMateProject/pull/45)) & reconciliation (`SCRUM-161`):** **35 defects** recorded (**33 Open, 2 Closed**), with PA4 defects `DEF-01` to `DEF-04` reconciled against Use Case Specification v3.0.
- **Release-blocking defect triage (`SCRUM-162`, [PR #51](https://github.com/AmnO-O/TroMateProject/pull/51), [PR #53](https://github.com/AmnO-O/TroMateProject/pull/53)):** Completed; remaining open defects documented transparently in `TestReport.xlsx`.

---

## 8. Key Decisions

| ID | Date | Decision | Rationale / Impact | Evidence |
| --- | --- | --- | --- | --- |
| DEC-01 | 2026-12-12 | Freeze PA5 scope at 11 use cases (D1–D6 deferred) | Keeps testing & reporting achievable and aligned with PA5.pdf | [PR #35](https://github.com/AmnO-O/TroMateProject/pull/35) (`pa5-scope-matrix.md`) |
| DEC-02 | 2026-12-18 | Replace greedy debt matching with exact minimum-transfer solver (R5) | Satisfies Vision/MVP optimality (e.g., 3 transfers instead of 4 on the benchmark fixture) | [PR #37](https://github.com/AmnO-O/TroMateProject/pull/37) (`31adb2b`) |
| DEC-03 | 2026-12-18 | Enforce BR05 input-order remainder when payer is absent (S12) | Fixes alphabetical tie discrepancy in tagged expense parser | [PR #37](https://github.com/AmnO-O/TroMateProject/pull/37) (`31adb2b`) |
| DEC-04 | 2026-12-18 | Keep UC06 auto-resolution confirm-only | Matches v3.0 specification and eliminates ambiguous decline branch | [PR #37](https://github.com/AmnO-O/TroMateProject/pull/37) (`967859d`) |

---

## 9. Risks & Mitigations (Final Status)

| ID | Severity | Risk Description | Status | Owner | Resolution / Mitigation |
| --- | --- | --- | --- | --- | --- |
| RSK-01 | **High** | Automated testing agents (`SCRUM-155`) and ≥80% coverage report (`SCRUM-158`) compressed at sprint end | **Closed** | NGHao / CQHung | 13 unit agents (91.6% stmt) and 111 system scenarios (81.5% stmt, 87.6% functional) completed; commands documented in README |
| RSK-02 | **High** | Manual test execution (`SCRUM-159`), defect reconciliation (`SCRUM-161`), and summary workbook (`SCRUM-160`) clustered at sprint end | **Closed** | CQHung | All 114 cases across 11 in-scope UCs executed and summarized; 35 defects documented transparently |
| RSK-03 | **Medium** | External integrations (real Cloudflare R2 keys, live banking app VietQR scan, multi-account Telegram group flows) | **Mitigated** | TVNKiet / NGHao | Local vs. live verification documented clearly in QA reports and exercised in demo video |
| RSK-04 | **Medium** | Jira status sync drift across Sprint 5 follow-up fixes | **Closed** | TVNKiet | All 22 baseline Sprint 5 items reconciled to Done; post-test fix PRs linked in Section 6 |
| RSK-05 | **Low** | Clean-clone README reproducibility & PA5 submission size (>10 MB Moodle cap) | **Closed** | PHNam / TVNKiet | Clean-clone check passed in `SCRUM-154` ([PR #62](https://github.com/AmnO-O/TroMateProject/pull/62)); `pa/PA5-Group06/` (~23.38 MB) handed off via Google Drive link on Moodle |

---

## 10. Submission Hand-Off Summary

All 22 Sprint 5 tasks are **Done** and the final release [`v1.0.0`](https://github.com/AmnO-O/TroMateProject/releases/tag/v1.0.0) is published:

1. **Presentation & oral exam (2026-12-29, 13:00):** 18-slide deck (`PA5-Group06.pptx`), demo video (`SCRUM-166`), and rehearsal guides ([PR #61](https://github.com/AmnO-O/TroMateProject/pull/61)) completed.
2. **Tracking record (`SCRUM-163`):** Merged into `main` via [PR #43](https://github.com/AmnO-O/TroMateProject/pull/43) and included in `PA5-Group06`.
3. **Moodle submission (due 2026-12-31):** Because `pa/PA5-Group06/` exceeds 10 MB, upload the final folder to Google Drive (instructor-accessible) and submit the `.txt` link document.
