# TroMate — PA5 15-Minute Presentation Script (Group 06)

**Presentation Window:** `15:00` total (`3:00` per member × `5` speakers) + `10:00` individual oral Q&A  
**Slide Count:** `18` slides (`1:1` sync with `pa5_content_audit.md` and `pa5_presentation_script_vi.md`)  
**Speaking Order:**
1. **Huỳnh Chí Tôn** (`24125020` · Product Owner & Business Analyst) — **Slides 1–4** (`0:00 – 3:00`)
2. **Phạm Hữu Nam** (`24125015` · UI/UX & Mini App Developer) — **Slides 5–8** (`3:00 – 6:00`)
3. **Nguyễn Gia Hào** (`24125008` · Technical Lead & Backend Architect) — **Slides 9–11** (`6:00 – 9:00`)
4. **Cao Quảng Hưng** (`24125010` · Quality Assurance & Test Lead) — **Slides 12–15** (`9:00 – 12:00`)
5. **Trịnh Võ Nam Kiệt** (`24125013` · Scrum Master & Settlement Engineer) — **Slides 16–18** (`12:00 – 15:00`)

*(Delivery note: Speaker transitions use thematic bridges rather than stiff "Next, [Name] will present..." handoffs so the narrative flows like one cohesive engineering briefing.)*

---

## Section 1: Problem, Positioning & Agile Project Management (`0:00 – 3:00`)
**Speaker:** Huỳnh Chí Tôn (`24125020` · Product Owner & Business Analyst)

### Slide 01 — TroMate: Shared-Housing Accounting Inside Telegram (`0:00 – 0:30` · `0:30`)
> Good afternoon instructors, teaching assistants, and classmates. Picture a typical shared student apartment in Thủ Đức: one roommate fronts 150,000 đồng for groceries, another pays the Wi-Fi, and at the end of the month a handwritten rent and electricity bill lands on the table. Within two weeks, small advances are forgotten, circular debts pile up, and nobody wants the awkward job of chasing friends for 37,000 đồng.  
> We are **Group 06**, and we built **TroMate**—an automated roommate chief accountant that runs directly inside Telegram.

### Slide 02 — Shared Living Breaks Down Over Micro-Debts and Monthly Rent Math (`0:30 – 1:25` · `0:55`)
> Formalizing this in our Vision Problem Statement: tracking and settling shared living expenses affects roommates in shared rentals and dormitories—especially whoever fronts the monthly utility bill—resulting in forgotten micro-purchases, error-prone electricity and water math, tangled circular debts, and social friction.  
> During inception, we surveyed **nine roommates and university students**—five renting with friends, three in dormitories, and one living with family—and found that four out of nine relied on memory alone. Respondents rated **circular-debt simplification at 4.22 out of 5** and **natural-language chat logging at 4.11 out of 5**. Yet **67 percent** named fear of personal data leakage as their biggest adoption blocker, alongside refusal to install another standalone finance app for small daily splits.

### Slide 03 — Zero-Install Inside Telegram, Built Around Vietnamese Shared Housing (`1:25 – 2:10` · `0:45`)
> That evidence shaped our Product Position Statement. For rooms of two to five students or young professionals in Vietnam, TroMate is a zero-install Telegram Bot and embedded Mini App that logs expenses from everyday chat, extracts bills via OCR, minimizes transfers, and generates NAPAS VietQR codes.  
> Unlike spreadsheets or general apps like Splitwise that require manual entry and separate installs, TroMate lives inside the group chat roommates already use, handles whole-VND accounting, and enforces strict room-isolated privacy. Every **Room Member** logs, reviews, settles, and confirms incoming transfers, while the **Room Representative** also records shared utility and landlord invoices.

### Slide 04 — Five Two-Week Sprints Backed by Real Jira & PR Review Evidence (`2:10 – 3:00` · `0:50`)
> To deliver reliably over twelve weeks, we structured execution into five two-week Scrum sprints tracked on Jira, Slack, and Weekly Reports from Week 1 through Week 12. Each sprint had a clear milestone: Sprint 1 locked our vision and user survey; Sprint 2 froze our Use-Case Specification and Figma Design System; Sprint 3 stood up FastAPI and Neon PostgreSQL; Sprint 4 shipped our working bot milestone; and Sprint 5 closed all 22 Jira issues and 35 story points across eight peer-reviewed pull requests.  
> Every ticket had a single accountable owner across our five roles on the right, and no code reached `main` without peer review—as you can see on screen, where line-by-line review caught a Vietnamese regex parsing bug and required unit tests before merge. That discipline kept our delivery anchored to a clear requirements baseline.

---

