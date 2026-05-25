#!/usr/bin/env python3
"""
xero_pipeline_base.py — Shared base class for XeroInvoicePipeline and XeroBillsPipeline.
Eliminates duplicated history-fetching, date-parsing, and Excel-writing logic.
"""
import time
import logging
import pandas as pd
from datetime import datetime, timezone, timedelta
from typing import List, Dict, Any
from xero_token_manager import XeroTokenManager

logger = logging.getLogger(__name__)


class XeroBasePipeline:
    """Shared logic for Xero Invoice and Bills pipelines."""

    # Subclasses set these to the correct ID field name
    ID_FIELD: str = "InvoiceID"

    def __init__(self, scraped_excel_path: str, ids_file: str):
        self.scraped_excel_path = scraped_excel_path
        self.ids_file = ids_file
        self.manager = XeroTokenManager()

    # ── History fetching ───────────────────────────────────────────────────────

    def step3_fetch_histories(self, record_ids: List[str]) -> pd.DataFrame:
        """Fetch and parse history records for a list of Invoice/Bill IDs."""
        print("\n" + "=" * 80)
        print("STEP 3: Fetching & Parsing History")
        print("=" * 80)

        if not self.manager.get_valid_token():
            print("❌ Unable to obtain valid token")
            return pd.DataFrame()

        history_rows = []
        total = len(record_ids)
        print(f"📊 Processing history for {total} records...")

        for idx, record_id in enumerate(record_ids, 1):
            print(f"  [{idx}/{total}] {record_id[:8]}...", end=" ")
            url = f"{self.manager.base_url}/api.xro/2.0/Invoices/{record_id}/History"
            try:
                response = self.manager.make_authenticated_request(url, method='GET')
                if response and response.status_code == 200:
                    data = response.json()
                    for rec in data.get("HistoryRecords", []):
                        parsed = self._parse_history_entry(rec)
                        parsed[self.ID_FIELD] = record_id
                        history_rows.append(parsed)
                    print("✅")
                else:
                    status = getattr(response, 'status_code', 'N/A')
                    print(f"❌ (status={status})")
            except Exception:
                logger.exception(f"Error fetching history for {record_id}")
                print("❌")

            if idx < total:
                time.sleep(0.3)

        history_df = pd.DataFrame(history_rows)
        print(f"✅ Created History Table: {len(history_df)} events")
        return history_df

    def _parse_history_entry(self, record: Dict[str, Any]) -> Dict[str, Any]:
        """
        Parse a raw API history record.
        Returns a naive datetime (UTC+10) so Excel can sort/filter it.
        """
        date_str = record.get("DateUTCString", "")
        final_date = None
        try:
            clean_date = date_str.replace('Z', '+00:00')
            dt_utc = datetime.fromisoformat(clean_date)
            target_tz = timezone(timedelta(hours=10))
            dt_local = dt_utc.astimezone(target_tz)
            final_date = dt_local.replace(tzinfo=None)  # naive for Excel
        except Exception:
            pass  # final_date stays None

        return {
            'Activity':    record.get("Changes", ""),
            'Description': record.get("Details", ""),
            'User':        record.get("User", ""),
            'Date':        final_date,
        }

    # ── Excel saving ───────────────────────────────────────────────────────────

    def _apply_excel_formatting(
        self,
        writer: pd.ExcelWriter,
        sheet_configs: Dict[str, pd.DataFrame],
    ):
        """
        Apply date formatting and auto-column widths to all sheets.

        sheet_configs: {sheet_name: dataframe_used_to_detect_date_cols}
        """
        timestamp_fmt = 'd mmm yyyy h:mm am/pm'
        date_fmt = 'd mmm yyyy'

        def is_date_col(name: str) -> bool:
            return 'Date' in str(name) or 'Time' in str(name)

        for sheet_name, df_meta in sheet_configs.items():
            worksheet = writer.sheets[sheet_name]

            date_col_indices = set()
            if df_meta is not None and not df_meta.empty:
                for col_idx, col_name in enumerate(df_meta.columns, start=1):
                    if is_date_col(col_name):
                        date_col_indices.add(col_idx)

            for col in worksheet.columns:
                col_idx = col[0].column
                col_letter = col[0].column_letter

                if col_idx in date_col_indices:
                    fmt = timestamp_fmt if sheet_name == 'History' else date_fmt
                    for cell in col[1:]:  # skip header row
                        cell.number_format = fmt

                max_length = max(
                    (len(str(cell.value)) for cell in col if cell.value is not None),
                    default=0,
                )
                worksheet.column_dimensions[col_letter].width = min(max_length + 2, 60)
