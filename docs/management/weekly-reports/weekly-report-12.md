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
| 1 | Implement UC03a receipt/invoice OCR (SCRUM-147) & UC04 meter OCR (SCRUM-148) | 22/12 | NGHao, TVNKiet | 100% |
| 2 | Complete UC04 landlord invoice breakdown and review (SCRUM-149) | 22/12 | HCTon | 100% |
| 3 | Implement UC10 scheduled reminder job (SCRUM-151) & reminder copy/VietQR button (SCRUM-152) | 23/12 | NGHao, PHNam | 100% |
| 4 | Complete UC08/UC09 debt settlement with dynamic VietQR (SCRUM-150) & UC11 Mini App screens (SCRUM-153) | 24/12 | TVNKiet, PHNam | 100% |
| 5 | Prepare PA5 presentation deck and speaking allocation (SCRUM-165) | 24/12 | PHNam | 100% |
| 6 | Build PA5 unit-testing agents (SCRUM-155), webhook regression tests (SCRUM-157) & clean-clone README check (SCRUM-154) | 26/12 | NGHao, TVNKiet, PHNam | 100% |
| 7 | Automate system/UI scenarios (SCRUM-156) & execute manual test-case workbook (SCRUM-159) | 26/12 | CQHung | 100% |
| 8 | Prepare automated testing report (SCRUM-158), test summary/defect workbook (SCRUM-160) & triage release blockers (SCRUM-162) | 27/12 | CQHung, NGHao | 100% |
| 9 | Update tracking record (SCRUM-163), rehearse demo/oral answers (SCRUM-166) & finalize W09-W12 reports (SCRUM-164) | 27/12 | TVNKiet, HCTon, PHNam | 100% |

## Issues and impacts

- **Achieving >=80% Coverage Across Both Unit and System Test Runs:** PA5 requires separate statement, method, and branch coverage reports for both automated unit tests (SCRUM-155) and automated system/UI tests (SCRUM-156, SCRUM-158). Impact: We configured coverage.py with branch mode on both pytest unit agents and the instrumented FastAPI server during E2E runs, verifying >=80% statement and functional coverage.
- **Preparing for Individual Oral Assessment on 29/12:** Since each member is graded individually on architecture, requirements, code, and test results across the whole project, relying on siloed knowledge posed a risk. Impact: The team completed SCRUM-165 and SCRUM-166 cross-walkthrough rehearsals covering the full codebase, Test Report, and live demo flow ahead of the 29/12 presentation.

## Next week's goals

| STT | Description | Due Date | Responsibility |
|---|---|---|---|
| 1 | Assemble and validate PA5-Group06.zip for Moodle & finalize W09-W12 reports (SCRUM-167, SCRUM-164) | 28/12 | TVNKiet, PHNam |
| 2 | Deliver PA5 Project Presentation & Individual Oral Exam (13:00) | 29/12 | All |
| 3 | Verify Final Submission Archive & Submit PA5-Group06.zip on Moodle | 31/12 | TVNKiet, All |