## Section 2: Software Requirements, Business Rules & NFRs (`3:00 – 6:00`)
**Speaker:** Phạm Hữu Nam (`24125015` · UI/UX & Mini App Developer)

### Slide 05 — Eleven Active Use Cases Frozen for PA5; Four Secondary Modules Deferred (`3:00 – 3:45` · `0:45`)
> Building on our final Use-Case Specification, we kept our release scope focused—locking **eleven core use cases** across the three stages of an expense instead of stretching thin across every idea:
> - **Capture:** Natural-language chat logging, receipt photo OCR, Vietnamese split parsing, and utility or landlord invoices.
> - **Verify:** Role-based peer review—Agree, Reject with a required reason, or Edit—paired with deadline auto-confirmation.
> - **Settle and Inspect:** Minimum-transfer debt simplification, two-way debt settlement, dynamic EMVCo VietQR generation, scheduled 24- and 48-hour reminders, and our three-tab Mini App ledger.  
> Four secondary administration and voting modules were consciously deferred outside this release so we could harden money accuracy first.

### Slide 06 — Deterministic Business Rules Protect Every Đồng Before Ledger Commit (`3:45 – 4:40` · `0:55`)
> When roommates share money, ambiguity causes disputes, so TroMate enforces four non-negotiable business rules identically across chat, Mini App, and database:
> - First, only the actual payer can record an expense, and odd whole-VND remainders go deterministically to a participating payer—or to the first listed participant in input order when the payer is absent.
> - Second, high-risk bills—rent, electricity, water, and OCR photos—always require **100 percent manual unanimous approval** with no timer, whereas eligible text expenses latch the room's configured **1-to-30-day window** at share time.
> - Third, viewing or scanning a VietQR code never clears a debt; ledger balances update only when the **payment recipient** confirms receipt.
> - Fourth, Free-plan rooms cap OCR at 10 scans per month and settled history at 30 days, while pending reviews and unpaid debts never disappear.

### Slide 07 — Fast Group-Chat Actions Paired with a Three-Tab Embedded Mini App (`4:40 – 5:20` · `0:40`)
> We split user interactions cleanly between two channels—and we want to state our exact UI boundary transparently.  
> In **Telegram chat**, the bot handles fast `/new` text and photo drafts, inline votes, `/balance`, dynamic VietQR cards with two-way payment confirmation, and polite bilingual 24- and 48-hour reminders.  
> Inside the **embedded Mini App**, we built our three-tab workspace—`Phòng` overview, `Số dư` simplified transfers, and `Lịch sử` with 7-, 30-, and 90-day filters plus the 30-day Free-plan banner—alongside the `+ Ghi chi tiêu mới` quick-create modal, role-aware dispute and edit screens, side-by-side OCR draft review, landlord invoice breakdown, and settlement flows. Keeping standalone meter entry in bot flows was a deliberate team trade-off to polish ledger reliability.

### Slide 08 — Measurable Quality Targets Enforced by Cryptographic and Database Guards (`5:20 – 6:00` · `0:40`)
> Our non-functional targets turn user trust into measurable guarantees: **zero VND rounding drift** via `BIGINT` double-entry ledgers and positive-share database constraints; **under 2-second** chat parsing backed by an instant under-5-millisecond regex fallback whenever Gemini is unavailable; **under 5-second** OCR turnaround averaging 3.15 seconds on live receipts; and **100 percent room isolation** by verifying Telegram's `WebAppData` HMAC-SHA256 signature, timestamp freshness, and active room membership on every API call. Enforcing these guarantees consistently under concurrent traffic required a disciplined backend architecture.

---

## Section 3: Architecture, Algorithms & Concurrency (`6:00 – 9:00`)
**Speaker:** Nguyễn Gia Hào (`24125008` · Technical Lead & Backend Architect)

### Slide 09 — Four-Layer Async Architecture with Strict Unit-of-Work Isolation (`6:00 – 7:00` · `1:00`)
> TroMate's backend is structured as a strict four-layer asynchronous pipeline in **Python 3.12**.  
> At the edge, Telegram group webhooks—protected by secret tokens—and Mini App requests—signed with `X-Telegram-Init-Data`—enter **FastAPI** routers and our **aiogram 3** engine. Routers never run SQL or open sessions; they delegate strictly to **Domain Services** covering expenses, Vietnamese split parsing, balances, settlements, room settings, and background scheduling.  
> Every mutating use case executes inside a single **Unit of Work** (`AsyncSession`) over **Neon PostgreSQL 16** via `SQLAlchemy 2`, `asyncpg`, and 12 versioned **Alembic** migrations. External integrations sit behind swappable adapters: multimodal **Google Gemini** paired with local **PaddleOCR** and regex VND fallbacks, pure-Python **EMVCo / NAPAS 247 VietQR** with `CRC16-CCITT` validation, and room-scoped private image storage.

