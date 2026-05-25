#!/usr/bin/env python3
"""
Xero Invoice & Bill Scraper - Main Orchestrator (CLI)
Complete workflow: Auth -> Collection -> Scraping -> ETL Pipeline
Updated to support separate Sales/Bills tracking.
"""
import os
import sys
import time
from datetime import datetime, timezone

# Import core modules
try:
    import collect_from_xero
    from xero_token_manager import XeroTokenManager
except ImportError as e:
    print(f"❌ Critical Error: {e}")
    sys.exit(1)


def print_banner():
    """Print application banner."""
    print("\n" + "=" * 80)
    print("                     XERO DATA PIPELINE ORCHESTRATOR")
    print("                Scrape -> Enrich -> Transform -> Report")
    print("=" * 80 + "\n")


def print_menu():
    """Print main menu."""
    print("\n" + "-" * 80)
    print("MAIN MENU")
    print("-" * 80)
    print("\n🔧 Setup & Authentication:")
    print("  1. Configure API Credentials (First time setup)")
    print("  2. Authenticate with Xero (Get access tokens)")
    print("  3. Test Connection")
    print("\n📥 Step 1: Collection (API):")
    print("  4. Collect Invoice/Bill IDs (Updates Tracking Files)")
    print("\n🔍 Step 2: Scraping (Selenium):")
    print("  5. Scrape ACCREC (Sales) Invoices")
    print("  6. Scrape ACCPAY (Purchase) Bills")
    print("\n⚙️  Step 3: Processing Pipelines (ETL):")
    print("  7. Run SALES Pipeline (Merge Scraped Data + History)")
    print("  8. Run BILLS Pipeline (Merge Scraped Data + History)")
    print("\n📊 View Results:")
    print("  9. Show collected files")
    print("\n❌ Exit:")
    print("  0. Exit")
    print("\n" + "-" * 80)


def check_credentials_configured():
    """Check if API credentials are configured."""
    try:
        from xero_reauth import CLIENT_ID
        if CLIENT_ID == "YOUR_CLIENT_ID_HERE" or not CLIENT_ID:
            return False
        return True
    except:
        return False


def check_tokens_exist():
    """Check if tokens file exists."""
    return os.path.exists('xero_tokens.json')


def run_configure():
    """Guide user through configuration."""
    print("\n" + "=" * 80)
    print("STEP 1: CONFIGURE API CREDENTIALS")
    print("=" * 80)
    print("\n📋 You need to create a Xero app and get credentials:")
    print("\n1. Go to: https://developer.xero.com/app/manage")
    print("2. Click 'New app' or select existing app")
    print("3. Set redirect URI to: https://afdalcahaya.com")
    print("   (or your own domain)")
    print("4. Copy your Client ID and Client Secret")
    print("\n5. Open 'xero_reauth.py' in a text editor")
    print("6. Find the CONFIGURATION section at the top")
    print("7. Replace CLIENT_ID and CLIENT_SECRET")
    print("\n8. Save the file")
    input("\nPress Enter when done configuring...")


def run_authentication():
    """Run authentication flow."""
    if not check_credentials_configured():
        print("\n⚠️  API credentials not configured!")
        return

    print("\n" + "=" * 80)
    print("STEP 2: AUTHENTICATE WITH XERO")
    print("=" * 80)

    try:
        import xero_reauth
        xero_reauth.authorize()
    except Exception as e:
        print(f"\n❌ Authentication error: {e}")


def run_test_connection():
    """Test connection to Xero."""
    if not check_tokens_exist():
        print("\n⚠️  No tokens found! Run option 2 first.")
        return

    print("\n" + "=" * 80)
    print("TESTING XERO CONNECTION")
    print("=" * 80)

    try:
        manager = XeroTokenManager()
        manager.test_connection()
    except Exception as e:
        print(f"\n❌ Connection test failed: {e}")


def update_timestamp_file(filename):
    """Update a specific timestamp file with current UTC time."""
    try:
        current_time = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S')
        with open(filename, 'w', encoding='utf-8') as f:
            f.write(current_time)
        print(f"📅 Timestamp updated in {filename}: {current_time}")
    except Exception as e:
        print(f"⚠️ Failed to update timestamp: {e}")


