# TroMate — Roommate Expense & Rent Reconciliation Bot

[![Status](https://img.shields.io/badge/Status-Released%20v1.0.0%20(PA5)-brightgreen.svg)](#status)
![Course](https://img.shields.io/badge/Course-CS300%20(24A01)-green.svg)
[![Group](https://img.shields.io/badge/Group-06-orange.svg)](#team)
[![Platform](https://img.shields.io/badge/Platform-Telegram%20Mini%20App-2CA5E0.svg)](#platform-and-services)

> **The dorm's automatic "chief accountant"** — living right inside your group chat, eliminating the friction of tracking shared money, parsing rent bills, and settling debts.

Practical assignments for **Elements of Software Engineering** (24A01) — Advanced Program in Computer Science (APCS), Faculty of Information Technology, University of Science, VNU-HCM.

---

## Quick Links

- **GitHub Repository:** [AmnO-O/TroMateProject](https://github.com/AmnO-O/TroMateProject)
- **Latest Release:** [v1.0.0 (PA5 Final Release)](https://github.com/AmnO-O/TroMateProject/releases/tag/v1.0.0)
- **PA5 Demo Video:** [Google Drive](https://drive.google.com/file/d/15Ns89ygR_XOzBuOGnQfcj8dF90uayRSD/view?usp=sharing)
- **Jira Board:** [APCS CS300 Jira](https://apcs24-cs300.atlassian.net/jira)
- **User Survey Form:** [Google Forms Survey](https://docs.google.com/forms/d/e/1FAIpQLScM5yP4aliMYLqN7aDY88b7SqNZ4aVUaF5TYSiHEhPrL0CenA/viewform)
- **Quickstart Guide:** [Setup & Getting Started](#quickstart)

---

## Quickstart

### Step 1: Install Prerequisites
- **Python 3.12+** & **[`uv`](https://docs.astral.sh/uv/)**: Fast package manager (`powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"` on Windows or `curl -LsSf https://astral.sh/uv/install.sh | sh` on macOS/Linux).
- **PostgreSQL**: PostgreSQL 16 database (a free serverless instance on [Neon.tech](https://neon.tech) or a local PostgreSQL instance).
- **Cloudflare Tunnel (`cloudflared`)**: HTTPS reverse tunnel (`winget install --id Cloudflare.cloudflared` on Windows or `brew install cloudflared` on macOS).
- **Telegram Account**: To create and test the bot.

---

### Step 2: Clone & Sync Dependencies
```bash
git clone https://github.com/AmnO-O/TroMateProject.git
cd TroMateProject/src/backend
uv sync --all-extras
```

---

### Step 3: Start HTTPS Tunnel (cloudflared)
In a new terminal window (Terminal 1), start a public HTTPS tunnel forwarding to port 8000:
```bash
cloudflared tunnel --url http://127.0.0.1:8000
```
> Keep this terminal running. Copy the printed HTTPS URL (e.g., `https://xxxx.trycloudflare.com`) without a trailing slash.

---

### Step 4: Create Telegram Bot (@BotFather)
1. Open Telegram, message [@BotFather](https://t.me/BotFather), and send `/newbot`.
2. Set a bot name and username ending in `bot`. Copy the HTTP API **Bot Token**.
3. **Disable Group Privacy** (essential to receive group messages without mentions):
   - In `@BotFather`, run `/mybots` → select your bot → **Bot Settings** → **Group Privacy** → **Turn off**.
4. *(Optional)* Set Menu Button for Mini App:
   - **Bot Settings** → **Menu Button** → **Configure menu button** → enter `https://<PUBLIC_BASE_URL>/miniapp` and title `TroMate`.
5. Add your bot to your roommate Telegram group (give Admin rights for pin/inline features).

---

### Step 5: Initialize Database
Create a PostgreSQL database (e.g. create a free project on [Neon.tech](https://neon.tech) or a local PostgreSQL instance) and copy its connection string (`DATABASE_URL`).

---

### Step 6: Configure Environment (`.env`) & Run Migrations
In your main terminal (Terminal 2, inside `src/backend`), create `.env` from `.env.example`:
```bash
cp .env.example .env          # Windows PowerShell: Copy-Item .env.example .env
```
Fill in the collected credentials:
- `DATABASE_URL`: Connection string from Step 5 (Neon: `postgresql://<user>:<password>@<endpoint>.neon.tech/neondb?sslmode=require` or local: `postgresql://postgres:password@localhost:5432/tromate`).
- `TELEGRAM_BOT_TOKEN`: Bot token from @BotFather in Step 4.
- `TELEGRAM_WEBHOOK_SECRET`: Random secret string (16–256 characters of `[A-Za-z0-9_-]`, e.g. `tromatesecret123456`).
- `PUBLIC_BASE_URL`: Public HTTPS tunnel URL from Step 3 without a trailing slash (e.g. `https://your-domain.trycloudflare.com`).
- `OPERATOR_JWT_SECRET`: **Must be replaced.** The app refuses to start with the example value. Generate one with
  `uv run python -c "import secrets; print(secrets.token_hex(32))"`.
- `BOT_LIBRARY`: Keep default `aiogram` (required for every expense, photo and reminder flow).
- `AUTO_SET_WEBHOOK`: Set `true` to auto-register the webhook with Telegram on startup.
- `GEMINI_API_KEY` *(optional)*: Google AI Studio API key for `gemini-3.5-flash-lite`. If blank, text falls back to the built-in VND parser and photos to the local OCR engine, which reads less reliably.

Apply database schema migrations:
```bash
uv run alembic upgrade head
```

---

### Step 7: Run Application
In `src/backend` (Terminal 2):
```bash
uv run uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```
> The bot token must be real: the application calls Telegram on startup and stops if the token is rejected.
> It then registers the webhook. Check `http://127.0.0.1:8000/health`, and the webhook status with:
> `uv run python scripts/manage_webhook.py info`

---

### Usage & Testing

#### How to Use in Telegram
1. **/start** or **/help**: Test bot connectivity and view the help menu.
2. **/new [text]** (in roommate group): Log a shared expense with Vietnamese natural language:
   - Equal split: `/new Đi chợ 150k chia đều cả phòng`
   - Specific members: `/new Mua bình nước 60k chia tao với Nam`
   - Utilities/Rent: `/new Tiền điện tháng 11 hết 650k`
   - Tap `[✓ Chia sẻ]` to broadcast the draft card to the room.
3. **Confirm / Reject (UC05)**: Roommates tap `[✓ Đồng ý]` or `[✕ Từ chối]` with a reason. Eligible text expenses are confirmed automatically once the room's review window (1–30 days) ends. Rooms without a window, photo expenses, rent and utilities always need manual approval.
4. **/balance** (in group): View live debt balances and simplified debt settlement transfers. Tap `🔄 Làm mới` to update.
5. **Receipt photo (UC03a)**: Send a photo in the group with the caption `/new`, check the values the bot read, then share.
6. **/debts** (in group): See the transfers you owe and pay them by VietQR. The recipient confirms receipt before the debt is cleared.
7. **/app**: Open the Mini App for the room overview, history, landlord invoice and meter photos (Room Rep), bank accounts and payments.

#### Run Automated Tests

From `src/backend`, after `uv sync --all-extras`:

| Suite | Command | Needs |
|---|---|---|
| Unit tests with coverage | `uv run --all-extras --group system python -m tests.unit` | Nothing else (about 1 minute) |
| System/UI tests with coverage | `uv run --all-extras --group system python -m tests.system` | Chromium and PostgreSQL server programs (6–10 minutes) |
| Lint | `uv run ruff check .` | Nothing else |

Install Chromium once before the system tests:

```bash
uv run --all-extras --group system playwright install --with-deps chromium-headless-shell
```

Neither suite needs a `.env`, a Telegram account or a Gemini key. Reports are written to `unit-test-results/` and
`system-test-results/`. The [backend README](src/backend/README.md#tests-and-lint) covers database tests and options.

---

## Overview

TroMate lives inside your roommate group chat (Telegram bot + Mini App) and handles the shared bookkeeping nobody wants to do manually: logging expenses, reading bills, agreeing on splits, and settling debts with the fewest transfers.

---

## Key Features

Release **[v1.0.0](https://github.com/AmnO-O/TroMateProject/releases/tag/v1.0.0)** (PA5) covers these 11 use cases ([scope matrix](docs/requirements/pa5-scope-matrix.md)):

| Feature | Use case | Description |
|---|---|---|
| **Natural-language logging** | UC01, UC03b | `/new` turns Vietnamese text into a draft with amount, category, participants and an equal or exact-amount split. The sender reviews it before sharing. |
| **Receipt photos** | UC03a | Reads merchant, items and total from a photo. The sender corrects the values before sharing. |
| **Landlord invoice and meters** | UC04 | The Room Rep fills in rent, electricity, water and surcharges by hand or from a photo, sees mismatches, and previews the split. |
| **Review** | UC05 | Members agree or reject with a reason. A rejection freezes the expense until its creator edits or cancels it. |
| **Automatic confirmation** | UC06 | Eligible text expenses are confirmed when the room's 1–30 day window ends. |
| **Debt simplification** | UC07 | Suggests the minimum number of transfers (exact for up to 15 members with a balance, greedy above that). |
| **Settlement and VietQR** | UC08, UC09 | QR code with the exact amount and reference. Only the recipient's confirmation clears the debt. |
| **Debt reminders** | UC10 | One polite reminder after 24 hours of debt and one after 48 hours. |
| **Mini App** | UC11 | Room overview, personal balance, filterable history, invoices and payments. |

### Known Limitations

- UC12–UC15 (categories, window voting, operator statistics, window change requests) have code in the repository but are outside the PA5 release scope. In UC13, a tie between two windows picks the larger one instead of their mean (SYS-DEF-05).
- Usage anomaly detection, monthly reports, chores and a shared fund are not implemented.
- Expense, photo and reminder flows work only with `BOT_LIBRARY=aiogram`.
- Free rooms can read 10 photos per month. Text entry stays available.
- A debt reminder that Telegram fails to deliver is not sent again.
- Remaining defects and their status are listed in [`docs/test/TestReport.xlsx`](docs/test/TestReport.xlsx).

---

## How It Works

```mermaid
flowchart LR
    A["Member"] -->|"message or photo"| B["TroMate Bot<br/>(parser + OCR)"]
    B --> D["Draft reviewed by sender"]
    D --> E["Room agrees<br/>or window ends"]
    E --> C[("Room ledger")]
    C --> F["Minimum transfers"]
    F --> G["VietQR payment"]
    G --> H["Recipient confirms receipt"]
    H --> C
```

1. **Daily expense:** `/new` → draft → share → roommates agree or reject → ledger.
2. **Monthly bill:** the Room Rep opens the invoice form → optional photo reading → review and preview → everyone approves → ledger.
3. **Settlement:** `/debts` or the Mini App → VietQR → bank transfer → payer reports it → recipient confirms → ledger.

Early user flows and screens are documented in [`pa/PA2-Group06/ui-prototyping/UI_PROTOTYPING.md`](pa/PA2-Group06/ui-prototyping/UI_PROTOTYPING.md).

---

## Platform and Services

TroMate is designed as a **zero-install, mobile-first** application utilizing free-tier infrastructure.

| Component / Service | Technology | Details / Access |
|---|---|---|
| **User Interface** | Telegram Bot API + Mini App | Group chat bot and one HTML/JavaScript page served by the backend |
| **Payment** | VietQR (NAPAS 247) | QR codes generated locally with amount and reference; the app never moves money |
| **Backend** | Python 3.12 / FastAPI / aiogram | Webhook, Mini App API, in-process scheduler |
| **Database** | PostgreSQL 16 or Neon | SQLAlchemy (async) and Alembic migrations |
| **Text and photo reading** | Google Gemini, with a local parser and RapidOCR/PaddleOCR fallback | `GEMINI_API_KEY` is optional |
| **Image storage** | Local folder or Cloudflare R2 | `IMAGE_STORAGE_BACKEND` |

---

## Project Layout

```text
TroMateProject/
├── docs/                             # Living project documentation library
│   ├── analysis-and-design/          # UI design system, technical spikes, use case diagrams
│   ├── management/                   # SDP, MVP plan, weekly reports
│   ├── requirements/                 # Living Vision document
│   ├── test/                         # Test plan, cases and reports
│   └── usecase-specification/        # Use-Case Specification v3.0
├── pa/                               # Graded course practical assignments
│   ├── PA0/                          # Project proposal, tool index & group setup
│   ├── PA1-Group06/                  # PA1 submission package (frozen)
│   ├── PA2-Group06/                  # PA2 submission package (frozen)
│   ├── PA3-Group06/                  # PA3 submission package (frozen)
│   │   ├── component-diagram/        # component-diagram.pdf
│   │   ├── db-design/                # database-schema-erd.md
│   │   ├── project-execution-and-tracking/
│   │   ├── system-context/           # system-context-description.docx
│   │   ├── ui-design/                # UI Design.docx
│   │   ├── use-case-specification/   # usecase-specification-v2.0.docx
│   │   └── weekly-reports/           # weekly-report-05.docx & weekly-report-06.docx
│   ├── PA4-Group06/                  # PA4 submission package (frozen)
│   └── PA5-Group06/                  # PA5 submission package
│       ├── presentation/             # Slides
│       ├── requirements/             # Release scope matrix
│       ├── system-tests/             # System test report, coverage and screenshots
│       ├── test/                     # Manual test cases, test reports and evidence
│       └── unit-tests/               # Unit test report and coverage
├── src/                              # Application source code
│   ├── backend/                      # FastAPI backend, Telegram bot, Mini App and tests
│   └── ocr-spike/                    # OCR evaluation spike (SCRUM-99)
└── README.md                         # Project overview & guide
```

---

## Documentation Index

| Deliverable / Artifact | Path / Location |
|---|---|
| **Project Proposal (PA0)** | [`pa/PA0/project-proposal.md`](pa/PA0/project-proposal.md) |
| **Tools & Infrastructure Index (PA0)** | [`pa/PA0/tools.md`](pa/PA0/tools.md) |
| **Software Development Plan (v2.0)** | [`pa/PA2-Group06/project-plan/TroMate_SDP_v2.0.docx`](pa/PA2-Group06/project-plan/TroMate_SDP_v2.0.docx) |
| **Vision Document (v2.0)** | [`pa/PA2-Group06/vision/rup_vision_sp_v2.9.docx`](pa/PA2-Group06/vision/rup_vision_sp_v2.9.docx) |
| **Use Case Specification (12 UCs)** | [`pa/PA2-Group06/use-case-specification/usecase-specification.docx`](pa/PA2-Group06/use-case-specification/usecase-specification.docx) |
| **Use Case Diagram** | [`pa/PA2-Group06/use-case-specification/diagram.png`](pa/PA2-Group06/use-case-specification/diagram.png) |
| **UI Prototyping Specification** | [`pa/PA2-Group06/ui-prototyping/UI_PROTOTYPING.md`](pa/PA2-Group06/ui-prototyping/UI_PROTOTYPING.md) |
| **UI Design System** | [`docs/analysis-and-design/TroMate_UI_Design_System.md`](docs/analysis-and-design/TroMate_UI_Design_System.md) |
| **Technical Spikes: Mini App Backend** | [`docs/analysis-and-design/technical-spike-miniapp-backend.md`](docs/analysis-and-design/technical-spike-miniapp-backend.md) |
| **Technical Spikes: OCR Evaluation** | [`docs/analysis-and-design/TECHNICAL_SPIKES_SCRUM-99_OCR.md`](docs/analysis-and-design/TECHNICAL_SPIKES_SCRUM-99_OCR.md) |
| **Technical Spikes: E-Wallet Integration** | [`docs/analysis-and-design/ewallet.md`](docs/analysis-and-design/ewallet.md) |
| **Telegram Bot Library Evaluation** | [`docs/analysis-and-design/telegram-bot-library-evaluation.md`](docs/analysis-and-design/telegram-bot-library-evaluation.md) |
| **Database Schema & ERD (PA3)** | [`docs/analysis-and-design/database-schema-erd.md`](docs/analysis-and-design/database-schema-erd.md) |
| **Component Diagram (PA3)** | [`docs/analysis-and-design/component-diagram.pdf`](docs/analysis-and-design/component-diagram.pdf) |
| **Use-Case Specification v3.0** | [`docs/usecase-specification/usecase-specification-v3.0.docx`](docs/usecase-specification/usecase-specification-v3.0.docx) |
| **PA5 Scope Matrix** | [`docs/requirements/pa5-scope-matrix.md`](docs/requirements/pa5-scope-matrix.md) |
| **Test Plan** | [`docs/test/TestPlan.docx`](docs/test/TestPlan.docx) |
| **Test Cases (PA5)** | [`docs/test/TestCases.xlsx`](docs/test/TestCases.xlsx) |
| **Test Report and Defects (PA5)** | [`docs/test/TestReport.xlsx`](docs/test/TestReport.xlsx) |
| **Automated Test Report (PA5)** | [`docs/test/AutomatedTestReport.docx`](docs/test/AutomatedTestReport.docx) |
| **Weekly Reports (Week 1 – 8)** | [`docs/management/weekly-reports/`](docs/management/weekly-reports/) |
| **Documentation Library Index** | [`docs/README.md`](docs/README.md) |

---

## Status

**Current Phase:** `Released — v1.0.0 (Sprint 5 / PA5 Final Release)`

- [x] Project Proposal & Tool Setup (PA0)
- [x] Problem Validation & User Survey
- [x] Baseline Software Development Plan & Vision Document (PA1)
- [x] **Revised SDP v2.0 & Vision Document v2.0 (PA2)**
- [x] **Use Case Model & 12 Detailed Use Case Specifications (PA2)**
- [x] **Interactive UI Prototyping & Flow Diagrams (PA2)**
- [x] **Technical Spikes: OCR Evaluation, Mini App Auth, VietQR, & E-Wallet Research (PA2)**
- [x] **Weekly Reports 03 & 04 (PA2)**
- [x] **System Context, Component Diagram, DB Schema/ERD, UI Design, & Use Case Spec v2.0 (PA3)**
- [x] **Weekly Reports 05 & 06 (PA3)**
- [x] Construction Phase — UC01 and UC05 working software, [v0.2.0](https://github.com/AmnO-O/TroMateProject/releases/tag/v0.2.0) (Sprint 4 / PA4)
- [x] Transition Phase — Final Release & Acceptance, [v1.0.0](https://github.com/AmnO-O/TroMateProject/releases/tag/v1.0.0) (Sprint 5 / PA5)

---

## Team

**Group 06 — Elements of Software Engineering (24A01)**

| Student ID | Name | GitHub Handle | Primary Role |
|:---:|:---|:---:|:---|
| `24125008` | Nguyễn Gia Hào | [@hafonium](https://github.com/hafonium) | **Technical Lead** (Architecture, ledger, debt engine) |
| `24125010` | Cao Quảng Hưng | [@caoquanghung](https://github.com/caoquanghung) | **QA / Tester** (Test plan, test cases, defect reporting) |
| `24125013` | Trịnh Võ Nam Kiệt | [@namkiet](https://github.com/namkiet) | **Scrum Master / Project Lead** (Process, Jira, plans) |
| `24125015` | Phạm Hữu Nam | [@AmnO-O](https://github.com/AmnO-O) | **UI/UX Designer** (User flows, wireframes, design system) |
| `24125020` | Huỳnh Chí Tôn | [@hikito-otikih](https://github.com/hikito-otikih) | **Product Owner / Business Analyst** (Requirements, user stories) |

---

*Faculty of Information Technology — Advanced Program in Computer Science (APCS)*  
*University of Science, VNU-HCM*
