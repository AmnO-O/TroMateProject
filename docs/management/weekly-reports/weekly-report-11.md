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
| 1 | Complete Wave 1-3 Backend Implementation & Migration 20261214core (PR #37) | 14/12 | TVNKiet, NGHao, HCTon | 100% |
| 2 | Implement EMVCo VietQR, Gemini/PaddleOCR & Durable Scheduler | 14/12 | TVNKiet, NGHao | 100% |
| 3 | Implement Operator Console API (UC14 TOTP 2FA) & Room Voting (UC12-UC15) | 14/12 | HCTon | 100% |
| 4 | Execute Backend QA Suite (304 Unit + 63 DB Tests) & Publish QA Report | 15/12 | CQHung | 100% |
| 5 | Conduct PR #37 Code, Security & Frontend Integration Reviews | 15/12 | NGHao, PHNam | 100% |
| 6 | Fix PR #37 Scheduler, Notifier, Voting & Security Findings | 19/12 | TVNKiet, NGHao | 85% |
| 7 | Integrate Mini App Views (UC11, Settlement, Bills, Voting) & UC10 Wiring | 20/12 | PHNam | 75% |
| 8 | Prepare Weekly Report for Week 11 (SCRUM-164) | 20/12 | PHNam | 100% |

## Issues and impacts

- **Integration & Wiring Bugs Found in PR #37 Review:** Although 304 unit tests and 63 DB tests passed, thorough code review uncovered 4 wiring/attribute mismatches (scheduler vote-closer signature, expense.total_amount field name, /window counter attributes, and usage logging) plus 2 security hardening items. Impact: Fixes were queued before merging PR #37, and real create_app() integration checks are being added.
- **Frontend Coverage for New Wave 3 APIs:** The Wave 3 backend added settlement, bill OCR, room voting, and operator endpoints, while Mini App UI on the integration branch was still at the Spike/UC11 stage. Impact: We prioritized merging feat/uc11-miniapp and building the remaining Mini App and /operator views before Week 12 system testing.

## Next week's goals

| STT | Description | Due Date | Responsibility |
|---|---|---|---|
| 1 | Merge PR #37 Fixes, UC10 Reminder Copy & UC11 Mini App into main | 22/12 | TVNKiet, NGHao, PHNam |
| 2 | Complete Remaining Mini App Screens (Settlement, Bills, Voting) & Operator UI | 23/12 | PHNam, HCTon |
| 3 | Verify Live Cloudflare R2, VietQR Bank Scan & Multi-Account Telegram E2E | 24/12 | NGHao, HCTon |
| 4 | Run Automated Unit Testing Agents & Measure >=80% Code Coverage | 25/12 | NGHao, TVNKiet |
| 5 | Run Automated System/UI Tests (>=5 Scenarios/UC, >=80% Coverage) | 26/12 | CQHung, PHNam |
| 6 | Finalize TestCases.xlsx, TestReport.xlsx & Automated Test Report | 26/12 | CQHung |
| 7 | Prepare Presentation Slides (15-20 Slides) & Rehearse Oral Exam | 27/12 | All |
| 8 | Finalize Weekly Report 12 (SCRUM-164) & Freeze PA5-Group06.zip | 27/12 | PHNam |
