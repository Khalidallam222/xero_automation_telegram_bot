#!/usr/bin/env python3
"""
Unified Xero Invoice Processing Pipeline - Analyst Edition
Outputs a multi-tab Excel file optimized for Data Analysis (Power BI, Tableau, Pivot Tables).
Structure:
  - Tab 1: Summary (One row per invoice)
  - Tab 2: LineItems (One row per line item, linked by InvoiceID)
  - Tab 3: History (One row per audit event, linked by InvoiceID)
"""
import json
import time
import re
import os
import pandas as pd
from datetime import datetime, timezone, timedelta
from typing import List, Dict, Any, Tuple
from xero_token_manager import XeroTokenManager
from xero_pipeline_base import XeroBasePipeline


class XeroInvoicePipeline(XeroBasePipeline):
    """Complete pipeline for processing Xero invoice data into Relational Tables"""

    ID_FIELD = "InvoiceID"

    def __init__(self, scraped_excel_path: str, invoice_ids_file: str):
        super().__init__(scraped_excel_path, invoice_ids_file)

    def step1_load_and_expand_line_items(self) -> pd.DataFrame:
        """Step 1: Load Excel and expand line items (Base Table)"""
        print("\n" + "=" * 80)
        print("STEP 1: Loading and Normalizing Data")
        print("=" * 80)

        if not os.path.exists(self.scraped_excel_path):
            raise FileNotFoundError(f"Source file not found: {self.scraped_excel_path}")

        df = pd.read_excel(self.scraped_excel_path)
        print(f"✅ Loaded {len(df)} invoices from Excel")

        # Safe JSON load function
        def safe_json_load(x):
            try:
                if pd.isna(x) or str(x).strip() == '':
                    return []
                return json.loads(x)
            except:
                return []

        # Convert LineItems JSON strings to actual lists
        df['LineItems'] = df['LineItems'].apply(safe_json_load)

        # Explode line items into separate rows
        df_exploded = df.explode('LineItems').reset_index(drop=True)

        # Normalize the LineItems dictionaries into separate columns
        line_items_normalized = pd.json_normalize(df_exploded['LineItems'])

        # Concatenate invoice data with line item columns
        result_df = pd.concat([
            df_exploded.drop('LineItems', axis=1).reset_index(drop=True),
            line_items_normalized.reset_index(drop=True)
        ], axis=1)

        # Clean Date column
        if 'DueDate' in result_df.columns:
            result_df['DueDate'] = result_df['DueDate'].astype(str).str.replace('date\n', '', regex=False)

        print(f"✅ Normalized to {len(result_df)} total line item rows")
        return result_df

    def step2_create_relational_tables(self, df: pd.DataFrame) -> Tuple[pd.DataFrame, pd.DataFrame]:
        """Step 2: Split huge table into Header (Summary) and Detail (LineItems) tables"""
        print("\n" + "=" * 80)
        print("STEP 2: Splitting into Relational Tables")
        print("=" * 80)

        # --- 1. Define Columns ---
        header_cols = [
            'InvoiceID', 'InvoiceNumber', 'IssueDate', 'DueDate', 'Reference',
            'ContactName', 'ContactAddress', 'BrandingTheme', 'OnlinePayments',
            'InvoiceStatus', 'SentStatus', 'TaxMode', 'Subtotal', 'TotalTax',
            'Total', 'AmountDue', 'Payments'
        ]

        item_cols = [
            'InvoiceID', 'Item', 'Description', 'Quantity', 'Price', 'Discount',
            'Account', 'TaxRate', 'TaxAmount', 'MyInvoisClassification',
            'ProjectType', 'Project', 'LineAmount'
        ]

        # --- 2. Create Headers Table (Summary) ---
        # Select existing columns only
        existing_header_cols = [col for col in header_cols if col in df.columns]
        headers_df = df[existing_header_cols].copy()
        # Drop duplicates to get 1 row per invoice
        headers_df = headers_df.drop_duplicates(subset=['InvoiceID']).reset_index(drop=True)

        # --- 3. Create Line Items Table ---
        existing_item_cols = [col for col in item_cols if col in df.columns]
        items_df = df[existing_item_cols].copy()
        # Clean numeric columns for analysis
        numeric_cols = ['Quantity', 'Price', 'Discount', 'TaxAmount', 'LineAmount']
        for col in numeric_cols:
            if col in items_df.columns:
                items_df[col] = pd.to_numeric(items_df[col], errors='coerce').fillna(0)

        print(f"✅ Created Summary Table: {len(headers_df)} invoices")
        print(f"✅ Created LineItems Table: {len(items_df)} rows")

        return headers_df, items_df

    def step3_fetch_histories(self, invoice_ids: List[str]) -> pd.DataFrame:
        """Delegate to base class — see XeroBasePipeline.step3_fetch_histories."""
        return super().step3_fetch_histories(invoice_ids)

    def save_analyst_report(self, headers_df: pd.DataFrame, items_df: pd.DataFrame, history_df: pd.DataFrame,
                            output_path: str):
        """Save as Multi-Tab Excel for Analysis"""
        print(f"\n💾 Saving Analyst Report to {output_path}...")

        # Convert date columns to naive datetimes for Excel
        for col in ['IssueDate', 'DueDate']:
            if col in headers_df.columns:
                headers_df[col] = pd.to_datetime(headers_df[col], errors='coerce').dt.tz_localize(None)

        # 2. Ensure History Date is Object
        if not history_df.empty and 'Date' in history_df.columns:
            history_df['Date'] = pd.to_datetime(history_df['Date'], errors='coerce')

        with pd.ExcelWriter(output_path, engine='openpyxl') as writer:
            # 1. Line Items First
            items_df.to_excel(writer, sheet_name='LineItems', index=False)

            # Tab 2: Summary
            headers_df.to_excel(writer, sheet_name='Summary', index=False)

            # Tab 3: History
            if not history_df.empty:
                history_df.to_excel(writer, sheet_name='History', index=False)
            else:
                pd.DataFrame({'Info': ['No history fetched']}).to_excel(writer, sheet_name='History', index=False)

            self._apply_excel_formatting(writer, {
                'LineItems': None,
                'Summary':   headers_df,
                'History':   history_df if not history_df.empty else None,
            })

        print(f"✅ Saved successfully! Dates are now sortable.")

    def run(self, output_path: str = None):
        """Run the Analyst Pipeline"""
        if output_path is None:
            output_path = f'xero_invoices_final.xlsx'

        print("\n" + "=" * 80)
        print("XERO INVOICES PIPELINE (ANALYST MODE + SORTABLE DATES)")
        print("=" * 80)

        # 1. Load & Normalize
        full_df = self.step1_load_and_expand_line_items()

        # 2. Relational Split
        headers_df, items_df = self.step2_create_relational_tables(full_df)

        # 3. Fetch History (using IDs from Headers to avoid duplicates)
        unique_ids = headers_df['InvoiceID'].tolist()

        # Load ID file to ensure we process all target IDs
        if os.path.exists(self.ids_file):
            with open(self.ids_file, 'r') as f:
                target_ids = [l.strip() for l in f if l.strip()]
            # Filter unique_ids to only those in the target list (if needed)
            # Or just use the ones we scraped. Let's use the ones in the DF to ensure consistency.

        history_df = self.step3_fetch_histories(unique_ids)

        # 4. Save
        self.save_analyst_report(headers_df, items_df, history_df, output_path)

        print("\n" + "=" * 80)
        print("PIPELINE COMPLETE! 🎉")
        print("=" * 80)
        return headers_df


