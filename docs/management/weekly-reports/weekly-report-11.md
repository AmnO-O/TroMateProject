# Weekly Report

**14/12/2026 – 20/12/2026**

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
| 1 | Freeze PA5 MVP scope and implementation-to-use-case matrix (SCRUM-146, PR #35) | 15/12 | HCTon | 100% |
| 2 | Complete Wave 1-3 Backend Implementation & Migration 20261214core (PR #37 — UC04 meter OCR, UC08/UC09 VietQR, UC10 scheduler core) | 14/12 | TVNKiet, NGHao, HCTon | 100% |
| 3 | Execute PR #37 Backend QA Suite (304 Unit + 63 Neon DB + Live Gemini) & Publish QA Report | 15/12 | CQHung | 100% |
| 4 | Resolve PR #37 Review Findings (C1–C11, S1–S5, exact R5 debt solver, S12 BR05 order) & Merge PR #37 (SCRUM-148, SCRUM-150) | 18/12 | TVNKiet, NGHao, PHNam | 100% |
| 5 | Reconcile PA4 Defects DEF-01 to DEF-04 Against Use Case Spec v3.0 (SCRUM-161) | 18/12 | CQHung | 100% |
| 6 | Implement UC10 Bilingual Reminder Copy & VietQR Buttons (SCRUM-152, ready for PR) | 19/12 | PHNam | 90% |
| 7 | Complete UC11 Mini App 3-Tab Screens & pay_ Deep-Links (SCRUM-153, ready for PR) | 19/12 | PHNam | 90% |
| 8 | Continue UC04 Landlord Invoice Breakdown (SCRUM-149, In Review) & UC03a Receipt OCR (SCRUM-147) | 20/12 | HCTon, NGHao | 90% |
| 9 | Draft PA5 Weekly Reports W09–W12 on Branch docs/SCRUM-164/pa5-weekly-reports (SCRUM-164) | 20/12 | PHNam | 85% |

## Issues and impacts

- **Integration & Wiring Bugs Found in PR #37 Review:** Although 304 unit tests and 63 Neon DB tests passed on 15/12, thorough code review uncovered critical wiring, security, and algorithm findings (`C1–C11`, `S1–S5`, exact minimum-transfer debt solver for R5, and payer-absent BR05 split ordering for S12). Impact: The team fixed every finding across follow-up review commits and merged both PR #35 (SCRUM-146) and PR #37 cleanly into `main` on 18/12.
- **Compressing Feature PR Merges Before Automated Testing:** UC04 landlord invoice breakdown (SCRUM-149), UC03a photo OCR (SCRUM-147), UC10 reminder copy (SCRUM-152), and UC11 Mini App screens (SCRUM-153) still needed final review and merge onto the new `main` baseline. Impact: All feature PRs were scheduled to land by 22–23/12 so automated system/unit testing and manual execution (SCRUM-155..160) could run cleanly from 24/12 to 27/12.

## Next week's goals

| STT | Description | Due Date | Responsibility |
|---|---|---|---|
| 1 | Merge UC04 landlord invoice breakdown and review (SCRUM-149, PR #36) | 22/12 | HCTon |
| 2 | Merge UC03a multimodal receipt OCR (SCRUM-147, PR #39), UC10 reminder copy (SCRUM-152, PR #38) & UC11 Mini App (SCRUM-153, PR #41) | 23/12 | NGHao, PHNam |
| 3 | Merge UC10 scheduled debt-reminder job (SCRUM-151) & webhook regression tests (SCRUM-157) | 26/12 | NGHao, TVNKiet |
| 4 | Build 13 unit-testing agents (SCRUM-155) & automate 111 system/UI scenarios (SCRUM-156) | 26/12 | NGHao, CQHung |
| 5 | Execute PA5 manual test workbook (SCRUM-159) & publish automated/summary test reports (SCRUM-158, SCRUM-160) | 27/12 | CQHung |
| 6 | Triage and patch PA5 release-blocking defects (SCRUM-162) | 27/12 | NGHao, PHNam, CQHung |
| 7 | Prepare PA5 presentation deck (SCRUM-165), tracking record (SCRUM-163), demo rehearsal (SCRUM-166) & README verification (SCRUM-154) | 27/12 | PHNam, TVNKiet, HCTon |
| 8 | Finalize W09–W12 weekly reports (SCRUM-164) & assemble PA5-Group06.zip (SCRUM-167) | 28/12 | PHNam, TVNKiet |
