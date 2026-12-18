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
| 1 | Freeze PA5 MVP scope and implementation-to-use-case matrix (SCRUM-146) | 15/12 | HCTon | 100% |
| 2 | Complete Wave 1-3 Backend Implementation & Migration 20261214core (PR #37) | 14/12 | TVNKiet, NGHao, HCTon | 100% |
| 3 | Execute Backend QA Suite (304 Unit + 63 DB Tests) & Publish QA Report | 15/12 | CQHung | 100% |
| 4 | Conduct PR #37 Code, Security & Frontend Integration Reviews | 15/12 | NGHao, PHNam | 100% |
| 5 | Implement UC04 landlord invoice breakdown and review (SCRUM-149, In Review) | 20/12 | HCTon | 90% |
| 6 | Implement UC10 reminder copy and VietQR action button (SCRUM-152, In Progress) | 20/12 | PHNam | 80% |
| 7 | Complete UC11 Mini App room overview and expense-history screens (SCRUM-153, In Progress) | 20/12 | PHNam | 80% |
| 8 | Reconcile PA4 defects DEF-01 to DEF-04 against Use Case Spec v3.0 (SCRUM-161) | 18/12 | CQHung | 70% |
| 9 | Prepare final weekly reports W09-W12 for PA5 (SCRUM-164, In Progress) | 20/12 | PHNam | 85% |

## Issues and impacts

- **Integration & Wiring Bugs Found in PR #37 Review:** Although 304 unit tests and 63 DB tests passed, thorough code review uncovered 4 wiring/attribute mismatches (scheduler vote-closer signature, expense.total_amount field name, /window counter attributes, and usage logging) plus 2 security hardening items. Impact: Fixes were queued before merging PR #37 and finishing SCRUM-147, SCRUM-148, SCRUM-150, and SCRUM-151.
- **Frontend & Defect Reconciliation Remaining for Week 12:** UC04 breakdown (SCRUM-149) is in review while UC10 (SCRUM-152), UC11 (SCRUM-153), and DEF-01..DEF-04 reconciliation (SCRUM-161) are still in progress before full automated testing. Impact: All feature merges are scheduled by 24/12 so automated unit/system testing (SCRUM-155..160) can run cleanly from 25/12 to 27/12.

## Next week's goals

| STT | Description | Due Date | Responsibility |
|---|---|---|---|
| 1 | Implement UC03a receipt/invoice OCR (SCRUM-147) & UC04 meter OCR (SCRUM-148) | 22/12 | NGHao, TVNKiet |
| 2 | Merge UC04 landlord invoice breakdown and review (SCRUM-149) | 22/12 | HCTon |
| 3 | Implement UC10 scheduled reminder job (SCRUM-151) & reminder copy/VietQR button (SCRUM-152) | 23/12 | NGHao, PHNam |
| 4 | Complete UC08/UC09 dynamic VietQR (SCRUM-150) & UC11 Mini App screens (SCRUM-153) | 24/12 | TVNKiet, PHNam |
| 5 | Prepare PA5 presentation deck and speaking allocation (SCRUM-165) | 24/12 | PHNam |
| 6 | Build unit-testing agents (SCRUM-155), webhook regression tests (SCRUM-157) & clean-clone README verification (SCRUM-154) | 26/12 | NGHao, TVNKiet, PHNam |
| 7 | Automate system/UI scenarios (SCRUM-156) & execute manual test-case workbook (SCRUM-159) | 26/12 | CQHung |
| 8 | Prepare automated testing report (SCRUM-158), test summary/defect workbook (SCRUM-160) & resolve release blockers (SCRUM-162) | 27/12 | CQHung, NGHao |
| 9 | Update tracking record (SCRUM-163), rehearse demo/oral answers (SCRUM-166), finalize W12 report (SCRUM-164) & assemble PA5-Group06.zip (SCRUM-167) | 28/12 | TVNKiet, HCTon, PHNam |
