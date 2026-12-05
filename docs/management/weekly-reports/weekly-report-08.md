# Weekly Report

**23/11/2026 – 29/11/2026**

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
| 1 | Finalize UI Prototype & UC01/UC05 Spec (SCRUM-121) | 23/11 | PHNam | 100% |
| 2 | Setup PostgreSQL Storage Layer & Alembic Migrations (SCRUM-122) | 23/11 | NGHao | 100% |
| 3 | Implement UC03b Expense Parser & UC01 Log Shared Expense (SCRUM-123) | 24/11 | TVNKiet | 100% |
| 4 | Implement UC05 Confirm, Reject or Edit Pending Expense (SCRUM-124) | 25/11 | HCTon | 100% |
| 5 | Prepare System Test Plan (SCRUM-128) | 25/11 | CQHung | 100% |
| 6 | Design Functional Test Cases for All 15 Use Cases (SCRUM-129) | 26/11 | CQHung | 100% |
| 7 | Connect Live Database Balances to /balance & Mini App API (SCRUM-125) | 26/11 | NGHao | 100% |
| 8 | Write Pytest Tests & Publish GitHub Release v0.2.0 (SCRUM-126) | 27/11 | TVNKiet | 100% |
| 9 | Make time durations configurable for testing spec v3.0 (SCRUM-138) | 27/11 | NGHao | 90% |
| 10 | Aligning UC01 implementation with new UseCase-Spec (SCRUM-136) | 28/11 | TVNKiet | 100% |
| 11 | Aligning UC05 implementation with new UseCase-Spec (SCRUM-137) | 28/11 | HCTon | 100% |
| 12 | Execute System Tests for UC01 & UC05 (SCRUM-130) | 28/11 | CQHung | 100% |
| 13 | Finalize System Test Report (SCRUM-131) | 28/11 | CQHung | 100% |
| 14 | Fill in the Weekly Report for Week 7 & Week 8 (SCRUM-134) | 28/11 | PHNam | 100% |
| 15 | Fill SAD Document (Sections 1-4) Based on Sprint 3 Diagrams (SCRUM-139) | 29/11 | HCTon | 100% |
| 16 | Complete SAD Sections 5-6 (Deployment & Implementation View) (SCRUM-127) | 29/11 | All | 100% |
| 17 | Package and Submit PA4 Deliverables (SCRUM-135) | 29/11 | PHNam | 100% |

## Issues and impacts

- **Updating Business Rules Mid-Sprint:** While testing the expense flow, we found mismatches with real roommate habits—utility bills must be approved manually without a timer, and leftover amounts needed a fixed split rule. **Impact:** We updated the expense logging logic, scheduled matching updates for expense confirmation, and made timer durations configurable for faster testing.
- **Writing Functional Test Cases for All 15 Use Cases:** Documenting functional test cases for every one of our 15 use cases was a heavy workload alongside live system testing. **Impact:** We grouped the test cases by feature area and completed the full test case suite on time.
- **Completing the SAD Document Template:** In PA3, our System Context and Component diagrams were submitted without filling out the full Software Architecture Document template. **Impact:** We integrated the PA3 diagrams into Sections 1–4 and completed Sections 5–6 (Deployment Diagram and Implementation View) in the full template for the PA4 submission.

## Next week's goals

| STT | Description | Due Date | Responsibility |
|---|---|---|---|
| 1 | Sprint 5 Planning & backlog refinement (aligning T13–T15 carry-over with Sprint 5) | 30/11 | All |
| 2 | Carry-over: Receipt/bill OCR & multimodal input, debt simplification, and VietQR (T13, T14, T15) | 03/12 | NGHao, TVNKiet |
| 3 | Meter scanner: Meter digit OCR (T17.1) | 04/12 | TVNKiet |
| 4 | Meter scanner: Rent invoice breakdown (T17.2) | 04/12 | HCTon |
| 5 | Polite automated reminders: Reminder scheduler (24 h / 48 h) (T18.1) | 05/12 | NGHao |
| 6 | Polite automated reminders: Message templates with VietQR button (T18.2) | 05/12 | PHNam |
| 7 | Mini App API endpoints and Telegram authentication (T19.1) | 05/12 | NGHao |
| 8 | Mini App: Room overview and history screens (T19.2) & start personal dashboard (T19.3) | 06/12 | PHNam |
| 9 | Automated tests and QA verification for OCR, VietQR, reminders, and meter scanner | 06/12 | CQHung |
| 10 | Fill in Weekly Report for Week 9 | 06/12 | PHNam |
