#!/usr/bin/env python3
"""
credentials.py — Backward-compatibility shim.

All secrets are now stored in `.env` and loaded through `config.py`.
This file re-exports them so any code that imports from `credentials`
continues to work without changes.

⚠️  Add credentials.py to .gitignore so it is never committed.
    The real source of truth is .env (also in .gitignore).
"""
from config import (
    XERO_EMAIL,
    XERO_PASSWORD,
    TELEGRAM_BOT_TOKEN,
    TELEGRAM_ALLOWED_USER_ID as ALLOWED_USER_ID,
)