### Slide 10 — Exact Zero-Sum Subset DP Cuts Transfers Beyond Largest-First Greedy (`7:00 – 8:05` · `1:05`)
> Inside our domain core, Debt Simplification illustrates how we refined algorithms beyond textbook baselines. Because confirmed expenses and settlements write zero-sum entries to `ledger_entries`, all member balances sum to zero.  
> A standard **largest-first greedy algorithm** runs in `O(N log N)` and caps transfers at `N - 1`, which already cancels circular chains to zero transfers. However, during Sprint 5 review we proved greedy misses disjoint zero-sum subsets: in our five-member benchmark (`+600k, +500k, +400k, -900k, -600k`), pairing `-900k` with `+600k` first forces **four transfers**.  
> We upgraded `simplify_debts()` in `debt_engine.py` to run **exact zero-sum subset bitmask dynamic programming** (`O(3^n)`) for rooms up to 15 members—partitioning those five balances into two independent zero-sum groups to achieve the **provably optimal three transfers**—while falling back cleanly to `O(N log N)` greedy above 15 members. Both `/balance`, `/debts`, and the Mini App call this exact same pure function.

### Slide 11 — Database Locks and Version Guards Prevent Double-Posting Under Load (`8:05 – 9:00` · `0:55`)
> Three concurrency and trust mechanisms keep that ledger safe in production:
> 1. **Optimistic Version Locking:** Every `Expense` carries a `version` counter. Final approval updates status and appends `ledger_entries` in one transaction using `WHERE id = :id AND version = :v`—preventing duplicate ledger postings when two roommates tap Agree simultaneously, and rejecting stale Mini App cards with `HTTP 409`.
> 2. **Durable PostgreSQL Scheduler:** Time-driven jobs for deadline auto-confirmation and 24- and 48-hour debt reminders claim rows using `FOR UPDATE SKIP LOCKED`, with a 5-minute stale-lease recovery and automatic dead-lettering after 5 retries.
> 3. **Schema & Upload Guards:** Partial unique indexes block duplicate monthly utility or landlord bills, while image uploads enforce magic-byte checks, streaming size limits, and path-traversal protection. Of course, architectural claims only count once verified under automated testing.

---

## Section 4: Automated Testing, Coverage & AI Engineering (`9:00 – 12:00`)
**Speaker:** Cao Quảng Hưng (`24125010` · Quality Assurance & Test Lead)

### Slide 12 — Three Automated Verification Layers Plus 114 Documented Manual Cases (`9:00 – 9:45` · `0:45`)
> To verify TroMate end to end—not just with isolated mocks that miss real wiring bugs—we built a three-layer automated pyramid alongside our manual test workbook, all runnable via single commands in `README.md`:
> - First, **686 automated unit and component tests** across 13 test agents (`91.6%` unit statement coverage), isolating parsers, bitmask debt DP, VietQR `CRC16`, HMAC `initData` tampering, and OCR fallbacks across normal, boundary, and error cases.
> - Second, **82 live PostgreSQL integration tests** across 14 Neon database suites, paired with **114 documented functional test cases** in `TestCases.xlsx` covering our 11 in-scope use cases, with 6 to 22 cases per use case, well above PA5's 3-case minimum.
> - Third, **111 automated system and UI scenarios** running a real FastAPI server, real PostgreSQL database, and headless Chromium via **Playwright** with `coverage.py` branch instrumentation attached inside the live server.

### Slide 13 — 111 System Scenarios Achieve 87.6% Functional Coverage With Zero Surprises (`9:45 – 10:30` · `0:45`)
> In our pre-fix system-test baseline across **111 automated scenarios**—with 6 to 11 scenarios for every implemented use case, exceeding the 5-scenario requirement—**105 passed**, **6 stopped at documented `@known_defect` assertions**, and **0 failed unexpectedly** (before `PR #51` subsequently resolved three of those in-scope defects).  
> Mapping every scenario against all 97 release functions in our scope, automated system tests verify **85 passing features—87.6 percent functional coverage** (and **83.5 percent** even excluding features with an open defect), clearing the 80 percent bar across chat logging, OCR quotas, role-gated reviews, 3-transfer debt optimality, and Mini App room isolation.

