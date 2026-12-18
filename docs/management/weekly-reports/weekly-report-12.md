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
| 1 | Resolve PR #37 Review Blockers & Merge UC10/UC11 into main | 22/12 | TVNKiet, NGHao, PHNam | 100% |
| 2 | Complete Mini App Screens (Settlement, Bills, Voting) & Operator Console UI | 23/12 | PHNam, HCTon | 100% |
| 3 | Verify Live Cloudflare R2 Storage, VietQR Bank Scan & Telegram E2E | 24/12 | NGHao, HCTon | 100% |
| 4 | Run Automated Unit Testing Agents & Measure >=80% Statement/Branch Coverage | 25/12 | NGHao, TVNKiet | 100% |
| 5 | Run Automated System/UI Tests (>=5 Scenarios/UC, >=80% Functional Coverage) | 26/12 | CQHung, PHNam | 100% |
| 6 | Finalize TestCases.xlsx, Defect TestReport.xlsx & Automated Test Report | 26/12 | CQHung | 100% |
| 7 | Prepare 15-20 Slide Presentation Deck & Rehearse Oral Exam Q&A | 27/12 | All | 100% |
| 8 | Finalize Weekly Reports W09-W12 (SCRUM-164) & Freeze PA5-Group06.zip | 27/12 | PHNam | 100% |

## Issues and impacts

- **Achieving >=80% Coverage Across Both Unit and System Test Runs:** PA5 requires separate statement, method, and branch coverage reports for both automated unit tests and live automated system/UI tests. Impact: We configured coverage.py with branch mode on both pytest unit agents and the instrumented FastAPI server during Playwright/E2E runs, verifying >=80% statement coverage and >=80% functional coverage.
- **Preparing for Individual Oral Assessment on 29/12:** Since each member is graded individually on architecture, requirements, code, and test results across the whole project, relying on siloed knowledge posed a risk. Impact: The team held cross-walkthrough sessions covering the full codebase, Test Report, and live demo flow ahead of the 29/12 presentation.

## Next week's goals

| STT | Description | Due Date | Responsibility |
|---|---|---|---|
| 1 | Conduct Final Dress Rehearsal & Verify Live Demo Environment | 28/12 | All |
| 2 | Deliver PA5 Project Presentation & Individual Oral Exam (13:00) | 29/12 | All |
| 3 | Verify Final Submission Archive & Submit PA5-Group06.zip on Moodle | 31/12 | PHNam, All |
