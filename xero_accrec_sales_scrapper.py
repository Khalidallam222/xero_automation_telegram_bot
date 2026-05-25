#!/usr/bin/env python3
"""
Xero ACCREC Invoice Scraper with Proactive Crash Detection
Checks browser health before each request and handles all crash scenarios
"""
import os
import time
import json
import re
from datetime import datetime
from openpyxl import Workbook
from openpyxl import load_workbook
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import (
    TimeoutException,
    NoSuchElementException,
    WebDriverException,
    InvalidSessionIdException
)
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.keys import Keys

# Import Credentials
try:
    from credentials import XERO_EMAIL, XERO_PASSWORD
except ImportError:
    print("❌ Error: 'credentials.py' not found.")
    print("Please create a file named 'credentials.py' with XERO_EMAIL and XERO_PASSWORD.")
    raise

class XeroAccrecInvoiceScraper:
    def __init__(self, ids_file: str, sample_invoice_url: str = None, headless: bool = False):
        """Initialize the scraper with crash recovery capabilities."""
        self.ids_file = ids_file
        self.sample_url = sample_invoice_url
        self.org_shortcode = None
        self.url_pattern = None
        self.driver = None
        self.headless = headless
        self.is_logged_in = False
        self.crash_count = 0
        self.max_crashes = 100
        self.output_file = None

        if sample_invoice_url:
            self._parse_sample_url(sample_invoice_url)
    
    def _parse_sample_url(self, url: str):
        """Parse sample invoice URL to extract org shortcode and URL pattern."""
        print(f"\n🔍 Parsing sample URL to detect pattern...")
        print(f"   URL: {url[:80]}...")
        
        # Pattern 1: New Xero UI
        match = re.search(r'/app/!([^/]+)/invoicing/view/([a-f0-9-]+)', url)
        if match:
            self.org_shortcode = match.group(1)
            self.url_pattern = f"https://go.xero.com/app/!{self.org_shortcode}/invoicing/view/{{invoice_id}}"
            print(f"   ✓ Detected New Xero UI pattern")
            print(f"   ✓ Organization shortcode: {self.org_shortcode}")
            return
        
        # Pattern 2: Old Xero UI
        match = re.search(r'/AccountsReceivable/View\.aspx\?InvoiceID=([a-f0-9-]+)', url)
        if match:
            self.url_pattern = "https://go.xero.com/AccountsReceivable/View.aspx?InvoiceID={invoice_id}"
            print(f"   ✓ Detected Old Xero UI pattern")
            return
        
        # Pattern 3: Shorter new UI
        match = re.search(r'/invoicing/view/([a-f0-9-]+)', url)
        if match:
            org_match = re.search(r'/app/!([^/]+)/', url)
            if org_match:
                self.org_shortcode = org_match.group(1)
                self.url_pattern = f"https://go.xero.com/app/!{self.org_shortcode}/invoicing/view/{{invoice_id}}"
                print(f"   ✓ Detected pattern with org shortcode")
            else:
                self.url_pattern = "https://go.xero.com/invoicing/view/{invoice_id}"
                print(f"   ✓ Detected pattern without org shortcode")
            return
        
        print(f"   ⚠ Could not detect URL pattern from sample URL")

    def setup_driver(self=None):
        """
        Universal Chrome Setup (Dynamic Paths):
        - Windows: Auto-detects GoogleChromePortable inside the current bot folder.
        - Linux: Uses a local 'chrome_profile' folder.
        """
        chrome_options = Options()

        # Get the folder where the script is currently running (e.g., .../XERO-Bot)
        base_dir = os.getcwd()

        # 1. Detect OS and set paths
        if os.name == 'nt':  # Windows
            print("💻 Detected OS: Windows")

            # Dynamic path to Chrome.exe inside XERO-Bot/GoogleChromePortable
            chrome_exe_path = os.path.join(base_dir, "GoogleChromePortable", "App", "Chrome-bin", "chrome.exe")

            # Dynamic path to the Profile inside XERO-Bot/GoogleChromePortable
            user_data_dir = os.path.join(base_dir, "GoogleChromePortable", "Data", "profile")

            if os.path.exists(chrome_exe_path):
                chrome_options.binary_location = chrome_exe_path
            else:
                print(f"⚠️ Warning: Portable Chrome not found at {chrome_exe_path}")
                # Fallback: Let Selenium try to find system Chrome

            # On Windows, we typically expect chromedriver.exe in the root
            driver_path = "chromedriver.exe"

        else:  # Linux (Ubuntu)
            print("🐧 Detected OS: Linux (Ubuntu)")

            # On Linux, save profile in the project folder so it's easy to find
            user_data_dir = os.path.join(base_dir, "chrome_profile")

            # Selenium Manager handles the driver automatically on Linux
            driver_path = None

            # 2. Common Configuration
        print(f"📁 Chrome Profile: {user_data_dir}")
        os.makedirs(user_data_dir, exist_ok=True)
        chrome_options.add_argument(f'--user-data-dir={user_data_dir}')

        # Performance & Detection Evasion Flags
        chrome_options.add_argument('--disable-extensions')
        chrome_options.add_argument('--disable-gpu')
        chrome_options.add_argument('--no-sandbox')
        chrome_options.add_argument('--disable-dev-shm-usage')
        chrome_options.add_argument('--disable-blink-features=AutomationControlled')
        chrome_options.add_experimental_option("excludeSwitches", ["enable-automation"])
        chrome_options.add_experimental_option('useAutomationExtension', False)

        # 3. Handle Headless Mode (Optional)
        if self and getattr(self, 'headless', False):
            chrome_options.add_argument('--headless=new')

        # 4. Initialize Driver
        print("🚀 Starting Chrome...")
        try:
            if driver_path and os.path.exists(driver_path):
                # Windows: Specific driver path
                service = Service(executable_path=driver_path)
                driver = webdriver.Chrome(service=service, options=chrome_options)
            else:
                # Linux/Windows Fallback: Automatic driver management
                driver = webdriver.Chrome(options=chrome_options)

            driver.implicitly_wait(10)

            # Attach driver to class instance if applicable
            if self:
                self.driver = driver

            return driver
        except Exception as e:
            print(f"❌ Error starting Chrome: {e}")
            raise e

    def _check_browser_health(self) -> bool:
        """
        Proactively check if browser is still responsive.
        Returns True if healthy, False if crashed/frozen.
        """
        try:
            # Try simple operations to verify browser is responsive
            _ = self.driver.current_url
            _ = self.driver.title
            return True
        except (WebDriverException, InvalidSessionIdException, Exception) as e:
            error_msg = str(e).lower()
            if any(x in error_msg for x in ['disconnected', 'invalid session', 'chrome not reachable',
                                              'no such window', 'target window already closed']):
                return False
            return True

    def _is_crash_error(self, error: Exception) -> bool:
        """Detect if an error indicates a browser crash."""
        error_str = str(error).lower()
        crash_indicators = [
            'disconnected',
            'inspector.detached',
            'invalid session',
            'session deleted',
            'chrome not reachable',
            'cannot determine loading status',
            'timed out receiving message from renderer',
            'target window already closed',
            'no such window'
        ]
        return any(indicator in error_str for indicator in crash_indicators)

    def _restart_browser_after_crash(self):
        """Handles a browser crash - kills session, starts new one, re-authenticates."""
        self.crash_count += 1

        print(f"\n🚨 CRASH DETECTED #{self.crash_count} (Memory/Session Error) 🚨")
        print("   ♻️  Restarting browser and session...")

        if self.crash_count >= self.max_crashes:
            print(f"   ❌ Too many crashes ({self.crash_count}/{self.max_crashes}). Stopping.")
            raise Exception("Maximum crash limit reached")

        try:
            self.driver.quit()
        except:
            pass

        # Wait for system to clear memory
        print("   ⏳ Waiting for memory cleanup (10 seconds)...")
        time.sleep(10)

        # Restart browser
        self.setup_driver()

        # Re-login
        print("   🔐 Re-authenticating...")
        if not self.check_xero_login():
            self.manual_login_prompt()

        print("   ✅ Browser recovered! Resuming work...")

    def check_xero_login(self):
        """Check if already logged into Xero."""
        print("\n🔐 Checking Xero login status...")
        
        try:
            self.driver.get("https://go.xero.com/")
            time.sleep(4)
            
            current_url = self.driver.current_url
            page_title = self.driver.title.lower()
            
            if "login" not in current_url and "login" not in page_title:
                print("✓ Already logged in to Xero!")
                self.is_logged_in = True

                if not self.org_shortcode:
                    self._detect_org_shortcode_from_page()
                
                return True
            else:
                print("✗ Not logged in to Xero")
                return False
                
        except Exception as e:
            print(f"⚠ Error checking login: {e}")
            return False
    
    def _detect_org_shortcode_from_page(self):
        """Try to detect organization shortcode from current page URL."""
        try:
            current_url = self.driver.current_url
            match = re.search(r'/app/!([^/]+)/', current_url)
            if match:
                self.org_shortcode = match.group(1)
                print(f"  ✓ Auto-detected org shortcode: {self.org_shortcode}")

                if not self.url_pattern:
                    self.url_pattern = f"https://go.xero.com/app/!{self.org_shortcode}/invoicing/view/{{invoice_id}}"
                    print(f"  ✓ Set URL pattern: {self.url_pattern.replace('{invoice_id}', 'INVOICE_ID')}")
            else:
                print(f"  ℹ Could not auto-detect org shortcode from URL: {current_url[:80]}")
        except Exception as e:
            print(f"  ⚠ Error detecting org shortcode: {e}")

    def manual_login_prompt(self):
        """Attempts to log in automatically by overwriting existing text."""
        print("\n" + "=" * 80)
        print("🤖 ATTEMPTING AUTOMATED LOGIN (OVERWRITE MODE)")
        print("=" * 80)

        try:
            print("   ⏳ Waiting for login form...")
            wait = WebDriverWait(self.driver, 10)
            email_field = wait.until(EC.element_to_be_clickable((By.ID, "xl-form-email")))

            print(f"   📧 Overwriting email: {XERO_EMAIL}")
            email_field.click()
            email_field.send_keys(Keys.CONTROL, "a")
            email_field.send_keys(Keys.BACK_SPACE)
            email_field.send_keys(XERO_EMAIL)

            try:
                password_field = self.driver.find_element(By.ID, "xl-form-password")
                print("   🔑 Overwriting password...")
                password_field.click()
                password_field.send_keys(Keys.CONTROL, "a")
                password_field.send_keys(Keys.BACK_SPACE)
                password_field.send_keys(XERO_PASSWORD)
            except Exception as e:
                print(f"   ⚠ Could not find password field: {e}")
                raise e

            print("   🚀 Clicking 'Log in'...")
            try:
                submit_btn = self.driver.find_element(By.ID, "xl-form-submit")
                submit_btn.click()
            except:
                submit_btn = self.driver.find_element(By.CSS_SELECTOR,
                                                      "button[data-automationid='LoginSubmit--button']")
                submit_btn.click()

            print("\n" + "=" * 80)
            print("📱 2FA REQUIRED")
            print("=" * 80)
            print("👉 Please APPROVE the login on your Authenticator App now.")

            WebDriverWait(self.driver, 90).until(
                lambda d: "identity.xero.com" not in d.current_url and "login" not in d.current_url
            )
            print("✅ Login detected! Resuming scraper...")

        except Exception as e:
            print(f"❌ Automated login failed: {e}")
            print("\n👉 Please login MANUALLY in the browser window now.")
            print("   Press Enter in this terminal once you see the Xero Dashboard.")
            input()

        if self.check_xero_login():
            print("✓ Session active.")
        else:
            print("✗ Login verification failed.")

    def validate_url_pattern(self):
        """Ensure we have a valid URL pattern before processing."""
        if not self.url_pattern:
            print("\n⚠ No URL pattern detected!")
            raise Exception("URL pattern not available")
        
        print(f"\n✓ Using URL pattern: {self.url_pattern.replace('{invoice_id}', 'INVOICE_ID')}")
        if self.org_shortcode:
            print(f"✓ Organization shortcode: {self.org_shortcode}")
    
    def extract_invoice_data(self, invoice_id: str, time_out: int = 20, wait_time: int = 2) -> dict:
        """
        Navigate to ACCREC invoice page and extract all data.
        Includes proactive health check before navigation.
        """
        if not self.url_pattern:
            print("  ⚠ No URL pattern available!")
            return None
        
        # PROACTIVE HEALTH CHECK - Check browser before attempting navigation
        if not self._check_browser_health():
            print(f"\n  🚨 Browser unresponsive before loading invoice!")
            raise WebDriverException("Browser health check failed - session disconnected")

        try:
            url = self.url_pattern.format(invoice_id=invoice_id)
            self.driver.get(url)
            
            wait = WebDriverWait(self.driver, time_out)
            wait.until(EC.presence_of_element_located((By.CLASS_NAME, "ReadOnlyInvoice")))
            wait.until(EC.visibility_of_element_located((By.CSS_SELECTOR, ".ReadOnlyInvoice-invoiceNumber")))
            wait.until(lambda d: len(d.find_elements(By.CSS_SELECTOR, 
                '[data-automationid="ReadOnlyInvoice-detail--line-item-grid-body-row"]')) > 0)

            time.sleep(wait_time)

            invoice_data = {
                'InvoiceID': invoice_id,
                'InvoiceNumber': '',
                'IssueDate': '',
                'DueDate': '',
                'Reference': '',
                'ContactName': '',
                'ContactAddress': '',
                'BrandingTheme': '',
                'OnlinePayments': '',
                'InvoiceStatus': '',
                'SentStatus': '',
                'TaxMode': '',
                'Subtotal': '',
                'TotalTax': '',
                'Total': '',
                'AmountDue': '',
                'Payments': '',
                'LineItems': ''
            }

            invoice_data.update(self._extract_header_info())
            invoice_data['LineItems'] = self._extract_line_items()
            invoice_data.update(self._extract_financial_summary())
            
            return invoice_data
            
        except (TimeoutException, NoSuchElementException, WebDriverException, InvalidSessionIdException) as e:
            if self._is_crash_error(e):
                raise
            else:
                print(f"    ⚠ Non-crash error: {str(e)[:100]}")
                return None
        except Exception as e:
            print(f"    ⚠ Unexpected error: {e}")
            return None
    
    def _extract_header_info(self) -> dict:
        """Extract invoice header information."""
        data = {}
        
        try:
            try:
                elem = self.driver.find_element(By.CSS_SELECTOR, '.ReadOnlyInvoice-invoiceNumber')
                text = elem.text.strip()
                data['InvoiceNumber'] = text.split('\n')[-1] if '\n' in text else text
            except:
                pass

            try:
                elem = self.driver.find_element(By.CSS_SELECTOR, '.ReadOnlyInvoice-date')
                text = elem.text.strip()
                data['IssueDate'] = text.split('Issued')[-1].strip() if 'Issued' in text else text.split('\n')[-1]
            except:
                pass

            try:
                elem = self.driver.find_element(By.CSS_SELECTOR, '.ReadOnlyInvoice-dueDate')
                text = elem.text.strip()
                data['DueDate'] = text.split('Due')[-1].strip() if 'Due' in text else text.split('\n')[-1]
            except:
                pass

            try:
                elem = self.driver.find_element(By.CSS_SELECTOR, '.ReadOnlyInvoice-reference')
                data['Reference'] = elem.text.strip().split('\n')[-1]
            except:
                pass

            try:
                elem = self.driver.find_element(By.CSS_SELECTOR, '.contacts-mfe-contact-card-dropdown--trigger-button')
                data['ContactName'] = elem.text.strip()
            except:
                try:
                    elem = self.driver.find_element(By.CSS_SELECTOR, '.contactCommonComponent button')
                    data['ContactName'] = elem.text.strip()
                except:
                    pass

            try:
                elem = self.driver.find_element(By.CSS_SELECTOR, '.ReadOnlyInvoiceContactAddress p')
                data['ContactAddress'] = elem.text.strip()
            except:
                pass

            try:
                elem = self.driver.find_element(By.CSS_SELECTOR, '[data-automationid="PageHeader--tag"]')
                data['InvoiceStatus'] = elem.text.strip()
            except:
                try:
                    elem = self.driver.find_element(By.CSS_SELECTOR, '.xui-tagcontent')
                    data['InvoiceStatus'] = elem.text.strip()
                except:
                    pass

            try:
                checkbox = self.driver.find_element(By.CSS_SELECTOR, '[data-automationid="SentCheckbox--input"]')
                data['SentStatus'] = 'Sent' if checkbox.is_selected() else 'Not Sent'
            except:
                data['SentStatus'] = 'Unknown'

            try:
                elem = self.driver.find_element(By.CSS_SELECTOR, '.ReadOnlyInvoice-taxMode span')
                data['TaxMode'] = elem.text.strip()
            except:
                pass
                
        except Exception as e:
            print(f"    ⚠ Header extraction error: {e}")
        
        return data
    
    def _extract_line_items(self) -> str:
        """Extract line items from table."""
        line_items = []
        
        try:
            rows = self.driver.find_elements(By.CSS_SELECTOR, '[data-automationid="ReadOnlyInvoice-detail--line-item-grid-body-row"]')
            
            for row in rows:
                item = {}
                
                fields = {
                    'Item': 'inventory-cell',
                    'Description': 'description-cell',
                    'Quantity': 'quantity-cell',
                    'Price': 'unitAmount-cell',
                    'Discount': 'discount-cell',
                    'Account': 'account-cell',
                    'TaxRate': 'taxRate-cell',
                    'TaxAmount': 'taxAmount-cell',
                    'MyInvoisClassification': 'tracking-0-cell',
                    'ProjectType': 'tracking-1-cell',
                    'Project': 'projectCustomer-cell',
                    'LineAmount': 'lineAmount-cell'
                }
                
                for field_name, cell_pattern in fields.items():
                    try:
                        cell = row.find_element(By.CSS_SELECTOR, f'[data-automationid*="{cell_pattern}"]')
                        try:
                            text_div = cell.find_element(By.CSS_SELECTOR, '.ac-readonly-contentcell')
                            item[field_name] = text_div.text.strip()
                        except:
                            item[field_name] = cell.text.strip()
                    except:
                        item[field_name] = ''
                
                line_items.append(item)
                
        except Exception as e:
            print(f"    ⚠ Line items extraction error: {e}")
        
        return json.dumps(line_items, ensure_ascii=False)
    
    def _extract_financial_summary(self) -> dict:
        """Extract financial summary."""
        data = {}
        
        try:
            try:
                elem = self.driver.find_element(By.CSS_SELECTOR, '[data-automationid="as-subtotal--as-readonly-row"]')
                divs = elem.find_elements(By.TAG_NAME, 'div')
                for div in reversed(divs):
                    text = div.text.strip()
                    if text and text[0].isdigit():
                        data['Subtotal'] = text
                        break
            except:
                pass

            try:
                elem = self.driver.find_element(By.CSS_SELECTOR, '[data-automationid="as-tax-total--as-readonly-row"]')
                divs = elem.find_elements(By.TAG_NAME, 'div')
                for div in reversed(divs):
                    text = div.text.strip()
                    if text and text[0].isdigit():
                        data['TotalTax'] = text
                        break
            except:
                pass

            try:
                elem = self.driver.find_element(By.CSS_SELECTOR, '[data-automationid="as-total--as-readonly-row"]')
                divs = elem.find_elements(By.TAG_NAME, 'div')
                for div in reversed(divs):
                    text = div.text.strip()
                    if text and text[0].isdigit():
                        data['Total'] = text
                        break
            except:
                pass

            try:
                payment_elems = self.driver.find_elements(By.CSS_SELECTOR, '[data-automationid="as-payment-link"]')
                payments = [elem.text.strip() for elem in payment_elems if elem.text.strip()]
                data['Payments'] = ' | '.join(payments)
            except:
                data['Payments'] = ''

            try:
                elem = self.driver.find_element(By.CSS_SELECTOR, '[data-automationid="as-amount-due--as-readonly-row"]')
                divs = elem.find_elements(By.TAG_NAME, 'div')
                for div in reversed(divs):
                    text = div.text.strip()
                    if text and text[0].isdigit():
                        data['AmountDue'] = text
                        break
            except:
                pass
                
        except Exception as e:
            print(f"    ⚠ Financial summary extraction error: {e}")
        
        return data
    
    def _has_project_in_line_items(self, line_items_json: str) -> bool:
        """Check if any line item has Project field populated."""
        try:
            if not line_items_json:
                return False
            line_items = json.loads(line_items_json)
            return any(item.get('Project', '').strip() for item in line_items) if line_items else False
        except:
            return False
    
    def load_invoice_ids(self) -> list:
        """Load invoice IDs from text file."""
        print(f"\n📂 Loading invoice IDs from: {self.ids_file}")
        
        if not os.path.exists(self.ids_file):
            print(f"✗ File not found: {self.ids_file}")
            return []
        
        with open(self.ids_file, 'r', encoding='utf-8') as f:
            ids = [line.strip() for line in f if line.strip()]
        
        print(f"✓ Loaded {len(ids)} invoice IDs")
        return ids

    def save_to_excel(self, invoices_data: list, output_dir: str = 'accrec-sales'):
        """Save scraped invoice data to Excel file (append if exists, update duplicates)."""
        os.makedirs(output_dir, exist_ok=True)

        # Create output file path on first save
        if self.output_file is None:

            self.output_file = os.path.join(output_dir, f'accrec_invoices_scraped.xlsx')

        # Define headers
        headers = [
            'InvoiceID', 'InvoiceNumber', 'IssueDate', 'DueDate', 'Reference',
            'ContactName', 'ContactAddress', 'BrandingTheme', 'OnlinePayments',
            'InvoiceStatus', 'SentStatus', 'TaxMode',
            'Subtotal', 'TotalTax', 'Total', 'AmountDue', 'Payments',
            'LineItems'
        ]

        # Check if file exists
        if os.path.exists(self.output_file):
            # Load existing workbook
            wb = load_workbook(self.output_file)
            ws = wb.active

            # Build a map of existing InvoiceIDs to their row numbers
            existing_ids = {}
            for row_idx, row in enumerate(ws.iter_rows(min_row=2, values_only=False), start=2):
                invoice_id = row[0].value  # InvoiceID is first column
                if invoice_id:
                    existing_ids[invoice_id] = row_idx

            print(f"  📝 Loaded existing file with {len(existing_ids)} records...")
        else:
            # Create new workbook
            wb = Workbook()
            ws = wb.active
            ws.title = 'ACCREC Invoices'
            ws.append(headers)
            existing_ids = {}
            print(f"  📄 Creating new file...")

        # Process new invoices data
        updated_count = 0
        added_count = 0

        for invoice in invoices_data:
            invoice_id = invoice.get('InvoiceID', '')
            row_data = [invoice.get(h, '') for h in headers]

            if invoice_id in existing_ids:
                # Update existing row
                row_idx = existing_ids[invoice_id]
                for col_idx, value in enumerate(row_data, start=1):
                    ws.cell(row=row_idx, column=col_idx, value=value)
                updated_count += 1
            else:
                # Append new row
                ws.append(row_data)
                added_count += 1

        # Auto-adjust column widths
        for column in ws.columns:
            max_length = 0
            column_letter = column[0].column_letter
            for cell in column:
                try:
                    if len(str(cell.value)) > max_length:
                        max_length = len(str(cell.value))
                except:
                    pass
            adjusted_width = min(max_length + 2, 50)
            ws.column_dimensions[column_letter].width = adjusted_width

        wb.save(self.output_file)

        if updated_count > 0 or added_count > 0:
            print(f"💾 Saved to: {self.output_file} (Added: {added_count}, Updated: {updated_count})")
        else:
            print(f"💾 Saved to: {self.output_file}")

        return self.output_file

    def process_invoices(self, save_every: int = 50):
        """Process all invoice IDs with proactive crash detection and recovery."""
        invoice_ids = self.load_invoice_ids()
        
        if not invoice_ids:
            print("✗ No invoice IDs to process!")
            return

        self.validate_url_pattern()
        
        print(f"\n📊 Processing {len(invoice_ids)} ACCREC invoices...")
        print("-" * 80)
        
        invoices_data = []
        saved_count = 0
        successful = 0
        failed = 0
        start_time = time.time()
        
        max_retries = 1
        retry_delay = 2
        base_timeout = 2
        
        for idx, invoice_id in enumerate(invoice_ids, 1):
            try:
                elapsed = time.time() - start_time
                avg_time = elapsed / idx if idx > 0 else 0
                remaining = (len(invoice_ids) - idx) * avg_time
                eta = f"{int(remaining//60)}m {int(remaining%60)}s" if remaining > 0 else "---"
                
                print(f"[{idx}/{len(invoice_ids)}] {invoice_id[:8]}... (ETA: {eta})", end=" ")
                
                invoice_data = None
                last_error = None
                
                # Retry loop with crash recovery
                for attempt in range(max_retries):
                    try:
                        timeout = base_timeout ** (2**attempt)
                        wait_time = 0.5 * (2 ** attempt)

                        invoice_data = self.extract_invoice_data(invoice_id, timeout, wait_time)

                        if invoice_data and invoice_data.get('InvoiceNumber'):
                            line_items_json = invoice_data.get('LineItems', '')
                            has_project = self._has_project_in_line_items(line_items_json)

                            if not has_project and attempt < max_retries - 1:
                                last_error = "Project field not fully loaded"
                                print(f"\n  ⚠ Attempt {attempt + 1} - project missing. Retrying...", end="")
                                time.sleep(retry_delay)
                                continue

                            break
                        else:
                            last_error = "No invoice number extracted"
                            if attempt < max_retries - 1:
                                print(f"\n  ⚠ Attempt {attempt + 1} failed. Retrying...", end="")
                                time.sleep(retry_delay)

                    except (WebDriverException, InvalidSessionIdException) as e:
                        # CRASH DETECTED!
                        if self._is_crash_error(e):
                            print(f"\n  🚨 CRASH on attempt {attempt + 1}!")
                            self._restart_browser_after_crash()

                            if attempt < max_retries - 1:
                                print(f"  ♻️  Retrying invoice {invoice_id[:8]}...")
                                time.sleep(retry_delay)
                                continue
                            else:
                                last_error = "Crashed after recovery"
                                break
                        else:
                            last_error = str(e)[:100]
                            if attempt < max_retries - 1:
                                time.sleep(retry_delay)

                    except Exception as e:
                        last_error = str(e)[:100]
                        if attempt < max_retries - 1:
                            print(f"\n  ⚠ Attempt {attempt + 1}: {last_error}", end="")
                            time.sleep(retry_delay)
                
                # Process results
                if invoice_data and invoice_data.get('InvoiceNumber'):
                    invoices_data.append(invoice_data)
                    contact_name = invoice_data.get('ContactName', 'N/A')[:30]
                    print(f"✓ {invoice_data['InvoiceNumber']} - {contact_name}")
                    successful += 1
                else:
                    print(f"✗ Failed - {last_error if last_error else 'Unknown error'}")
                    failed += 1

                # Periodic browser restart to prevent memory buildup
                if idx % 10 == 0:
                    print(f"\n  🔄 Restarting browser after 10 invoices (preventive maintenance)...")
                    try:
                        self.driver.quit()
                    except:
                        pass
                    time.sleep(5)
                    self.setup_driver()
                    print("  🔐 Re-authenticating...")
                    if not self.check_xero_login():
                        self.manual_login_prompt()
                    print("  ✅ Browser refreshed! Continuing...")

                # Save progress
                if idx % save_every == 0 and len(invoices_data) > saved_count:
                    try:
                        # Save only new invoices since last save
                        new_invoices = invoices_data[saved_count:]
                        self.save_to_excel(new_invoices)
                        saved_count = len(invoices_data)
                        print(f"  💾 Progress saved ({idx}/{len(invoice_ids)})")
                    except Exception as e:
                        print(f"  ⚠ Save error: {e}")

                if idx < len(invoice_ids) and invoice_data:
                    time.sleep(0.5)
                    
            except KeyboardInterrupt:
                print("\n⚠ Interrupted by user")
                if invoices_data:
                    self.save_to_excel(invoices_data)
                raise

            except Exception as e:
                print(f"\n⚠ Unexpected error: {str(e)}")
                failed += 1

        # Final save - save any remaining unsaved invoices
        if len(invoices_data) > saved_count:
            new_invoices = invoices_data[saved_count:]
            self.save_to_excel(new_invoices)

        total_time = time.time() - start_time
        
        print("-" * 80)
        print(f"\n📊 Summary:")
        print(f"  ✓ Successful: {successful}")
        print(f"  ✗ Failed: {failed}")
        print(f"  🚨 Crashes recovered: {self.crash_count}")
        print(f"  ⏱ Total: {int(total_time//60)}m {int(total_time%60)}s")
        if invoice_ids:
            print(f"  ⚡ Avg: {total_time/len(invoice_ids):.1f}s per invoice")
    
    def cleanup(self):
        """Close browser."""
        if self.driver:
            try:
                self.driver.quit()
            except:
                pass