### Slide 14 — 81.5% Running-Server Statement Coverage and Two Remaining Open Gaps (`10:30 – 11:15` · `0:45`)
> Inside the running backend across all 8,788 executable statements in `app/`—with zero modules excluded—system tests achieved **81.5 percent statement coverage**, **83.9 percent method coverage**, and **57.6 percent branch coverage**, while Chromium recorded **85.0 percent Mini App JavaScript function coverage**.  
> Rather than hiding flaws to fake a 100 percent pass badge, our team collectively tracked every documented defect honestly: after merging `PR #51`—which fixed percentage-split rounding, Room-Rep meter checks, duplicate settlement guards, and Mini App VietQR—only **two in-scope defects** remain open (`SYS-DEF-03` missing group notice on overdue confirmation and `SYS-DEF-04` missing Telegram message when payment status changes), plus one deferred voting tie (`SYS-DEF-05`), leaving **three `@known_defect` stops** total.

### Slide 15 — How We Directed AI — And Four Real Defects Human Review Caught (`11:15 – 12:00` · `0:45`)
> We apply that same engineering honesty to how we used AI coding tools. AI accelerated boilerplate and test scaffolding, but **every prompt was bound to our Use-Case Specification rules, `UnitOfWork` boundaries, and integer `BIGINT` VND types**—and every pull request underwent multi-round human review:
> - On our **core backend pull request**, **three human review rounds** resolved **21 findings**: we caught AI sorting payer-absent participants alphabetically (`An` before `Zed`) instead of input order, upgraded greedy 4-transfer matching to exact 3-transfer dynamic programming, and added streaming upload caps.
> - On our **Mini App pull request**, **three review rounds** caught a render-order race where AI drew filter chips *before* populating category dropdown options, and enforced the 30-day Free history banner.
> - And on our **webhook regression tests**, humans caught `assert` statements placed inside a background task where failures were silently swallowed. That rigor is directly visible in the running software.

---

## Section 5: Live Main-Flow Software Demo & Closing (`12:00 – 15:00`)
**Speaker:** Trịnh Võ Nam Kiệt (`24125013` · Scrum Master & Settlement Engineer)

### Slide 16 — Main Flow in Telegram: Natural-Language Drafts to Polite Reminders (`12:00 – 13:00` · `1:00`)
> Let's walk through the working software solving all three roommate pain points we opened with—using authentic captures from our live Telegram bot and PostgreSQL backend.  
> First, **eliminating forgotten micro-debts**: in the room's Telegram group, a roommate types a natural Vietnamese command such as `/new đi chơi hết 500k` (or sends a receipt photo). Within two seconds, TroMate parses the Vietnamese slang, locks the sender as payer with their approval recorded, latches the room's review window, and posts an interactive pending card without touching anyone's balance prematurely.  
> Once roommates tap **Đồng ý**, the card updates in place to **Đã xác nhận**, writes atomic whole-VND `ledger_entries`, and updates `/balance` immediately. And to solve **awkward debt chasing**, after 24 and 48 hours our `SKIP LOCKED` scheduler sends a polite bilingual reminder with a one-tap payment deep-link—never nagging once a transfer is reported or settled.

### Slide 17 — Three-Tab Mini App Workspace: Overview, Netted Balances, and Audited History (`13:00 – 14:05` · `1:05`)
> Opening the embedded Mini App inside Telegram solves the second pain point—**messy end-of-month bookkeeping**—with zero installation:
> - On the **`Phòng` (Overview) tab**, roommates inspect total period spending, category breakdowns, and tap **`+ Ghi chi tiêu mới`** to log an equal-split expense directly from the modal.
> - Switching to **`Số dư` (Balances)** displays each member's personal net position alongside our minimum-transfer settlement plan, matching `/balance` to the exact đồng.
> - On **`Lịch sử` (History)**, roommates filter by 7, 30, or 90 days, category, and status; selecting 90 days on a Free room triggers our 30-day settled-history cap notice while keeping pending items visible for review.
> - Tapping a pending item or **`Ghi hóa đơn chủ trọ`** opens our role-gated review and dispute screen or itemized electricity, water, and rent breakdown—requiring unanimous manual approval before a single đồng hits the ledger.

### Slide 18 — Zero-Install UX, Verified Integer-VND Ledger, and Honest Engineering (`14:05 – 15:00` · `0:55`)
> To summarize Group 06's work on TroMate:
> - First, **disciplined product delivery**: we froze an 11-use-case MVP baseline and delivered a zero-install, Vietnam-first Telegram Bot and three-tab Mini App with exact integer-VND accounting and EMVCo VietQR support.
> - Second, **measured automated verification**: 686 unit and component tests (`91.6%` unit coverage), 82 Neon PostgreSQL integration tests, 114 documented functional test cases, and 111 live Playwright system scenarios achieving **87.6 percent functional** and **81.5 percent running-server statement coverage**.
> - Third, **collective engineering ownership**: by anchoring development to our Use-Case Specification, running multi-round human PR reviews over AI-assisted code, and reporting every open defect transparently, our entire five-member team understands and stands behind every layer of the system.  
> Thank you for listening—all five of us are ready for your individual oral questions.