def main():
    """
    Main entry point - Configure your inputs here
    """

    # ========== CONFIGURE THESE PATHS ==========

    # Path to scraped invoices Excel file
    scraped_excel = 'accrec-sales/accrec_invoices_scraped.xlsx'

    # Path to invoice IDs text file (for history fetching)
    invoice_ids_file = 'accrec-sales/accrec_ids.txt'

    # Optional: Output file path
    output_file = 'xero_invoices_final.xlsx'  # Will auto-generate if None

    # ===========================================

    # Create and run pipeline
    try:
        pipeline = XeroInvoicePipeline(scraped_excel, invoice_ids_file)
        result_df = pipeline.run(output_file)

        # Optional: Display sample
        print("\n📋 Sample Output (first 3 rows with history):")
        print("=" * 80)
        if 'History' in result_df.columns:
            history_rows = result_df[result_df['History'].notna() & (result_df['Activity'] != '')]
            if len(history_rows) > 0:
                for idx in range(min(3, len(history_rows))):
                    sample = history_rows.iloc[idx]
                    print(f"\n--- Row {idx + 1} ---")
                    print(f"Invoice: {sample.get('InvoiceNumber', 'N/A')}")
                    print(f"Activity: {sample['Activity']}")
                    print(f"Date/Time: {sample['Date/Time']}")
                    print(f"User: {sample['User']}")
    except Exception as e:
        print(f"\n❌ Pipeline failed: {e}")
        import traceback
        traceback.print_exc()


if __name__ == "__main__":
    main()