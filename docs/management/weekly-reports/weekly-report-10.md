# Weekly Report

**07/12/2026 – 13/12/2026**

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
| 1 | Draft PA5 MVP scope and implementation-to-use-case matrix (SCRUM-146) | 13/12 | HCTon | 90% |
| 2 | Implement UC04 landlord invoice breakdown and review (SCRUM-149) | 13/12 | HCTon | 80% |
| 3 | Implement UC10 reminder copy and VietQR action button (SCRUM-152) | 13/12 | PHNam | 70% |
| 4 | Complete UC11 Mini App room overview and expense-history screens (SCRUM-153) | 13/12 | PHNam | 70% |
| 5 | Finalize Wave 1-3 Backend Design & Migration Plan | 13/12 | NGHao, TVNKiet | 100% |
| 6 | Audit Test Cases & Coverage Gaps Against PA5 Requirements | 13/12 | CQHung | 100% |
| 7 | Prepare Weekly Report for Week 10 (SCRUM-164) | 13/12 | PHNam | 100% |

## Issues and impacts

- **Resolving Spec Ambiguities Before Full Backend Implementation:** Cross-checking Vision, Use-Case Spec v3.0, and the ERD surfaced conflicting rules on Room Rep permissions, combined landlord bills, and minimum-transfer tie-breakers. Impact: The team drafted the PA5 Scope Matrix (SCRUM-146), narrowing Room Rep admin scope to settings/categories while opening bill entry to any payer under BR01.
- **Developing Mini App UI Ahead of Backend Endpoints:** UC10 reminder copy (SCRUM-152) and UC11 Mini App dashboard (SCRUM-153) work started before the backend settlement, OCR, and voting routers were merged. Impact: Frontend and bot UI components were built against typed DTO contracts with safe fallback states so they can plug cleanly into Wave 3 backend APIs.

## Next week's goals

| STT | Description | Due Date | Responsibility |
|---|---|---|---|
| 1 | Freeze PA5 MVP scope and implementation-to-use-case matrix (SCRUM-146) | 15/12 | HCTon |
| 2 | Complete Wave 1-3 Backend Implementation & Migration 20261214core (PR #37) | 15/12 | TVNKiet, NGHao, HCTon |
| 3 | Execute Backend QA Suite (Unit, DB, Live Gemini) & Review PR #37 | 15/12 | CQHung, NGHao, PHNam |
| 4 | Reconcile PA4 defects DEF-01 to DEF-04 against Use Case Spec v3.0 (SCRUM-161) | 18/12 | CQHung |
| 5 | Continue UC04 breakdown (SCRUM-149), UC10 (SCRUM-152) & UC11 (SCRUM-153) | 20/12 | HCTon, PHNam |
| 6 | Prepare Weekly Report for Week 11 (SCRUM-164) | 20/12 | PHNam |
