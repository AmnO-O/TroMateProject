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
| 1 | Define PA5 Implementation & Test Scope Matrix (SCRUM-146) | 12/12 | HCTon | 100% |
| 2 | Implement UC04 Landlord Invoice Breakdown & Recover UC05 Forms (SCRUM-149) | 12/12 | HCTon | 100% |
| 3 | Implement UC10 Bilingual Debt Reminder Copy & VietQR Button | 12/12 | PHNam | 100% |
| 4 | Upgrade Mini App UC11 3-Tab Dashboard Aligned with PA4 Figma | 12/12 | PHNam | 100% |
| 5 | Refine Split & Minimum-Transfer Criteria in Scope Matrix (SCRUM-146) | 13/12 | HCTon | 100% |
| 6 | Finalize Wave 1-3 Backend Design & Migration Plan | 13/12 | NGHao, TVNKiet | 100% |
| 7 | Audit Test Cases & Coverage Gaps Against PA5 Requirements | 13/12 | CQHung | 100% |
| 8 | Prepare Weekly Report for Week 10 (SCRUM-164) | 13/12 | PHNam | 100% |

## Issues and impacts

- **Resolving Spec Ambiguities Before Full Backend Implementation:** Cross-checking Vision, Use-Case Spec v3.0, and the ERD surfaced conflicting rules on Room Rep permissions, combined landlord bills, and minimum-transfer tie-breakers. Impact: The team finalized the PA5 Scope Matrix (SCRUM-146), narrowing Room Rep admin scope to settings/categories while opening bill entry to any payer under BR01.
- **Developing Mini App UI Ahead of Backend Endpoints:** UC10 reminder copy and UC11 Mini App dashboard work started before the backend settlement, OCR, and voting routers were merged. Impact: Frontend and bot UI components were built against typed DTO contracts with safe fallback states so they can plug cleanly into Wave 3 backend APIs.

## Next week's goals

| STT | Description | Due Date | Responsibility |
|---|---|---|---|
| 1 | Implement DB Core Schema & Alembic 20261214core Migration (PR #37) | 14/12 | NGHao, PHNam |
| 2 | Implement Image Storage (Local/R2) & Gemini/PaddleOCR Adapters | 14/12 | NGHao |
| 3 | Implement EMVCo VietQR Adapter & UC07-UC09 Settlement Lifecycle | 14/12 | TVNKiet |
| 4 | Implement Room Settings, UC12-UC15 Voting & Operator Console API | 14/12 | HCTon |
| 5 | Implement Durable PostgreSQL Scheduler & Bot Notifier Wiring | 14/12 | TVNKiet, NGHao |
| 6 | Execute Backend QA Suite (Unit, DB, Live Gemini) & Report | 15/12 | CQHung |
| 7 | Review PR #37 & Wire Remaining Mini App / Operator Views | 20/12 | NGHao, PHNam |
| 8 | Prepare Weekly Report for Week 11 (SCRUM-164) | 20/12 | PHNam |
