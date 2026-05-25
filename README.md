# ⚙️ Xero Automation Bot

<div align="center">

![Python](https://img.shields.io/badge/Python-3.10+-3776AB?style=for-the-badge&logo=python&logoColor=white)
![Selenium](https://img.shields.io/badge/Selenium-4.x-43B02A?style=for-the-badge&logo=selenium&logoColor=white)
![Telegram](https://img.shields.io/badge/Telegram-Bot-26A5E4?style=for-the-badge&logo=telegram&logoColor=white)
![Xero](https://img.shields.io/badge/Xero-API-13B5EA?style=for-the-badge&logo=xero&logoColor=white)
![Status](https://img.shields.io/badge/Status-Production-brightgreen?style=for-the-badge)

**A production-ready automation bot that replaces hours of manual Xero data work with a single Telegram command.**

[▶ Watch Demo](https://youtu.be/YVJO9szzQ5I?si=wqt-3ilzlVfg96XJ) · [Report Bug](../../issues) · [Request Feature](../../issues)

</div>

---

## 📌 The Problem

The client managed accounts payable and receivable in Xero but needed detailed
line-item data that Xero's native exports couldn't provide — including tracking
categories, project tags, audit history, and full payment breakdowns.

Their team spent **3–4 hours every day** manually opening hundreds of invoices
and bills one by one, copy-pasting data into spreadsheets.

The Xero API only returns summary-level data. The full detail — line items,
tracking categories, project assignments, per-payment records — only exists
inside the Xero UI. No off-the-shelf solution could extract it.

---

## ✅ The Solution

A fully automated pipeline controlled via Telegram:

1. A single command triggers the entire workflow
2. The bot authenticates with Xero using OAuth2 (no browser, no manual login)
3. It pulls all invoice and bill IDs from the API
4. Selenium opens each record in the Xero UI and extracts the full detail
5. An ETL pipeline normalizes the raw data into three relational tables
6. A formatted Excel file is saved — ready for Power BI or pivot tables
7. A watchdog script keeps the bot alive 24/7 with auto-restart on crash
8. Subsequent runs are incremental — only re-scrape records modified since last run

---

## 🎬 Demo

[![Demo Video](https://img.shields.io/badge/▶%20Watch%20Demo-YouTube-FF0000?style=for-the-badge&logo=youtube)](https://youtu.be/YVJO9szzQ5I?si=wqt-3ilzlVfg96XJ)

The demo shows:
- Sending a Telegram command to trigger a full run
- The bot scraping invoices in real time
- The final Excel output with Summary, LineItems, and History tabs

---

## 🏗️ Architecture

![System Diagram](docs/architecture.png)

```
┌─────────────────────────────────────────────────────────────┐
│                     TRIGGER LAYER                           │
│   Telegram Command ──▶ telegram_bot.py                      │
│   Manual CLI       ──▶ main.py                              │
└─────────────────────────┬───────────────────────────────────┘
                          │
┌─────────────────────────▼───────────────────────────────────┐
│                     AUTH LAYER                              │
│   xero_reauth.py          ← OAuth2 client_credentials       │
│   xero_token_manager.py   ← Auto-refresh + rate limiting    │
└─────────────────────────┬───────────────────────────────────┘
                          │
┌─────────────────────────▼───────────────────────────────────┐
│                  COLLECTION LAYER                           │
│   collect_from_xero.py                                      │
│   ├── Xero API → fetch all invoice IDs  ──▶ accrec_ids.txt  │
│   └── Xero API → fetch all bill IDs    ──▶ accpay_ids.txt   │
└──────────────┬──────────────────────────┬───────────────────┘
               │                          │
┌──────────────▼──────────┐  ┌────────────▼────────────────┐
│     SCRAPING LAYER      │  │      SCRAPING LAYER         │
│  xero_accrec_sales_     │  │  xero_accpay_bills_         │
│  scrapper.py            │  │  scrapper.py                │
│                         │  │                             │
│  Selenium: open each    │  │  Selenium: open each bill   │
│  invoice in Xero UI     │  │  in Xero UI                 │
│  → extract full detail  │  │  → extract full detail      │
│  → crash recovery       │  │  → project enrichment       │
└──────────────┬──────────┘  └────────────┬────────────────┘
               │                          │
┌──────────────▼──────────────────────────▼───────────────────┐
│                      ETL LAYER                              │
│   xero_pipeline_base.py   ← Shared: history fetch + Excel  │
│   Invoices_full_pipeline.py                                 │
│   Bills_full_pipeline.py                                    │
│                                                             │
│   Steps:                                                    │
│   1. Load scraped Excel + expand line items                 │
│   2. Split into Summary + LineItems relational tables       │
│   3. Fetch audit history from Xero API per record          │
│   4. Save 3-tab Excel with formatted dates                  │
└──────────────┬──────────────────────────┬───────────────────┘
               │                          │
               ▼                          ▼
  xero_invoices_final.xlsx    xero_bills_final.xlsx
  ├── Sheet: Summary          ├── Sheet: Summary
  ├── Sheet: LineItems        ├── Sheet: LineItems
  └── Sheet: History          └── Sheet: History
```

---

## 📁 File Structure

```
xero-bot/
├── docs/
│   └── architecture.png   ← your diagram here
├── config.py                       # Centralized config — loads all vars from .env
├── credentials.py                  # Backward-compat shim → re-exports from config
├── .env.example                    # Template — copy to .env and fill in secrets
│
├── xero_reauth.py                  # OAuth2 token via client_credentials (no browser)
├── xero_token_manager.py           # Token lifecycle: auto-refresh, rate limiting, retries
│
├── collect_from_xero.py            # Xero API: fetch invoice & bill IDs → txt files
│
├── xero_accrec_sales_scrapper.py   # Selenium: scrape full invoice detail from Xero UI
├── xero_accpay_bills_scrapper.py   # Selenium: scrape full bill detail from Xero UI
│
├── xero_pipeline_base.py           # Shared ETL base: history fetch, date parse, Excel write
├── Invoices_full_pipeline.py       # Invoice ETL: normalize → relational tables → Excel
├── Bills_full_pipeline.py          # Bills ETL: normalize → enrich projects → Excel
│
├── telegram_bot.py                 # Telegram bot: receive commands, run full pipeline
├── main.py                         # CLI menu: run any step manually
├── run_forever.bat                 # Windows watchdog: auto-restart on crash (5s)
│
├── requirements.txt
└── .gitignore
```

---

## 🔧 Component Breakdown

### `config.py` — Centralized Configuration
Loads all secrets from `.env` via `python-dotenv`. Any missing required variable
causes an immediate exit with a clear error message. No credentials are ever
hardcoded. All other modules import from here.

### `xero_reauth.py` — Authentication
Uses Xero's **OAuth2 Custom Connection** (client_credentials grant) to obtain
an access token. No browser, no redirect URI, no Selenium — just a direct
POST to the token endpoint. Token is saved to `xero_tokens.json`.

### `xero_token_manager.py` — Token Lifecycle
- Loads saved tokens on startup
- Checks expiry proactively (refreshes after 50 min, token lasts 30 min)
- Calls `xero_reauth.get_token()` to refresh (single source of truth)
- Handles HTTP 401 (expired), 429 (rate limited) with exponential backoff + jitter
- All API requests go through `make_authenticated_request()`

### `collect_from_xero.py` — ID Collection
Paginates through the Xero Accounting API to collect all invoice and bill IDs.
Saves two files per type:
- `accrec_ids.txt` — all IDs ever
- `accrec_ids_to_scrape.txt` — only IDs modified since last run (incremental)

Timestamps are saved after each successful run so subsequent runs are incremental.

### `xero_accrec_sales_scrapper.py` — Invoice Scraper
Uses Selenium to open each invoice URL in the Xero UI and extract:
- Invoice header (number, dates, contact, status, tax mode)
- Line items (item code, description, quantity, price, discount, account, tax, tracking categories, project)
- Financial summary (subtotal, tax, total, amount due, payments)

Includes proactive browser health checks before each navigation, automatic
crash detection, and browser restart with re-authentication. Handles up to
100 crashes per run. Saves progress to Excel every N invoices so nothing is
lost on interruption.

### `xero_accpay_bills_scrapper.py` — Bills Scraper
Same as above for Accounts Payable bills, with additional project enrichment:
- Extracts project names from description text patterns (`UNDER PROJECT`, `BILLABLE EXPENSE FOR`)
- Propagates common project name to all line items in the same bill

### `xero_pipeline_base.py` — Shared ETL Base
Eliminates duplication between invoice and bills pipelines:
- `step3_fetch_histories()` — fetches audit history for every record from the API
- `_parse_history_entry()` — converts UTC timestamps to UTC+10 naive datetimes for Excel
- `_apply_excel_formatting()` — auto-column widths, date formats (`d mmm yyyy h:mm am/pm`)

### `Invoices_full_pipeline.py` + `Bills_full_pipeline.py` — ETL Pipelines
Each pipeline runs three steps:
1. Load scraped Excel → parse line items JSON → explode into rows
2. Split into Summary table (1 row/invoice) and LineItems table (1 row/line item)
3. Fetch audit history from API for every ID → History table
4. Save 3-tab Excel with proper date formatting

### `telegram_bot.py` — Bot Interface
Receives commands, validates the allowed user ID, and orchestrates the full
pipeline. Sends live progress updates back to Telegram during the run.

### `main.py` — CLI Interface
Menu-driven interface to run any step manually:
```
1. Configure credentials    5. Scrape invoices
2. Authenticate             6. Scrape bills
3. Test connection          7. Run invoice pipeline
4. Collect IDs              8. Run bills pipeline
```

### `run_forever.bat` — Watchdog
Windows batch script that wraps `telegram_bot.py` in a loop. If the bot
crashes for any reason, it restarts within 5 seconds automatically.

---

## 📊 Output Structure

Each output Excel file has three sheets:

### Sheet 1: Summary
One row per invoice/bill.

| Column | Description |
|--------|-------------|
| InvoiceID / BillID | Unique identifier (link key) |
| InvoiceNumber / BillNumber | Human-readable reference |
| IssueDate / BillDate | Date issued (Excel date object, sortable) |
| DueDate | Payment due date |
| ContactName / SupplierName | Customer or supplier |
| InvoiceStatus / BillStatus | PAID, AUTHORISED, DRAFT, etc. |
| Subtotal, TotalTax, Total | Financial totals |
| AmountDue | Outstanding balance |
| Payments | Formatted payment records with dates and amounts |

### Sheet 2: LineItems
One row per line item, linked to Summary by ID.

| Column | Description |
|--------|-------------|
| InvoiceID / BillID | Foreign key to Summary |
| Description | Line item description |
| Quantity, Price | Quantity and unit price |
| Account | Chart of accounts code |
| TaxRate, TaxAmount | Tax details |
| MyInvoisClassification | e-Invoice classification tracking |
| ProjectType, Project | Project assignment |
| LineAmount | Total for this line |

### Sheet 3: History
One row per audit event, linked to Summary by ID.

| Column | Description |
|--------|-------------|
| InvoiceID / BillID | Foreign key to Summary |
| Activity | Event type (Created, Approved, Emailed, etc.) |
| Description | Full event description |
| User | Xero user who performed the action |
| Date | Timestamp in UTC+10 (Excel datetime, sortable) |

---

## 🚀 Setup

### Prerequisites
- Python 3.10+
- Google Chrome installed
- A Xero account with Custom Connection access

### 1. Clone the repo

```bash
git clone https://github.com/khalidallam222/xero_automation_telegram_bot.git
cd xero_automation_telegram_bot
```

### 2. Install dependencies

```bash
pip install -r requirements.txt
```

### 3. Configure environment

```bash
cp .env.example .env
```

Open `.env` and fill in your credentials:

```env
XERO_CLIENT_ID=your_client_id
XERO_CLIENT_SECRET=your_client_secret
XERO_EMAIL=your_xero_email@example.com
XERO_PASSWORD=your_xero_password
TELEGRAM_BOT_TOKEN=your_bot_token
TELEGRAM_ALLOWED_USER_ID=your_telegram_user_id
```

### 4. Set up Xero Custom Connection

1. Go to [developer.xero.com](https://developer.xero.com) → **New App** → **Custom Connection**
2. Select the required API scopes (see `config.py` for the full list)
3. Set the authorizing user to yourself
4. Click the authorization link in the email you receive
5. Select your Xero organization and grant access
6. Copy the **Client ID** and **Client Secret** into `.env`

### 5. Get initial token

```bash
python xero_reauth.py
```

### 6. Test the connection

```bash
python xero_token_manager.py
```

Expected output:
```
✅ Accounting API: 68 invoices found
🎉 Core API connection successful!
```

### 7. Run

**Via CLI menu:**
```bash
python main.py
```

**Via Telegram bot:**
```bash
python telegram_bot.py
# On Linux with no display:
xvfb-run python telegram_bot.py
```

**Via watchdog (Windows, keeps running 24/7):**
```bash
run_forever.bat
```

---

## ⚡ Typical Run

```
Telegram: /run_all

[Bot] ✅ Starting full pipeline...
[Bot] 📥 Collecting IDs...  27 invoices, 41 bills found
[Bot] 🔍 Scraping invoices... [1/27] INV-001 ✓ ...
[Bot] 🔍 Scraping bills...   [1/41] BILL-001 ✓ ...
[Bot] ⚙️  Running pipelines...
[Bot] 💾 xero_invoices_final.xlsx saved (3 tabs, 27 invoices, 89 line items)
[Bot] 💾 xero_bills_final.xlsx saved (3 tabs, 41 bills, 134 line items)
[Bot] ✅ Done in 14m 32s
```

---

## 🛡️ Security

- All secrets stored in `.env` — never committed to git
- `.env`, `xero_tokens.json`, and `chrome_profile/` are in `.gitignore`
- Telegram bot validates `ALLOWED_USER_ID` before executing any command
- Xero Custom Connection uses OAuth2 client credentials — no password stored for API access
- Selenium login credentials are only used for UI scraping, stored separately in `.env`

---

## 📦 Requirements

```
selenium
webdriver-manager
python-telegram-bot
requests
pandas
openpyxl
python-dotenv
```

---

## 📄 License

MIT License — free to use, modify, and distribute.

---

<div align="center">
Built with Python · Selenium · Xero API · Telegram Bot API
</div>