def run_collect_ids():
    """Collect invoice/bill IDs from API (Separate Streams)."""
    if not check_tokens_exist():
        print("\n⚠️  No tokens found!")
        return

    print("\n" + "=" * 80)
    print("COLLECTING IDs FROM XERO API")
    print("=" * 80)

    manager = XeroTokenManager()
    if not manager.get_valid_token():
        print("❌ Failed to get valid token.")
        return

    # --- SALES COLLECTION ---
    print("\n--- 1. Processing Sales (Invoices) ---")
    last_run_sales = collect_from_xero.get_last_run_date(collect_from_xero.SALES_LAST_RUN_FILE)
    print(f"📅 Last Sales Run: {last_run_sales if last_run_sales else 'Never'}")

    collect_from_xero.collect_sales_ids(manager, last_run_sales)
    update_timestamp_file(collect_from_xero.SALES_LAST_RUN_FILE)

    # --- BILLS COLLECTION ---
    print("\n--- 2. Processing Bills (Purchases) ---")
    last_run_bills = collect_from_xero.get_last_run_date(collect_from_xero.BILLS_LAST_RUN_FILE)
    print(f"📅 Last Bills Run: {last_run_bills if last_run_bills else 'Never'}")

    collect_from_xero.collect_bills_ids(manager, last_run_bills)
    update_timestamp_file(collect_from_xero.BILLS_LAST_RUN_FILE)

    print("\n✅ Collection Complete!")


def run_scrape_accrec():
    """Scrape ACCREC invoices."""
    print("\n" + "=" * 80)
    print("SCRAPE ACCREC (SALES) INVOICES")
    print("=" * 80)

    ids_all = 'accrec-sales/accrec_ids.txt'
    ids_new = 'accrec-sales/accrec_ids_to_scrape.txt'

    # Determine which file to use
    target_file = ids_all
    mode = "FULL"

    if os.path.exists(ids_new):
        with open(ids_new, 'r') as f:
            count = len([1 for line in f if line.strip()])
        if count > 0:
            target_file = ids_new
            mode = "UPDATE"
            print(f"📊 Found {count} new invoices to scrape.")
        else:
            print("ℹ️ 'To Scrape' file is empty. Defaulting to ALL invoices.")

    if not os.path.exists(target_file):
        print("❌ No ID files found. Run Option 4 first.")
        return

    print(f"📂 Using file: {target_file} ({mode} Mode)")

    confirm = input("👉 Start scraping? (y/n): ").strip().lower()
    if confirm != 'y': return

    try:
        from xero_accrec_sales_scrapper import XeroAccrecInvoiceScraper

        # We pass a generic sample URL, the scraper detects the real pattern on login
        sample_url = "https://go.xero.com/app/!SK!!q/invoicing/view/INVOICE_ID"

        scraper = XeroAccrecInvoiceScraper(
            ids_file=target_file,
            sample_invoice_url=sample_url,
            headless=False
        )

        scraper.setup_driver()
        if not scraper.check_xero_login():
            scraper.manual_login_prompt()

        scraper.process_invoices(save_every=10)
        scraper.cleanup()
        print("\n✅ Scraping complete!")

    except Exception as e:
        print(f"\n❌ Scraping error: {e}")


def run_scrape_accpay():
    """Scrape ACCPAY bills."""
    print("\n" + "=" * 80)
    print("SCRAPE ACCPAY (PURCHASE) BILLS")
    print("=" * 80)

    ids_all = 'accpay-bills/accpay_ids.txt'
    ids_new = 'accpay-bills/accpay_ids_to_scrape.txt'

    target_file = ids_all
    mode = "FULL"

    if os.path.exists(ids_new):
        with open(ids_new, 'r') as f:
            count = len([1 for line in f if line.strip()])
        if count > 0:
            target_file = ids_new
            mode = "UPDATE"
            print(f"📊 Found {count} new bills to scrape.")
        else:
            print("ℹ️ 'To Scrape' file is empty. Defaulting to ALL bills.")

    if not os.path.exists(target_file):
        print("❌ No ID files found. Run Option 4 first.")
        return

    print(f"📂 Using file: {target_file} ({mode} Mode)")

    confirm = input("👉 Start scraping? (y/n): ").strip().lower()
    if confirm != 'y': return

    try:
        from xero_accpay_bills_scrapper import XeroAccpayBillScraper

        sample_url = "https://go.xero.com/AccountsPayable/View.aspx?InvoiceID=BILL_ID"

        scraper = XeroAccpayBillScraper(
            ids_file=target_file,
            sample_bill_url=sample_url,
            headless=False
        )

        scraper.setup_driver()
        if not scraper.check_xero_login():
            scraper.manual_login_prompt()

        scraper.process_bills(save_every=10)
        scraper.cleanup()
        print("\n✅ Scraping complete!")

    except Exception as e:
        print(f"\n❌ Scraping error: {e}")


