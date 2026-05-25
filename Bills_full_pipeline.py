#!/usr/bin/env python3
"""
Unified Xero Bills Processing Pipeline - Analyst Edition
Outputs a multi-tab Excel file optimized for Data Analysis.
Fixes:
- Dates are true Excel Date objects (Sortable).
- Timezone: UTC+10.
- Format: '6 Apr 2025 5:12 pm'.
"""
import json
import time
import re
import os
import ast
import pandas as pd
from datetime import datetime, timezone, timedelta
from typing import List, Dict, Any, Tuple
from xero_token_manager import XeroTokenManager
from xero_pipeline_base import XeroBasePipeline


class XeroBillsPipeline(XeroBasePipeline):
    """Complete pipeline for processing Xero Bills data into Relational Tables"""

    ID_FIELD = "BillID"

    def __init__(self, scraped_excel_path: str, bill_ids_file: str):
        super().__init__(scraped_excel_path, bill_ids_file)

    def step1_load_and_expand_line_items(self) -> pd.DataFrame:
        """Step 1: Load, Expand, and Enrich Data"""
        print("\n" + "=" * 80)
        print("STEP 1: Loading and Normalizing Data")
        print("=" * 80)

        if not os.path.exists(self.scraped_excel_path):
            raise FileNotFoundError(f"Source file not found: {self.scraped_excel_path}")

        df = pd.read_excel(self.scraped_excel_path)

        # Safe JSON load for LineItems
        def safe_json_load(x):
            try:
                return json.loads(x) if (not pd.isna(x) and str(x).strip() != '') else []
            except:
                return []

        df['LineItems'] = df['LineItems'].apply(safe_json_load)
        df_exploded = df.explode('LineItems').reset_index(drop=True)
        line_items_normalized = pd.json_normalize(df_exploded['LineItems'])

        result_df = pd.concat([
            df_exploded.drop('LineItems', axis=1).reset_index(drop=True),
            line_items_normalized.reset_index(drop=True)
        ], axis=1)

        # --- Project Enrichment Logic (Preserved) ---
        if 'ProjectInfo' in result_df.columns:
            result_df['ProjectInfo'] = result_df['ProjectInfo'].str.replace('Project expense for ', '', regex=False)
            result_df.rename(columns={'ProjectInfo': 'Project'}, inplace=True)

        result_df = self._extract_projects_from_description(result_df)
        result_df = self._fill_common_projects(result_df)
        # --------------------------------------------

        for col in ['BillDate', 'DueDate']:
            if col in result_df.columns:
                result_df[col] = result_df[col].astype(str).str.replace('date\n', '', regex=False)

        print(f"✅ Normalized to {len(result_df)} total line item rows")
        return result_df

    def _extract_projects_from_description(self, df: pd.DataFrame) -> pd.DataFrame:
        """Enrichment: Extract project names from description text"""

        def extract_project(row):
            project_val = row.get('Project')
            if pd.isna(project_val) or project_val == '':
                desc = str(row.get('Description', '')).upper()
                if 'UNDER PROJECT' in desc:
                    return desc.split('UNDER PROJECT')[-1].strip()
                elif 'BILLABLE EXPENSE FOR' in desc:
                    return desc.split('BILLABLE EXPENSE FOR')[-1].strip()
            return row.get('Project', '')

        if 'Project' not in df.columns:
            df['Project'] = ''
        df['Project'] = df.apply(extract_project, axis=1)
        return df

    def _fill_common_projects(self, df: pd.DataFrame) -> pd.DataFrame:
        """Enrichment: Propagate project name to all items in bill if common"""

        def fill_group(group):
            non_empty = group['Project'][~group['Project'].isna() & (group['Project'] != '')]
            if len(non_empty) > 0 and non_empty.nunique() == 1:
                common_project = non_empty.iloc[0]
                group['Project'] = group['Project'].fillna(common_project)
                group.loc[group['Project'] == '', 'Project'] = common_project
            return group

        if 'Project' in df.columns and 'BillID' in df.columns:
            return df.groupby('BillID', group_keys=False).apply(fill_group)
        return df

    def _format_payment_string(self, payment_raw):
        """
        Clean the Payment column.
        Input: '[{"Date": "8 Mar", "Amount": "7,800", "TransactionID": "..."}]'
        Output: '8 Mar: 7,800\n9 Mar: 200'
        """
        try:
            if pd.isna(payment_raw) or str(payment_raw).strip() == '':
                return ""

            # Parse the list (handle both JSON double quotes and Python single quotes)
            data = []
            if isinstance(payment_raw, str):
                try:
                    data = json.loads(payment_raw)
                except:
                    try:
                        data = ast.literal_eval(payment_raw)
                    except:
                        return payment_raw  # Give up and return original
            elif isinstance(payment_raw, list):
                data = payment_raw

            if not isinstance(data, list):
                return str(payment_raw)

            # Format strictly as "Date: Amount", separated by newlines
            formatted_lines = []
            for p in data:
                date = p.get('Date', 'N/A')
                amount = p.get('Amount', '0.00')
                formatted_lines.append(f"{date}: {amount}")

            return " | ".join(formatted_lines)

        except Exception:
            return str(payment_raw)

    def step2_create_relational_tables(self, df: pd.DataFrame) -> Tuple[pd.DataFrame, pd.DataFrame]:
        """Step 2: Split into Relational Tables"""
        print("\n" + "=" * 80)
        print("STEP 2: Splitting into Relational Tables")
        print("=" * 80)

        header_cols = [
            'BillID', 'BillNumber', 'BillDate', 'DueDate', 'Reference',
            'SupplierName', 'SupplierID', 'SupplierAddress', 'BillStatus',
            'TaxMode', 'Subtotal', 'TotalTax', 'Total', 'AmountDue',
            'AttachmentCount', 'Payments'
        ]

        item_cols = [
            'BillID', 'ItemCode', 'Description', 'Quantity', 'UnitPrice',
            'Account', 'TaxRate', 'MyInvoisClassification',
            'ProjectType', 'Amount', 'Project'
        ]

        # Create Summary Table
        existing_header = [col for col in header_cols if col in df.columns]
        headers_df = df[existing_header].drop_duplicates(subset=['BillID']).reset_index(drop=True)

        # APPLY PAYMENT FORMATTING HERE
        if 'Payments' in headers_df.columns:
            print("🧹 Cleaning Payments column...")
            headers_df['Payments'] = headers_df['Payments'].apply(self._format_payment_string)

        # --- Create LineItems Table ---
        existing_items = [col for col in item_cols if col in df.columns]
        items_df = df[existing_items].copy()

        # Numeric cleanup
        for col in ['Quantity', 'UnitPrice', 'Amount']:
            if col in items_df.columns:
                items_df[col] = pd.to_numeric(items_df[col], errors='coerce').fillna(0)

        print(f"✅ Created Summary Table: {len(headers_df)} bills")
        print(f"✅ Created LineItems Table: {len(items_df)} rows")

        return headers_df, items_df

    def step3_fetch_histories(self, bill_ids: List[str]) -> pd.DataFrame:
        """Delegate to base class — see XeroBasePipeline.step3_fetch_histories."""
        return super().step3_fetch_histories(bill_ids)

    def save_analyst_report(self, headers_df: pd.DataFrame, items_df: pd.DataFrame, history_df: pd.DataFrame,
                            output_path: str):
        """Save as Multi-Tab Excel"""
        print(f"\n💾 Saving Analyst Report to {output_path}...")

        for col in ['BillDate', 'DueDate']:
            if col in headers_df.columns:
                headers_df[col] = pd.to_datetime(headers_df[col], errors='coerce').dt.tz_localize(None)

        # 2. Ensure History Date is Object
        if not history_df.empty and 'Date' in history_df.columns:
            history_df['Date'] = pd.to_datetime(history_df['Date'], errors='coerce')

        with pd.ExcelWriter(output_path, engine='openpyxl', date_format='DD/MM/YYYY') as writer:
            items_df.to_excel(writer, sheet_name='LineItems', index=False)
            headers_df.to_excel(writer, sheet_name='Summary', index=False)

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
        """Run the Pipeline"""
        if output_path is None:
            output_path = f'xero_bills_final.xlsx'

        print("\n" + "=" * 80)
        print("XERO BILLS PIPELINE (ANALYST MODE + SORTABLE DATES)")
        print("=" * 80)

        full_df = self.step1_load_and_expand_line_items()
        headers_df, items_df = self.step2_create_relational_tables(full_df)

        unique_ids = headers_df['BillID'].tolist()
        history_df = self.step3_fetch_histories(unique_ids)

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

    # Path to scraped bills Excel file
    scraped_excel = 'accpay-bills/accpay_bills_scraped.xlsx'

    # Path to bill IDs text file (for history fetching)
    bill_ids_file = 'accpay-bills/accpay_ids.txt'

    # Optional: Output file path
    output_file = 'xero_bills_final.xlsx'  # Will auto-generate if None

    # ===========================================

    # Create and run pipeline
    try:
        pipeline = XeroBillsPipeline(scraped_excel, bill_ids_file)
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
                    print(f"Bill: {sample.get('BillNumber', 'N/A')}")
                    print(f"Supplier: {sample.get('SupplierName', 'N/A')}")
                    print(f"Activity: {sample['Activity']}")
                    print(f"Date/Time: {sample['Date/Time']}")
                    print(f"User: {sample['User']}")
    except Exception as e:
        print(f"\n❌ Pipeline failed: {e}")
        import traceback
        traceback.print_exc()


if __name__ == "__main__":
    main()