# Weekly Report

**09/11/2026 – 15/11/2026**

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
| 1 | Revise Use-case Specification (SCRUM-114) | 13/11 | CQHung | 100% |
| 2 | Design System Context Diagram (SCRUM-115) | 14/11 | HCTon | 100% |
| 3 | Design UI Prototypes (2 Options per key screen) (SCRUM-118) | 14/11 | PHNam | 100% |
| 4 | Design Database Schema (ERD) (SCRUM-117) | 14/11 | TVNKiet | 100% |
| 5 | Design System Component Diagram (SCRUM-116) | 14/11 | NGHao | 100% |
| 6 | Fill in the Weekly Report (Week 5 & Week 6) (SCRUM-119) | 15/11 | PHNam | 100% |
| 7 | Package and Submit PA3 Deliverables (SCRUM-120) | 15/11 | NGHao | 100% |

## Issues and impacts

- **Revising Use Case Specifications based on TA Feedback (SCRUM-114):** Following the evaluation of our PA2 baseline, the TA asked us to refine several use cases because our earlier design proved too rigid and ambiguous for real roommate life. Previously, a hardcoded 5-minute timeout often auto-approved bills while roommates were busy in class or working, leading to unfair charges; forcing strictly equal splits ignored everyday realities like unequal air-conditioner usage or personal meals; and silently updating expenses without an 'Edited' badge or visual highlights raised trust issues since roommates could not easily spot what changed. Additionally, separating photo errors into two disconnected paths bloated the document with repetitive steps between text and photo logging, while leaving the Room Leader's authority undefined created management loopholes and left out monthly spending overviews. **Impact:** CQHung thoroughly revised the Use-case document for the PA3 submission to resolve these exact shortcomings. The updated specifications now allow roommates to agree on and customize their review countdown, support flexible custom and ratio-based splits, make bill edits completely transparent with highlighted changes, unify image error corrections into a single step, clearly separate the Room Leader's administrative permissions from regular members, and introduce periodic room spending reports.
- **Designing Two UI Options per Screen (SCRUM-118):** The PA3 instructions required providing two different interface designs for each key screen, along with clear pros and cons. **Impact:** PHNam designed Option 1 (Personal Ledger View) and Option 2 (Room Spending Overview with quick-add button) for the Dashboard, as well as dual designs for bill creation and VietQR payments. All mockups and trade-off tables were compiled into 'UI Design.docx'.
- **Database Design and System Architecture (SCRUM-116, SCRUM-117):** We needed a database design that supports concurrent updates from both the Telegram bot and Mini App without locking up or losing history. **Impact:** TVNKiet and NGHao finalized the PostgreSQL database schema on Neon with version-based locking, separated user profiles from room memberships, and created an append-only ledger so all debt records remain fully traceable and reliable.

## Next week's goals

| STT | Description | Due Date | Responsibility |
|---|---|---|---|
| 1 | Sprint 4 Planning & backlog refinement for receipt photo scanning and debt settlement (T13, T14, T15) | 16/11 | All |
| 2 | Implement receipt & bill photo upload pipeline to Cloudflare R2 (T13.1) | 18/11 | NGHao |
| 3 | Integrate OCR engine (Google Cloud Vision / Gemini Flash) for invoice item & total extraction (T13.2) | 20/11 | NGHao |
| 4 | Develop Debt Simplification algorithm (greedy graph reduction for net debts) (T14.1) | 21/11 | TVNKiet |
| 5 | Implement Dynamic VietQR generator payload standard (EMVCo / NAPAS 247) (T15.1) | 21/11 | TVNKiet |
| 6 | Unit and integration tests for debt simplification and receipt OCR extraction (T13.3, T14.2) | 22/11 | CQHung |
| 7 | Design Mini App screens for VietQR display and settlement proof submission (T15.2) | 22/11 | PHNam |
| 8 | Fill in Weekly Report for Week 7 (SCRUM-106) | 22/11 | PHNam |
