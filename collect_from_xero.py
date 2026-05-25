#!/usr/bin/env python3
# Compact Xero invoice fetcher -> writes invoice IDs to text files
import os
import time
import json
import re
from datetime import datetime, timezone
from typing import List, Dict, Any, Optional
from xero_token_manager import XeroTokenManager

# Constants for separate tracking files
SALES_LAST_RUN_FILE = 'invoices_last_run_date.txt'
BILLS_LAST_RUN_FILE = 'bills_last_run_date.txt'


def _safe_resp_json(resp: object) -> Dict[str, Any]:
    try:
        if hasattr(resp, 'json'):
            return resp.json() or {}
    except Exception:
        pass
    try:
        text = getattr(resp, 'text', None)
        if text:
            return json.loads(text)
    except Exception:
        pass
    return {}


def make_request_with_retry(manager: XeroTokenManager, url: str, method: str = "GET", max_retries: int = 6) -> Optional[
    object]:
    attempt = 0
    while attempt < max_retries:
        resp = manager.make_authenticated_request(url, method=method)

        # Network failure (None response)
        if resp is None:
            time.sleep(min(60, 2 ** attempt))
            attempt += 1
            continue

        status = getattr(resp, 'status_code', None)

        # Rate Limit Hit (429)
        if status == 429:
            h = getattr(resp, 'headers', {}) or {}
            ra = h.get('Retry-After') or h.get('retry-after')
            x_reset = h.get('X-RateLimit-Reset') or h.get('x-ratelimit-reset')
            wait = None

            if ra:
                try:
                    wait = int(float(ra))
                except Exception:
                    wait = None

            if wait is None and x_reset:
                try:
                    reset_ts = int(x_reset)
                    wait = max(1, reset_ts - int(time.time()))
                except Exception:
                    wait = None

            if wait is None:
                wait = min(60, 5 * (attempt + 1))

            print(f"429 received. Waiting {wait}s (attempt {attempt + 1}/{max_retries})")
            time.sleep(wait)
            attempt += 1
            continue

        # Server Error (5xx)
        if status is not None and 500 <= status < 600:
            print(f"Server error {status}. Retrying...")
            time.sleep(min(60, 2 ** attempt))
            attempt += 1
            continue

        return resp

    print(f"Exhausted retries for {url}")
    return None


def get_last_run_date(file_path: str) -> Optional[str]:
    """Read the last run date from a specific file."""
    if os.path.exists(file_path):
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                return f.read().strip()
        except Exception as e:
            print(f"Error reading last run date from {file_path}: {e}")
    return None


def paged_invoice_data(manager: XeroTokenManager, where_clause: str) -> List[Dict[str, Any]]:
    """Fetch invoice data including InvoiceID and UpdatedDateUTC."""
    base = f"{manager.base_url}/api.xro/2.0/Invoices"
    out: List[Dict[str, Any]] = []
    page = 1

    while True:
        url = f"{base}?where={where_clause}&page={page}"
        resp = make_request_with_retry(manager, url)

        if not resp or getattr(resp, 'status_code', None) != 200:
            if resp is not None:
                print(
                    f"Failed fetch page {page} (status={getattr(resp, 'status_code', None)}) for where={where_clause}")
            break

        data = _safe_resp_json(resp)
        invoices = data.get('Invoices', []) or []

        if not invoices:
            break

        # Extract InvoiceID and UpdatedDateUTC
        for inv in invoices:
            invoice_id = inv.get('InvoiceID')
            updated_date = inv.get('UpdatedDateUTC')
            if invoice_id:
                out.append({
                    'InvoiceID': invoice_id,
                    'UpdatedDateUTC': updated_date
                })

        page += 1
        # Safety limit to prevent infinite loops
        if page > 1000:
            print("⚠️ Page limit (1000) reached. Stopping fetch.")
            break

    return out


def filter_by_date(invoices: List[Dict[str, Any]], cutoff_date: str) -> List[str]:
    """Filter invoices modified after cutoff_date and return IDs."""
    try:
        # Parse stored format: 2023-10-25T14:30:00
        cutoff_dt = datetime.strptime(cutoff_date, '%Y-%m-%dT%H:%M:%S').replace(tzinfo=timezone.utc)
    except Exception as e:
        print(f"Error parsing cutoff date: {e}. Using all invoices.")
        return [inv['InvoiceID'] for inv in invoices]

    filtered_ids = []

    # Regex for Xero date format: /Date(1519721400000+0000)/
    date_pattern = re.compile(r'\/Date\((-?\d+)([+-]\d+)?\)\/')

    for inv in invoices:
        updated_str = inv.get('UpdatedDateUTC')
        if not updated_str:
            continue

        try:
            match = date_pattern.search(updated_str)
            if match:
                timestamp_ms = int(match.group(1))
                # Create UTC datetime from timestamp
                updated_dt = datetime.fromtimestamp(timestamp_ms / 1000.0, tz=timezone.utc)

                if updated_dt > cutoff_dt:
                    filtered_ids.append(inv['InvoiceID'])
        except Exception:
            continue

    return filtered_ids


