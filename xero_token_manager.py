#!/usr/bin/env python3
"""
Xero Token Manager
Handles access token refresh, storage, and authenticated API requests.
"""
import typing
import requests
import json
import os
from datetime import datetime, timedelta, timezone
from typing import Optional, Dict, Any, Mapping
import time
import random
from email.utils import parsedate_to_datetime

from config import XERO_CLIENT_ID, XERO_CLIENT_SECRET, XERO_API_BASE, XERO_TOKEN_FILE
from xero_reauth import get_token


class XeroTokenManager:
    """
    Comprehensive token management for Xero APIs.
    Handles access token refresh, storage, and API requests.
    """

    def __init__(self):
        self.base_url    = XERO_API_BASE
        self.token_file  = XERO_TOKEN_FILE
        self.client_id   = XERO_CLIENT_ID
        self.client_secret = XERO_CLIENT_SECRET

        self.access_token  = None
        self.refresh_token = None
        self.tenant_id     = None

        self.load_tokens()

        # Rate-limiting config
        self.max_rate_retries     = 4
        self.base_backoff_seconds = 2

    # ── Token persistence ──────────────────────────────────────────────────────

    def load_tokens(self) -> bool:
        try:
            if os.path.exists(self.token_file):
                with open(self.token_file, "r") as f:
                    tokens = json.load(f)
                    self.access_token  = tokens.get("access_token")
                    self.refresh_token = tokens.get("refresh_token")
                    self.tenant_id     = tokens.get("tenant_id")
                    print(f"✓ Tokens loaded from {self.token_file}")
                    return True
        except Exception as e:
            print(f"Error loading tokens: {e}")
        return False

    def save_tokens(self) -> bool:
        try:
            tokens = {
                "access_token": self.access_token,
                "tenant_id":    self.tenant_id,
                "saved_at":     datetime.now().isoformat(),
                "expires_at":   (datetime.now() + timedelta(minutes=30)).isoformat(),
                # Note: refresh_token is not used in the client_credentials flow
            }
            with open(self.token_file, "w") as f:
                json.dump(tokens, f, indent=2)
            print(f"✅ Tokens saved to {self.token_file}")
            return True
        except Exception as e:
            print(f"❌ Error saving tokens: {e}")
            return False

    # ── Token validity ─────────────────────────────────────────────────────────

    def is_token_expired(self) -> bool:
        if not self.access_token:
            print("No access token available")
            return True
        try:
            if os.path.exists(self.token_file):
                with open(self.token_file, "r") as f:
                    tokens = json.load(f)
                    saved_at = tokens.get("saved_at")
                    if saved_at:
                        saved_time = datetime.fromisoformat(saved_at)
                        # Refresh proactively after 50 minutes (token lasts 30 min)
                        if (datetime.now() - saved_time).total_seconds() > 3000:
                            print("Access token is expired or about to expire")
                            return True
        except Exception as e:
            print(f"Error checking token expiration: {e}")
            return True
        return False

    def refresh_access_token(self) -> bool:
        print("🔄 Requesting new access token via xero_reauth...")
        if get_token():
            self.load_tokens()
            print(f"✅ Token refreshed: {self.access_token[:20]}...")
            return True
        return False

    def get_valid_token(self) -> Optional[str]:
        if self.is_token_expired():
            if not self.refresh_access_token():
                return None
        return self.access_token

    # ── Rate-limit helpers ─────────────────────────────────────────────────────

    def _get_retry_after_seconds(self, headers: Mapping[str, typing.Any]) -> Optional[int]:
        if not headers:
            return None
        ra = headers.get("Retry-After") or headers.get("retry-after")
        if ra:
            try:
                return int(ra)
            except Exception:
                try:
                    dt = parsedate_to_datetime(ra)
                    now = datetime.now(timezone.utc)
                    dt = dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
                    return max(0, int((dt - now).total_seconds()))
                except Exception:
                    return None
        reset = (
            headers.get("x-rate-limit-reset") or headers.get("X-Rate-Limit-Reset")
            or headers.get("x-ratelimit-reset") or headers.get("X-RateLimit-Reset")
        )
        if reset:
            try:
                val = int(reset)
                now_ts = int(datetime.now(timezone.utc).timestamp())
                return max(0, val - now_ts) if val > now_ts else max(0, val)
            except Exception:
                return None
        return None

    def _log_rate_limit_headers(self, headers: Mapping[str, typing.Any]):
        if not headers:
            return
        limit     = headers.get("x-rate-limit-limit")     or headers.get("X-Rate-Limit-Limit")
        remaining = headers.get("x-rate-limit-remaining") or headers.get("X-Rate-Limit-Remaining")
        reset     = headers.get("x-rate-limit-reset")     or headers.get("X-Rate-Limit-Reset")
        if any((limit, remaining, reset)):
            print("📶 Rate limit headers:")
            if limit:     print(f"   Limit:     {limit}")
            if remaining: print(f"   Remaining: {remaining}")
            if reset:     print(f"   Reset:     {reset}")

    # ── Authenticated requests ─────────────────────────────────────────────────

    def make_authenticated_request(
        self, url: str, method: str = "GET", data: Any = None
    ) -> Optional[requests.Response]:
        token = self.get_valid_token()
        if not token:
            print("❌ No valid token available")
            return None

        headers = {
            "Authorization":  f"Bearer {token}",
            "Accept":         "application/json",
            "Xero-tenant-id": self.tenant_id,
        }

        attempts = 0
        while True:
            try:
                print(f"🌐 {method} {url} (attempt {attempts + 1})")
                method_upper = method.upper()
                if method_upper == "GET":
                    response = requests.get(url, headers=headers)
                elif method_upper == "POST":
                    response = requests.post(url, headers=headers, json=data)
                elif method_upper == "PUT":
                    response = requests.put(url, headers=headers, json=data)
                elif method_upper == "DELETE":
                    response = requests.delete(url, headers=headers)
                else:
                    print(f"❌ Unsupported HTTP method: {method}")
                    return None

                # 401 — refresh token once then retry
                if response.status_code == 401:
                    if attempts == 0:
                        print("🔄 Token expired, attempting refresh...")
                        if self.refresh_access_token():
                            headers["Authorization"] = f"Bearer {self.access_token}"
                            attempts += 1
                            continue
                    print("❌ Still 401 after refresh — likely a scope/permissions issue")
                    return response

                # 429 — rate limited
                if response.status_code == 429:
                    hdrs = dict(response.headers)
                    self._log_rate_limit_headers(hdrs)
                    wait = self._get_retry_after_seconds(hdrs)
                    if wait is None:
                        wait = self.base_backoff_seconds * (2 ** attempts)
                        wait *= 1 + random.random() * 0.25
                    wait = min(int(wait), 300)
                    print(f"⏳ Rate limited. Waiting {wait}s (attempt {attempts + 1}/{self.max_rate_retries})")
                    time.sleep(wait)
                    attempts += 1
                    if attempts > self.max_rate_retries:
                        print("❌ Exhausted rate-limit retries")
                        return response
                    if self.is_token_expired():
                        self.refresh_access_token()
                    headers["Authorization"] = f"Bearer {self.access_token}"
                    continue

                # Other errors
                if response.status_code == 403:
                    print("❌ Insufficient permissions — check API scopes")
                elif response.status_code >= 400:
                    print(f"❌ API error: {response.status_code} - {response.text}")

                return response

            except Exception as e:
                print(f"❌ Request exception: {e}")
                attempts += 1
                if attempts > self.max_rate_retries:
                    print("❌ Exhausted retries after exceptions")
                    return None
                wait = self.base_backoff_seconds * (2 ** (attempts - 1)) * (1 + random.random() * 0.25)
                print(f"⏳ Waiting {wait:.1f}s before retrying")
                time.sleep(wait)

    # ── Diagnostics ────────────────────────────────────────────────────────────

    def test_connection(self) -> bool:
        print("🧪 Testing Xero API connection...")
        resp = self.make_authenticated_request(f"{self.base_url}/api.xro/2.0/Invoices")
        if resp and resp.status_code == 200:
            print(f"✅ Accounting API: {len(resp.json().get('Invoices', []))} invoices found")
        else:
            print("❌ Accounting API: Connection failed")
            return False

        resp = self.make_authenticated_request(f"{self.base_url}/projects.xro/2.0/projects")
        if resp and resp.status_code == 200:
            print(f"✅ Projects API: {len(resp.json().get('items', []))} projects found")
        else:
            print("⚠️  Projects API: Not available (Demo Company may have none — OK)")

        print("🎉 Core API connection successful!")
        return True

    def get_token_info(self) -> Dict[str, Any]:
        info: Dict[str, Any] = {
            "has_access_token":  bool(self.access_token),
            # refresh_token is not used in the client_credentials flow
            "has_tenant_id":     bool(self.tenant_id),
            "access_token_preview":  (self.access_token[:20]  + "...") if self.access_token  else None,
            "tenant_id": self.tenant_id,
        }
        if os.path.exists(self.token_file):
            try:
                with open(self.token_file, "r") as f:
                    tokens = json.load(f)
                    saved_at = tokens.get("saved_at")
                    if saved_at:
                        saved_time = datetime.fromisoformat(saved_at)
                        info["saved_at"]    = saved_time.isoformat()
                        info["age_minutes"] = (datetime.now() - saved_time).seconds / 60
                        info["is_expired"]  = self.is_token_expired()
            except Exception as e:
                info["file_error"] = str(e)
        return info

    def print_token_status(self):
        print("\n" + "=" * 60)
        print("XERO TOKEN STATUS")
        print("=" * 60)
        info = self.get_token_info()
        print(f"📋 Access Token:  {'✅ Available' if info['has_access_token']  else '❌ Missing'}")
        if info["access_token_preview"]:
            print(f"   Preview: {info['access_token_preview']}")
        print(f"📋 Tenant ID:     {'✅ Available' if info['has_tenant_id']     else '❌ Missing'}")
        if info["tenant_id"]:
            print(f"   ID: {info['tenant_id']}")
        if "saved_at" in info:
            print(f"📋 Last Saved: {info['saved_at']}")
            print(f"📋 Age:        {info['age_minutes']:.1f} minutes")
            print(f"📋 Status:     {'⚠️  Expired' if info['is_expired'] else '✅ Valid'}")
        if "file_error" in info:
            print(f"❌ File Error: {info['file_error']}")


def main():
    manager = XeroTokenManager()
    manager.print_token_status()
    if manager.test_connection():
        print("\n🎉 Token management is working correctly!")
    else:
        print("\n❌ Token management issues detected")


if __name__ == "__main__":
    main()