# Weekly Report

**21/12/2026 – 27/12/2026**

**Group ID:** 06  
**Project Name:** TroMate — Roommate Expense & Rent Reconciliation Bot  
**Prepared by:** Phạm Hữu Nam (PHNam)

**Team members:**

- 24125008 – Nguyễn Gia Hào (NGHao) — Technical Lead
- 24125010 – Cao Quảng Hưng (CQHung) — QA / Tester
- 24125013 – Trịnh Võ Nam Kiệt (TVNKiet) — Scrum Master / Project Lead
- 24125015 – Phạm Hữu Nam (PHNam) — UI/UX Designer
- 24125020 – Huỳnh Chí Tôn (HCTon) — Product Owner / Business Analyst

---

## Achievements since last week

| STT | Description | Due Date | Responsibility | %Complete |
|---|---|---|---|---|
| 1 | Merge UC04 Landlord Invoice Breakdown & Resolve 8 Review Findings (SCRUM-149, PR #36) | 22/12 | HCTon | 100% |
| 2 | Merge UC03a Multimodal Receipt OCR (SCRUM-147, PR #39), UC10 Bilingual Reminder Copy (SCRUM-152, PR #38) & UC11 Mini App Screens (SCRUM-153, PR #41) | 23/12 | NGHao, PHNam | 100% |
| 3 | Merge Automated System/UI E2E Test Suite — 111 Scenarios, 105 Passed, 6 Known Defects (SCRUM-156, PR #42) | 25/12 | CQHung | 100% |
| 4 | Merge Aiogram Webhook Regression Tests (SCRUM-157, PR #40), UC10 Reminder Scheduler (SCRUM-151, PR #49), DEF-01 Fix (SCRUM-168, PR #46) & 13 Unit-Testing Agents — 686 Tests, 91.6% Stmt Coverage (SCRUM-155, PR #48) | 26/12 | NGHao, TVNKiet | 100% |
| 5 | Merge PA5 Manual Test Workbook — 114 Cases Across 11 UCs (SCRUM-159, PR #44), Test Summary & Defect Workbook (SCRUM-160, PR #45) & Automated Coverage Report — 81.5% System Stmt, 87.6% Functional, 85.0% Mini App JS (SCRUM-158, PR #50) | 27/12 | CQHung | 100% |
| 6 | Triage & Patch Release-Blocking Defects — Mini App Payment Screen & SYS-DEF-01/02/06 (SCRUM-162, PR #51), Review Screen & UC06/UC08 Notifications (SCRUM-174, PR #57), Mini App UI Polish (PR #58), Revert Regressive PR #47 (PR #56) | 27/12 | NGHao, PHNam, CQHung | 100% |
| 7 | Finalize 18-Slide PA5 Presentation Deck & Speaker Scripts (SCRUM-165, PR #54/#55) | 27/12 | PHNam | 100% |
| 8 | Deploy TroMate Production Backend, Mini App & Telegram Webhook on Render (tromateproject.onrender.com + Neon PostgreSQL) | 27/12 | PHNam | 100% |
| 9 | Update PA5 Project Execution & Tracking Record (SCRUM-163) & Prepare Demo Rehearsal / Oral Exam Guides (SCRUM-166) | 27/12 | TVNKiet, HCTon | 100% |
| 10 | Prepare Clean-Clone README Release Verification (SCRUM-154) & Finalize W09–W12 Reports (SCRUM-164) | 27/12 | PHNam | 90% |

## Issues and impacts

- **Release-Blocking Defects & Regression Rollback During End-to-End Verification (SCRUM-162, SCRUM-174, PR #56):** Running 111 automated system scenarios and 114 manual workbook cases surfaced 6 `@known_defect` stops (`SYS-DEF-01..06`) plus a draft-edit menu regression introduced by PR #47. Impact: QA reverted PR #47 cleanly (PR #56), while backend and frontend patched all five in-scope defects (`SYS-DEF-01/02/06` in PR #51; `SYS-DEF-03/04` in PR #57) and polished the Mini App payment and form controls (PR #58), while preserving baseline report metrics transparently.
- **Meeting Separate >=80% Coverage Targets & Preparing for Individual Oral Grading on 29/12:** PA5 required independent statement, method, and branch coverage evidence for both unit and running-server system runs alongside individual oral readiness for all five members. Impact: We achieved 91.6% unit statement coverage (686 tests across 13 agents), 81.5% system statement coverage, 87.6% functional coverage, and 85.0% Mini App JS coverage with zero excluded modules (PR #48, PR #50), leaving final README/release tagging (SCRUM-154) and zip packaging (SCRUM-167) for the 28–31/12 submission window.

## Next week's goals

| STT | Description | Due Date | Responsibility |
|---|---|---|---|
| 1 | Merge Operator/Room Settings UI (PR #60), Demo Rehearsal & Oral Guides (SCRUM-166, PR #61), Clean-Clone README (SCRUM-154, PR #62) & Tag Release v1.0.0 | 28–29/12 | PHNam, HCTon, TVNKiet |
| 2 | Deliver PA5 15-Minute Project Presentation & Individual Oral Exam (13:00) | 29/12 | All |
| 3 | Merge Final W09–W12 Weekly Reports (SCRUM-164) & Tracking Record (SCRUM-163), Assemble & Submit PA5-Group06.zip on Moodle (SCRUM-167) | 31/12 | PHNam, TVNKiet, All |