def run_sales_pipeline():
    """Run the Invoice Processing Pipeline."""
    print("\n" + "=" * 80)
    print("RUNNING SALES (ACCREC) PIPELINE")
    print("=" * 80)

    ids_file = 'accrec-sales/accrec_ids.txt'
    scraped_file = 'accrec-sales/accrec_invoices_scraped.xlsx'

    if not os.path.exists(scraped_file):
        print(f"\n❌ Missing scraped file: {scraped_file}")
        return

    print(f"📂 Input: {scraped_file}")

    try:
        from Invoices_full_pipeline import XeroInvoicePipeline
        pipeline = XeroInvoicePipeline(scraped_excel_path=scraped_file, invoice_ids_file=ids_file)
        pipeline.run()
        print("\n✅ Pipeline Finished Successfully")
    except Exception as e:
        print(f"\n❌ Pipeline Error: {e}")
        import traceback
        traceback.print_exc()


def run_bills_pipeline():
    """Run the Bills Processing Pipeline."""
    print("\n" + "=" * 80)
    print("RUNNING BILLS (ACCPAY) PIPELINE")
    print("=" * 80)

    ids_file = 'accpay-bills/accpay_ids.txt'
    scraped_file = 'accpay-bills/accpay_bills_scraped.xlsx'

    if not os.path.exists(scraped_file):
        print(f"\n❌ Missing scraped file: {scraped_file}")
        return

    print(f"📂 Input: {scraped_file}")

    try:
        from Bills_full_pipeline import XeroBillsPipeline
        pipeline = XeroBillsPipeline(scraped_excel_path=scraped_file, bill_ids_file=ids_file)
        pipeline.run()
        print("\n✅ Pipeline Finished Successfully")
    except Exception as e:
        print(f"\n❌ Pipeline Error: {e}")
        import traceback
        traceback.print_exc()


def show_results():
    """Show collected files and results."""
    print("\n" + "=" * 80)
    print("COLLECTED FILES")
    print("=" * 80)

    folders = {
        'accrec-sales': 'ACCREC (Sales) Invoices',
        'accpay-bills': 'ACCPAY (Purchase) Bills',
        '.': 'Pipeline Outputs'
    }

    for folder, title in folders.items():
        print(f"\n📁 {title}:")
        if not os.path.exists(folder):
            print("   No files yet")
            continue

        files = sorted([f for f in os.listdir(folder) if not f.startswith('.')], reverse=True)
        if folder == '.':
            files = [f for f in files if f.endswith('.xlsx') and ('final' in f)]

        if not files:
            print("   No files yet")
            continue

        for f in files[:5]:
            file_path = os.path.join(folder, f)
            size_str = f"{os.path.getsize(file_path) / 1024:.1f} KB"
            modified_str = datetime.fromtimestamp(os.path.getmtime(file_path)).strftime('%Y-%m-%d %H:%M')
            print(f"   - {f} ({size_str}) - {modified_str}")

    print("\n" + "=" * 80)


def main():
    """Main application loop."""
    print_banner()

    while True:
        print_menu()
        choice = input("\n👉 Enter your choice (0-9): ").strip()

        if choice == '0':
            print("\n👋 Goodbye!")
            sys.exit(0)
        elif choice == '1':
            run_configure()
        elif choice == '2':
            run_authentication()
        elif choice == '3':
            run_test_connection()
        elif choice == '4':
            run_collect_ids()
        elif choice == '5':
            run_scrape_accrec()
        elif choice == '6':
            run_scrape_accpay()
        elif choice == '7':
            run_sales_pipeline()
        elif choice == '8':
            run_bills_pipeline()
        elif choice == '9':
            show_results()
        else:
            print("\n❌ Invalid choice.")

        input("\nPress Enter to continue...")


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        print("\n\n👋 Goodbye!")
        sys.exit(0)