def save_ids_to_file(invoice_ids: List[str], out_dir: str, filename: str) -> str:
    """Save invoice IDs to a text file, one ID per line."""
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, filename)

    with open(path, 'w', encoding='utf-8') as f:
        for invoice_id in invoice_ids:
            f.write(f"{invoice_id}\n")

    return path


def collect_sales_ids(manager: XeroTokenManager, last_run_date: Optional[str]) -> None:
    """Fetch ACCREC (Sales) invoice IDs and save to files."""
    print('Fetching ACCREC (Sales) invoice data...')
    accrec_data = paged_invoice_data(manager, 'Type=="ACCREC"')
    print(f' ACCREC invoices fetched: {len(accrec_data)}')

    # Save ALL invoices
    all_ids = [inv['InvoiceID'] for inv in accrec_data]
    path_all = save_ids_to_file(all_ids, out_dir='accrec-sales', filename='accrec_ids.txt')
    print(f'✓ ACCREC all IDs saved to: {path_all} ({len(all_ids)} invoices)')

    # Save UPDATED invoices (if last run exists)
    if last_run_date:
        print(f'\nFiltering Sales modified after: {last_run_date}')
        updated_ids = filter_by_date(accrec_data, last_run_date)
        path_updated = save_ids_to_file(updated_ids, out_dir='accrec-sales',
                                        filename='accrec_ids_to_scrape.txt')
        print(f'✓ ACCREC updated IDs saved to: {path_updated} ({len(updated_ids)} invoices)')
    else:
        print('\nNo previous Sales run detected - only "all" file created.')


def collect_bills_ids(manager: XeroTokenManager, last_run_date: Optional[str]) -> None:
    """Fetch ACCPAY (Bills) invoice IDs and save to files."""
    print('Fetching ACCPAY (Bills) invoice data...')
    accpay_data = paged_invoice_data(manager, 'Type=="ACCPAY"')
    print(f' ACCPAY invoices fetched: {len(accpay_data)}')

    # Save ALL bills
    all_ids = [inv['InvoiceID'] for inv in accpay_data]
    path_all = save_ids_to_file(all_ids, out_dir='accpay-bills', filename='accpay_ids.txt')
    print(f'✓ ACCPAY all IDs saved to: {path_all} ({len(all_ids)} invoices)')

    # Save UPDATED bills (if last run exists)
    if last_run_date:
        print(f'\nFiltering Bills modified after: {last_run_date}')
        updated_ids = filter_by_date(accpay_data, last_run_date)
        path_updated = save_ids_to_file(updated_ids, out_dir='accpay-bills',
                                        filename='accpay_ids_to_scrape.txt')
        print(f'✓ ACCPAY updated IDs saved to: {path_updated} ({len(updated_ids)} invoices)')
    else:
        print('\nNo previous Bills run detected - only "all" file created.')


def main():
    manager = XeroTokenManager()
    if not manager.get_valid_token():
        print('❌ Unable to obtain a valid token. Aborting.')
        return

    print('\n=== Collecting IDs (Manual Run) ===')

    # Sales
    last_run_sales = get_last_run_date(SALES_LAST_RUN_FILE)
    if last_run_sales:
        print(f'\nFound Sales last run: {last_run_sales}')
    collect_sales_ids(manager, last_run_sales)

    # Bills
    last_run_bills = get_last_run_date(BILLS_LAST_RUN_FILE)
    if last_run_bills:
        print(f'\nFound Bills last run: {last_run_bills}')
    collect_bills_ids(manager, last_run_bills)

    # Save timestamp AFTER successful collection
    # Use timezone-aware UTC time
    current_run_time = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S')
    try:
        with open(SALES_LAST_RUN_FILE, 'w', encoding='utf-8') as f:
            f.write(current_run_time)
        with open(BILLS_LAST_RUN_FILE, 'w', encoding='utf-8') as f:
            f.write(current_run_time)
        print(f'\n✓ Both timestamps updated to: {current_run_time}')
    except Exception as e:
        print(f"Error saving timestamps: {e}")

    print('\nCollection complete.')


if __name__ == '__main__':
    main()