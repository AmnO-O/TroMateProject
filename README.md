# TroMate — Roommate Expense & Rent Reconciliation Bot

[![Status](https://img.shields.io/badge/Status-Construction%20Phase%20(Sprint%204%20%2F%20PA4)-blue.svg)](#status)
![Course](https://img.shields.io/badge/Course-CS300%20(24A01)-green.svg)
[![Group](https://img.shields.io/badge/Group-06-orange.svg)](#team)
[![Platform](https://img.shields.io/badge/Platform-Telegram%20Mini%20App-2CA5E0.svg)](#platform-and-services)

> **The dorm's automatic "chief accountant"** — living right inside your group chat, eliminating the friction of tracking shared money, parsing rent bills, and settling debts.

Practical assignments for **Elements of Software Engineering** (24A01) — Advanced Program in Computer Science (APCS), Faculty of Information Technology, University of Science, VNU-HCM.

---

## Quick Links

- **GitHub Repository:** [AmnO-O/TroMateProject](https://github.com/AmnO-O/TroMateProject)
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
- `BOT_LIBRARY`: Keep default `aiogram` (required for `/new` and UC01/UC05 flows).
- `AUTO_SET_WEBHOOK`: Set `true` to auto-register the webhook with Telegram on startup.
- `GEMINI_API_KEY` *(optional)*: Google AI Studio API key for `gemini-3.5-flash-lite`. If blank, falls back to the built-in regex VND parser.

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
> The application automatically registers the webhook with Telegram. Check webhook status anytime:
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
3. **Confirm / Reject (UC05)**: Roommates tap `[✓ Đồng ý]` or `[✕ Từ chối]` with a reason. Expenses auto-commit after the review window expires.
4. **/balance** (in group): View live debt balances and simplified debt settlement transfers. Tap `🔄 Làm mới` to update.
5. **/app**: Open the embedded Mini App to inspect room transactions and VietQR payment codes.

#### Run Automated Tests
```bash
uv run --extra all pytest -v
uv run --all-extras --group system python -m tests.unit   # unit tests with coverage report
uv run ruff check .
```

---

## Overview

TroMate lives directly inside your roommate group chat (Telegram Bot + Mini App) and handles all the shared bookkeeping nobody wants to do manually:

- **Natural-Language Chat Logging:** Turn everyday messages like *"mua nước 50k chia 3"* instantly into structured ledger entries.
- **OCR Rent Bill Parsing:** Extract base rent, electricity/water meter readings, and surcharges from photo invoices (written or printed).
- **Debt Simplification:** Automatically minimize circular debts so members settle with the fewest possible transfers.
- **One-Tap VietQR Settlement:** Generate exact-amount VietQR codes for instant transfers. *Scan ≠ Paid*: treasurer verifies receipt before clearing debt.

---

## Key Features

| Feature | Description |
|---|---|
| **Natural-Language Parsing** | Turns chat text (and text + photo context) into an expense — amount, payer, beneficiaries and description — defaulting to an equal split. |
| **Rent Bill OCR & Meter Scanner** | Reads the rent invoice (base rent, electricity/water readings, surcharges) and cross-checks the hallway meters against it. |
| **Usage Anomaly Detector** | Flags consumption spikes against a 3-month baseline (possible leaks or faults). |
| **Debt Simplification** | Solves minimum cash flow on the member graph to cancel circular debts and minimize transfers. |
| **VietQR Settlement** | EMVCo/NAPAS QR pre-filled with the exact amount and memo; the payee taps *Confirm Received*. |
| **Polite Automated Reminders** | Scheduled notifications for unsettled balances with direct VietQR quick-action buttons. |
| **Monthly Report** | End-of-month infographics: electricity/water, shared meals, average per person and trends. |
| **Confirmation State Machine** | Expenses start `PENDING` with Agree / Reject / Edit, auto-commit after 5 minutes (opt-out), and freeze on rejection. |
| **Mini App / Personal Ledger** | Personal ledger, balance sheets, room overview, filterable history log, and group settings. |

---

## How It Works

```mermaid
flowchart LR
    A["Member / Treasurer"] -->|"message or bill photo"| B["TroMate Bot<br/>(NLP + OCR)"]
    B --> C[("Group Ledger")]
    C --> D["Debt Simplification"]
    D --> E["VietQR"]
    E --> F["Bank App"]
    F -->|"transfer"| G["Treasurer confirms receipt"]
    G --> C
```

### Primary User Journeys

1. **Daily Expense:** Message in chat (`/new`) → bot parses → `PENDING` expense broadcast with *Agree / Reject / Edit* → auto-commits after 5 minutes → group ledger.
2. **Monthly Rent Bill:** Bill photo → OCR extraction → human review/approval → offset advances → minimize debts → per-member VietQR → treasurer confirms receipt.
3. **Debt Settlement:** Settle balance → generate dynamic VietQR → transfer via mobile banking app → debtor self-reports → recipient confirms.

Detailed user flows and interactive screens are documented in [`pa/PA2-Group06/ui-prototyping/UI_PROTOTYPING.md`](pa/PA2-Group06/ui-prototyping/UI_PROTOTYPING.md).

---

## Platform and Services

TroMate is designed as a **zero-install, mobile-first** application utilizing free-tier infrastructure.

| Component / Service | Technology | Details / Access |
|---|---|---|
| **User Interface** | Telegram Bot API + Mini App (TMA) | Chat bot interface and embedded Web App shell built with React / Tailwind CSS |
| **Payment Gateway** | VietQR (NAPAS 247) | Dynamic QR code generation with pre-filled amount and structured transfer syntax |
| **Backend & Database** | Python / FastAPI, Redis, PostgreSQL | Webhook adapters, state machine, group locks, and ledger storage |
| **Vision & OCR** | Google Cloud Vision / Tesseract | Bill invoice text extraction and meter scanning |

---

## Project Layout

```text
TroMateProject/
├── docs/                             # Living project documentation library
│   ├── analysis-and-design/          # UI design system, technical spikes, use case diagrams
│   ├── management/                   # SDP, MVP plan, weekly reports
│   ├── requirements/                 # Living Vision document
│   └── test/                         # Test plans & cases (planned)
├── pa/                               # Graded course practical assignments
│   ├── PA0/                          # Project proposal, tool index & group setup
│   ├── PA1-Group06/                  # PA1 submission package (frozen)
│   ├── PA2-Group06/                  # PA2 submission package (frozen)
│   └── PA3-Group06/                  # PA3 submission package (frozen)
│       ├── component-diagram/        # component-diagram.pdf
│       ├── db-design/                # database-schema-erd.md
│       ├── project-execution-and-tracking/
│       ├── system-context/           # system-context-description.docx
│       ├── ui-design/                # UI Design.docx
│       ├── use-case-specification/   # usecase-specification-v2.0.docx
│       └── weekly-reports/           # weekly-report-05.docx & weekly-report-06.docx
├── src/                              # Application source code
│   ├── backend/                      # FastAPI Mini App backend and bot skeleton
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
| **Weekly Reports (Week 1 – 6)** | [`docs/management/weekly-reports/`](docs/management/weekly-reports/) |
| **Documentation Library Index** | [`docs/README.md`](docs/README.md) |

---

## Status

**Current Phase:** `Construction Phase (Sprint 4 / PA4 In Progress)`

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
- [ ] Construction Phase — Development & Beta Pilot (Sprint 4 / PA4)
- [ ] Transition Phase — Final Release & Acceptance (Sprint 5 / PA5)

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
