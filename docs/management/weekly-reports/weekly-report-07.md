# Weekly Report

**16/11/2026 – 22/11/2026**

**Group ID:** 06  
**Project Name:** TroMate — Roommate Expense & Rent Reconciliation Bot  
**Prepared by:** Phạm Hữu Nam (PHNam)

**Team members:**

- 24125008 – Nguyễn Gia Hảo (NGHao) — Technical Lead
- 24125010 – Cao Quảng Hưng (CQHung) — QA / Tester
- 24125013 – Trịnh Võ Nam Kiệt (TVNKiet) — Scrum Master / Project Lead
- 24125015 – Phạm Hữu Nam (PHNam) — UI/UX Designer
- 24125020 – Huỳnh Chí Tôn (HCTon) — Product Owner / Business Analyst

---

## Achievements since last week

| STT | Description | Due Date | Responsibility | %Complete |
|---|---|---|---|---|
| 1 | Sprint 3 Retrospective & Sprint 4 Planning (SCRUM-121..139 backlog creation) | 21/11 | All | 100% |
| 2 | Setup PostgreSQL Storage Layer & Alembic Migrations (SCRUM-122 kickoff) | 21/11 | NGHao | 90% |
| 3 | Finalize UI Prototype & UC01/UC05 Spec (SCRUM-121 kickoff) | 21/11 | PHNam | 80% |
| 4 | Prepare System Test Plan baseline (SCRUM-128 kickoff) | 22/11 | CQHung | 70% |
| 5 | Research Natural Language Parser & AI Fallback Architecture (SCRUM-123 prep) | 20/11 | TVNKiet | 90% |
| 6 | Review & Align Use Case Specifications for Sprint 4 Scope | 21/11 | HCTon | 100% |
| 7 | Prepare Weekly Report for Week 7 draft (SCRUM-134) | 22/11 | PHNam | 100% |

## Issues and impacts

- **Adjusting Sprint 4 Priorities for PA4 Deliverables:** At the end of Week 6, our project plan scheduled receipt photo scanning (OCR), debt simplification, and VietQR payments for Week 7. However, after reviewing the PA4 requirements, we saw that the assignment requires a real database, one finalized UI design, and at least two fully working features (logging and confirming expenses) with a software release. **Impact:** During Sprint 4 planning on 21/11, we agreed to move receipt scanning and VietQR payments to Sprint 5 and focus Sprint 4 entirely on building a solid, testable working product for PA4.
- **Finalizing One Clear UI Flow from Multiple Design Options:** In PA3, we created two different interface options for each screen to explore ideas. Before coding could begin in Sprint 4, the team needed one final, agreed-upon design showing exactly how buttons, error messages, and split-editing screens work together. **Impact:** We combined both options into one 3-step user flow so the team had a clear design to build from.
- **Moving from Local Mock Storage to a Shared Cloud Database:** Previously, our prototype used simple local storage for testing. When we moved to a shared cloud PostgreSQL database so both the Telegram bot and the Mini App could read and write live data at the same time, concurrent requests caused connection conflicts and setup issues across machines. **Impact:** We set up a shared connection pool and migration scripts so everyone could develop against a stable database.

## Next week's goals

| STT | Description | Due Date | Responsibility |
|---|---|---|---|
| 1 | Setup PostgreSQL Storage Layer & Alembic Migrations (SCRUM-122) | 23/11 | NGHao |
| 2 | Finalize UI Prototype & UC01/UC05 Spec (SCRUM-121) | 23/11 | PHNam |
| 3 | Implement UC03b Expense Parser & UC01 Log Shared Expense (SCRUM-123) | 24/11 | TVNKiet |
| 4 | Implement UC05 Confirm, Reject or Edit Pending Expense (SCRUM-124) | 25/11 | HCTon |
| 5 | Prepare System Test Plan (SCRUM-128) | 25/11 | CQHung |
| 6 | Design Functional Test Cases for All 15 Use Cases (SCRUM-129) | 26/11 | CQHung |
| 7 | Connect Live Database Balances to /balance & Mini App API (SCRUM-125) | 26/11 | NGHao |
| 8 | Write Pytest Tests & Publish GitHub Release v0.2.0 (SCRUM-126) | 27/11 | TVNKiet |
| 9 | Make time durations configurable for testing spec v3.0 (SCRUM-138) | 27/11 | NGHao |
| 10 | Aligning UC01 implementation with new UseCase-Spec (SCRUM-136) | 28/11 | TVNKiet |
| 11 | Aligning UC05 implementation with new UseCase-Spec (SCRUM-137) | 28/11 | HCTon |
| 12 | Execute System Tests for UC01 & UC05 (SCRUM-130) | 28/11 | CQHung |
| 13 | Finalize System Test Report (SCRUM-131) | 28/11 | CQHung |
| 14 | Fill in the Weekly Report for Week 7 & Week 8 (SCRUM-134) | 28/11 | PHNam |
| 15 | Fill SAD Document (Sections 1-4) Based on Sprint 3 Diagrams (SCRUM-139) | 29/11 | HCTon |
| 16 | Package and Submit PA4 Deliverables (SCRUM-135) | 29/11 | PHNam |