def main():
    """Main function - Configure your inputs here."""

    sample_invoice_url = "https://go.xero.com/app/!SK!!q/invoicing/view/88617351-56ed-4c14-a30d-34a006d0a75a"

    # Ask user which file to process
    print("\n" + "=" * 80)
    print("SELECT INVOICE IDS FILE TO SCRAPE")
    print("=" * 80)
    print("(A) accrec_ids.txt - ALL invoices")
    print("(U) accrec_ids_to_scrape.txt - UPDATED invoices only")
    print("=" * 80)

    choice = input('Which file do you want to scrape? [A/U]: ').strip().upper()

    if choice == 'U':
        accrec_ids_file = "accrec-sales/accrec_ids_to_scrape.txt"
        print(f"✓ Selected: Updated invoices only")
    elif choice == 'A':
        accrec_ids_file = "accrec-sales/accrec_ids.txt"
        print(f"✓ Selected: All invoices")
    else:
        print("Invalid choice. Defaulting to ALL invoices.")
        accrec_ids_file = "accrec-sales/accrec_ids.txt"

    # Auto-find IDs file if not found (keep existing logic)
    if not os.path.exists(accrec_ids_file):
        print(f"⚠ File not found: {accrec_ids_file}")
        if os.path.exists('accrec-sales'):
            txt_files = sorted([f for f in os.listdir('accrec-sales') if f.endswith('.txt')], reverse=True)
            if txt_files:
                accrec_ids_file = os.path.join('accrec-sales', txt_files[0])
                print(f"✓ Using: {accrec_ids_file}")
            else:
                print("✗ No ACCREC ID files found!")
                return
        else:
            print("✗ accrec-sales folder not found!")
            return

    # Create scraper with inputs
    scraper = XeroAccrecInvoiceScraper(
        ids_file=accrec_ids_file,
        sample_invoice_url=sample_invoice_url,
        headless=False
    )

    try:
        scraper.setup_driver()

        if not scraper.check_xero_login():
            scraper.manual_login_prompt()

        scraper.process_invoices(save_every=50)

    except KeyboardInterrupt:
        print("\n\n⚠ Interrupted by user")
    except Exception as e:
        print(f"\n✗ Error: {e}")
        import traceback
        traceback.print_exc()
    finally:
        print("\n🧹 Cleaning up...")
        scraper.cleanup()
        print("✓ Done!")


if __name__ == '__main__':
    main()