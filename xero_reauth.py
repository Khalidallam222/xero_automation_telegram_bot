#!/usr/bin/env python3
"""
Xero Custom Connection - Token Manager
Uses client_credentials flow. No browser needed.
"""
import requests
import json
import base64
from datetime import datetime

from config import (
    XERO_CLIENT_ID     as CLIENT_ID,
    XERO_CLIENT_SECRET as CLIENT_SECRET,
    XERO_TOKEN_URL     as TOKEN_URL,
    XERO_TOKEN_FILE    as TOKEN_FILE,
    XERO_SCOPES        as SCOPES,
)


def get_token() -> bool:
    credentials = base64.b64encode(f"{CLIENT_ID}:{CLIENT_SECRET}".encode()).decode()

    response = requests.post(
        TOKEN_URL,
        headers={
            "Authorization": f"Basic {credentials}",
            "Content-Type": "application/x-www-form-urlencoded",
        },
        data={
            "grant_type": "client_credentials",
            "scope": SCOPES,
        },
    )

    if response.status_code != 200:
        print(f"❌ Token request failed: {response.status_code} - {response.text}")
        return False

    token_data = response.json()
    access_token = token_data["access_token"]

    # Get tenant ID
    connections = requests.get(
        "https://api.xero.com/connections",
        headers={"Authorization": f"Bearer {access_token}"},
    ).json()

    tenant_id = connections[0]["tenantId"] if connections else None

    tokens = {
        "access_token":  access_token,
        "refresh_token": None,   # not used in client_credentials
        "tenant_id":     tenant_id,
        "saved_at":      datetime.now().isoformat(),
        "expires_in":    token_data.get("expires_in", 1800),
    }

    with open(TOKEN_FILE, "w") as f:
        json.dump(tokens, f, indent=2)

    print(f"✅ Token saved — expires in {token_data.get('expires_in', 1800)}s")
    print(f"✅ Tenant ID: {tenant_id}")
    return True


if __name__ == "__main__":
    get_token()