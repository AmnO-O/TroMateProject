# Weekly Report

**02/11/2026 – 08/11/2026**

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
| 1 | Sprint 3 Planning & decision on automatic payment notification research (T05/T07) | 02/11 | All | 100% |
| 2 | Bot skeleton and Telegram webhook implementation (T07.1) | 08/11 | NGHao | 100% |
| 3 | CI pipeline setup: GitHub Actions for linting and unit tests (T07.2) | 05/11 | CQHung | 100% |
| 4 | PostgreSQL and Redis setup, initial database schema & migrations (T07.3) | 06/11 | TVNKiet | 100% |
| 5 | Natural-language expense parsing: extract amount, payer, and payees (T08.1) | 08/11 | NGHao | 100% |
| 6 | Currency normalization engine for Vietnamese slang (k, tr, củ ...) (T08.2) | 08/11 | TVNKiet | 100% |
| 7 | Curate test corpus of real chat expense messages for validation (T08.3) | 07/11 | CQHung | 100% |
| 8 | Draft Software Architecture Document (SAD) and system overview (T12.1) | 08/11 | NGHao | 100% |
| 9 | Design UML models: class, sequence, and state diagrams (T12.2) | 08/11 | HCTon | 100% |
| 10 | Draft Test Plan and baseline test cases for text logging flow (T12.3) | 08/11 | CQHung | 100% |
| 11 | Prepare UI assets & component specs for confirmation cards and opt-out settings (T09.2, T10.2) | 08/11 | PHNam | 100% |
| 12 | Fill in Weekly Report for Week 5 (SCRUM-106) | 08/11 | PHNam | 100% |

## Issues and impacts

- **Local Bot Testing:** Testing Telegram webhooks on personal computers required setting up tunneling tools (like ngrok), which caused network timeouts and extra setup steps for each member. **Impact:** The team created mock webhooks and automated tests in GitHub Actions CI, allowing everyone to build and test features offline quickly without needing tunnels.
- **Vietnamese Chat Slang & Numbers:** Roommates often use slang like '50k', '1 củ', 'nửa triệu', or '2 lít' when texting expenses, making it easy for the bot to misread numbers. **Impact:** We collected over 50 real chat messages to test our parser, added rules for common slang, and set up a confirmation card with buttons so users can easily check and edit the amount before saving.
- **Debt Simplification vs. Privacy:** We looked into algorithms that reduce the number of payments across the room. However, this can confuse users (paying someone they don't directly owe) and accidentally reveals private debts between other roommates. **Impact:** We decided that members should pay each other directly for personal expenses to protect privacy. Debt simplification will only apply to shared bills that the whole room already knows about, like electricity and water.
- **Automated Payment Notifications:** We researched MoMo and ZaloPay APIs to see if the app could detect transfers automatically. However, banks only provide transfer webhooks to registered businesses, not personal accounts. **Impact:** For our MVP, we chose dynamic VietQR codes with transfer details pre-filled. After sending money, the payer taps 'I have transferred' and the recipient taps 'Confirm Received' once the money arrives.

## Next week's goals

| STT | Description | Due Date | Responsibility |
|---|---|---|---|
| 1 | Revise Use-case Specification (SCRUM-114) | 13/11 | CQHung |
| 2 | Design System Context Diagram (SCRUM-115) | 14/11 | HCTon |
| 3 | Design UI Prototypes (2 Options per key screen) (SCRUM-118) | 14/11 | PHNam |
| 4 | Design Database Schema (ERD) (SCRUM-117) | 14/11 | TVNKiet |
| 5 | Design System Component Diagram (SCRUM-116) | 14/11 | NGHao |
| 6 | Fill in the Weekly Report (Week 5 & Week 6) (SCRUM-119) | 15/11 | PHNam |
| 7 | Package and Submit PA3 Deliverables (SCRUM-120) | 15/11 | PHNam |
