#!/usr/bin/env python3
"""
config.py — Centralized configuration loader.

All secrets come from environment variables (loaded from .env via python-dotenv).
No credentials are hardcoded here.

Usage in other modules:
    from config import XERO_CLIENT_ID, XERO_CLIENT_SECRET, TELEGRAM_BOT_TOKEN, ...
"""
import os
import sys
from pathlib import Path

# Load .env file if present (does nothing if already set in environment)
try:
    from dotenv import load_dotenv
    load_dotenv(dotenv_path=Path(__file__).parent / ".env", override=False)
except ImportError:
    print(
        "⚠️  python-dotenv not installed. "
        "Run: pip install python-dotenv\n"
        "    Falling back to OS environment variables only."
    )


def _require(name: str) -> str:
    """Return env var value or exit with a clear error."""
    value = os.getenv(name)
    if not value:
        print(f"❌  Missing required environment variable: {name}")
        print(f"    Add it to your .env file (see .env.example)")
        sys.exit(1)
    return value


def _optional(name: str, default: str = "") -> str:
    """Return env var value or a default (no error)."""
    return os.getenv(name, default)


# ── Xero API (OAuth2 Client Credentials) ──────────────────────────────────────
XERO_CLIENT_ID:     str = _require("XERO_CLIENT_ID")
XERO_CLIENT_SECRET: str = _require("XERO_CLIENT_SECRET")

# ── Xero Web Login (Selenium scraper) ─────────────────────────────────────────
XERO_EMAIL:    str = _require("XERO_EMAIL")
XERO_PASSWORD: str = _require("XERO_PASSWORD")

# ── Telegram Bot ───────────────────────────────────────────────────────────────
TELEGRAM_BOT_TOKEN:      str = _require("TELEGRAM_BOT_TOKEN")
TELEGRAM_ALLOWED_USER_ID: str = _optional("TELEGRAM_ALLOWED_USER_ID")  # empty = allow all

# ── Xero OAuth endpoints (not secret, but centralised here) ───────────────────
XERO_TOKEN_URL   = "https://identity.xero.com/connect/token"
XERO_API_BASE    = "https://api.xero.com"
XERO_TOKEN_FILE  = "xero_tokens.json"
XERO_SCOPES      = (
    "accounting.attachments accounting.attachments.read "
    "accounting.banktransactions accounting.banktransactions.read "
    "accounting.budgets.read accounting.contacts accounting.contacts.read "
    "accounting.invoices.read accounting.invoices "
    "accounting.manualjournals accounting.manualjournals.read "
    "accounting.payments accounting.payments.read "
    "accounting.reports.aged.read accounting.reports.balancesheet.read "
    "accounting.reports.banksummary.read accounting.reports.budgetsummary.read "
    "accounting.reports.executivesummary.read accounting.reports.profitandloss.read "
    "accounting.reports.taxreports.read accounting.reports.tenninetynine.read "
    "accounting.reports.trialbalance.read accounting.settings accounting.settings.read"
)
