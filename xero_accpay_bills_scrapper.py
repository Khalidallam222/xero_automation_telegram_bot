#!/usr/bin/env python3
"""
Xero ACCPAY Bills Scraper with Proactive Crash Detection
Checks browser health before each request and handles all crash scenarios
"""
import os
import time
import json
import re
from datetime import datetime
from openpyxl import Workbook
from openpyxl.reader.excel import load_workbook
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
    raise

class XeroAccpayBillScraper:
    def __init__(self, ids_file: str, sample_bill_url: str = None, headless: bool = False):
        self.ids_file = ids_file
        self.sample_url = sample_bill_url
        self.driver = None
        self.headless = headless
        self.is_logged_in = False
        self.crash_count = 0
        self.max_crashes = 100
        self.output_file = None

        # 🔒 HARDCODED CONFIGURATION
        self.org_shortcode = "!SK!!q"
        self.url_pattern = "https://go.xero.com/app/!SK!!q/bills/view/bill?id={bill_id}"
        print(f"\n🔒 Using Hardcoded URL Pattern: {self.url_pattern}")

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
            # Try a simple operation to verify browser is responsive
            _ = self.driver.current_url
            _ = self.driver.title
            return True
        except (WebDriverException, InvalidSessionIdException, Exception) as e:
            error_msg = str(e).lower()
            if any(x in error_msg for x in ['disconnected', 'invalid session', 'chrome not reachable',
                                              'no such window', 'target window already closed']):
                return False
            return True  # Other errors don't necessarily mean crash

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
            pass  # Browser already dead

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
                return True
            else:
                print("✗ Not logged in to Xero")
                return False

        except Exception as e:
            print(f"⚠ Error checking login: {e}")
            return False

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

        print(f"\n✓ Using URL pattern: {self.url_pattern.replace('{bill_id}', 'BILL_ID')}")
        if self.org_shortcode:
            print(f"✓ Organization shortcode: {self.org_shortcode}")

    def extract_bill_data(self, bill_id: str, time_out: int = 15, wait_time: int = 2) -> dict:
        """
        Navigate to ACCPAY bill page and extract all data.
        Includes proactive health check before navigation.
        """
        if not self.url_pattern:
            print("  ⚠ No URL pattern available!")
            return None

        # PROACTIVE HEALTH CHECK - Check browser before attempting navigation
        if not self._check_browser_health():
            print(f"\n  🚨 Browser unresponsive before loading bill!")
            raise WebDriverException("Browser health check failed - session disconnected")

        url = self.url_pattern.format(bill_id=bill_id)

        try:
            self.driver.get(url)

            wait = WebDriverWait(self.driver, time_out)
            wait.until(EC.presence_of_element_located((By.CLASS_NAME, "document")))
            wait.until(EC.visibility_of_element_located((By.ID, "title")))
            wait.until(EC.presence_of_element_located((By.CSS_SELECTOR, "table.standard.items")))
            wait.until(lambda d: len(d.find_elements(By.CSS_SELECTOR, 'table.standard.items tbody tr')) > 0)
            wait.until(EC.presence_of_element_located((By.CSS_SELECTOR, "div.total")))

            time.sleep(wait_time)

            bill_data = {
                'BillID': bill_id,
                'BillNumber': '',
                'BillDate': '',
                'DueDate': '',
                'Reference': '',
                'SupplierName': '',
                'SupplierID': '',
                'SupplierAddress': '',
                'BillStatus': '',
                'TaxMode': '',
                'Subtotal': '',
                'TotalTax': '',
                'Total': '',
                'AmountDue': '',
                'Payments': '',
                'AttachmentCount': '',
                'LineItems': ''
            }

            bill_data.update(self._extract_header_info())
            bill_data['LineItems'] = self._extract_line_items()
            bill_data.update(self._extract_financial_summary())
            bill_data['Payments'] = self._extract_payments()

            return bill_data

        except (TimeoutException, NoSuchElementException, WebDriverException, InvalidSessionIdException) as e:
            if self._is_crash_error(e):
                raise  # Let caller handle crash
            else:
                print(f"    ⚠ Non-crash error: {str(e)[:100]}")
                return None
        except Exception as e:
            print(f"    ⚠ Unexpected error: {e}")
            return None

    def _extract_header_info(self) -> dict:
        """Extract bill header information."""
        data = {}

        try:
            try:
                elem = self.driver.find_element(By.ID, 'title')
                text = elem.text.strip()
                data['BillNumber'] = text.replace('Bill ', '').strip()
            except:
                pass

            try:
                labels = self.driver.find_elements(By.TAG_NAME, 'label')
                for label in labels:
                    if label.text.strip() == 'Date':
                        parent = label.find_element(By.XPATH, '..')
                        em = parent.find_element(By.TAG_NAME, 'em')
                        data['BillDate'] = em.text.strip()
                        break
            except:
                pass

            try:
                labels = self.driver.find_elements(By.TAG_NAME, 'label')
                for label in labels:
                    if label.text.strip() == 'Due Date':
                        parent = label.find_element(By.XPATH, '..')
                        em = parent.find_element(By.TAG_NAME, 'em')
                        data['DueDate'] = em.text.strip()
                        break
            except:
                pass

            try:
                labels = self.driver.find_elements(By.TAG_NAME, 'label')
                for label in labels:
                    if label.text.strip() == 'Reference':
                        parent = label.find_element(By.XPATH, '..')
                        em = parent.find_element(By.TAG_NAME, 'em')
                        data['Reference'] = em.text.strip()
                        break
            except:
                pass

            try:
                elem = self.driver.find_element(By.ID, 'ViewContactId')
                data['SupplierName'] = elem.text.strip()
            except:
                pass

            try:
                elem = self.driver.find_element(By.ID, 'PaidToContactID')
                data['SupplierID'] = elem.get_attribute('value')
            except:
                pass

            try:
                elem = self.driver.find_element(By.ID, 'contactAddress')
                addr = elem.text.strip()
                data['SupplierAddress'] = addr if addr != 'No address' else ''
            except:
                pass

            try:
                elem = self.driver.find_element(By.CSS_SELECTOR, '.status .left strong')
                data['BillStatus'] = elem.text.strip()
            except:
                pass

            try:
                elem = self.driver.find_element(By.CSS_SELECTOR, '.tax.exchange .right strong')
                data['TaxMode'] = elem.text.strip()
            except:
                pass

            try:
                elem = self.driver.find_element(By.CSS_SELECTOR, '.x-btn-attach-fake em')
                count_text = elem.text.strip()
                match = re.search(r'\d+', count_text)
                if match:
                    data['AttachmentCount'] = match.group()
                else:
                    data['AttachmentCount'] = '0'
            except:
                data['AttachmentCount'] = '0'

        except Exception as e:
            print(f"    ⚠ Header extraction error: {e}")

        return data

    def _extract_line_items(self) -> str:
        """Extract line items from standard table."""
        line_items = []

        try:
            table = self.driver.find_element(By.CSS_SELECTOR, 'table.standard.items')
            tbody = table.find_element(By.TAG_NAME, 'tbody')
            rows = tbody.find_elements(By.TAG_NAME, 'tr')

            for row in rows:
                cells = row.find_elements(By.TAG_NAME, 'td')

                if len(cells) >= 9:
                    item = {
                        'ItemCode': cells[0].text.strip(),
                        'Description': cells[1].text.strip(),
                        'Quantity': cells[2].text.strip(),
                        'UnitPrice': cells[3].text.strip(),
                        'Account': cells[4].text.strip(),
                        'TaxRate': cells[5].text.strip(),
                        'MyInvoisClassification': cells[6].text.strip(),
                        'ProjectType': cells[7].text.strip(),
                        'Amount': cells[8].text.strip()
                    }

                    desc_text = cells[1].text
                    if 'Project expense for' in desc_text:
                        try:
                            subtext = cells[1].find_element(By.CSS_SELECTOR, '.subText')
                            item['ProjectInfo'] = subtext.text.strip()
                        except:
                            item['ProjectInfo'] = ''
                    else:
                        item['ProjectInfo'] = ''

                    line_items.append(item)

        except Exception as e:
            print(f"    ⚠ Line items extraction error: {e}")

        return json.dumps(line_items, ensure_ascii=False)

    def _extract_financial_summary(self) -> dict:
        """Extract financial summary from total section."""
        data = {}

        try:
            total_div = self.driver.find_element(By.CSS_SELECTOR, 'div.total')

            try:
                divs = total_div.find_elements(By.CSS_SELECTOR, 'div.first')
                for div in divs:
                    label = div.find_element(By.TAG_NAME, 'label').text.strip()
                    if 'Subtotal' in label:
                        span = div.find_element(By.TAG_NAME, 'span')
                        data['Subtotal'] = span.text.strip()
                        break
            except:
                pass

            try:
                divs = total_div.find_elements(By.CSS_SELECTOR, 'div')
                for div in divs:
                    try:
                        label = div.find_element(By.TAG_NAME, 'label').text.strip()
                        if 'Tax' in label and 'Total' in label:
                            span = div.find_element(By.TAG_NAME, 'span')
                            data['TotalTax'] = span.text.strip()
                            break
                    except:
                        continue
            except:
                pass

            try:
                elem = self.driver.find_element(By.ID, 'invoiceTotal')
                data['Total'] = elem.text.strip()
            except:
                pass

            try:
                elem = self.driver.find_element(By.ID, 'invoiceAmountDue')
                data['AmountDue'] = elem.text.strip()
            except:
                pass

        except Exception as e:
            print(f"    ⚠ Financial summary extraction error: {e}")

        return data

    def _has_project_info_in_line_items(self, line_items_json: str) -> bool:
        """Check if any line item has ProjectInfo field populated."""
        try:
            if not line_items_json:
                return False
            line_items = json.loads(line_items_json)
            if not line_items:
                return False
            return any(item.get('ProjectInfo', '').strip() for item in line_items)
        except:
            return False

    def _extract_payments(self) -> str:
        """Extract payment information."""
        payments = []

        try:
            payment_divs = self.driver.find_elements(By.CSS_SELECTOR, 'div.payment')

            for payment_div in payment_divs:
                try:
                    date_span = payment_div.find_element(By.CSS_SELECTOR, 'label span')
                    payment_date = date_span.text.strip()

                    amount_span = payment_div.find_element(By.CSS_SELECTOR, 'div span a')
                    payment_amount = amount_span.text.strip()

                    payment_link = amount_span.get_attribute('href')
                    match = re.search(r'bankTransactionID=([a-f0-9-]+)', payment_link)
                    transaction_id = match.group(1) if match else ''

                    payments.append({
                        'Date': payment_date,
                        'Amount': payment_amount,
                        'TransactionID': transaction_id
                    })
                except:
                    continue

        except Exception as e:
            print(f"    ⚠ Payments extraction error: {e}")

        return json.dumps(payments, ensure_ascii=False)

    def load_bill_ids(self) -> list:
        """Load bill IDs from text file."""
        print(f"\n📂 Loading bill IDs from: {self.ids_file}")

        if not os.path.exists(self.ids_file):
            print(f"✗ File not found: {self.ids_file}")
            return []

        with open(self.ids_file, 'r', encoding='utf-8') as f:
            ids = [line.strip() for line in f if line.strip()]

        print(f"✓ Loaded {len(ids)} bill IDs")
        return ids

    def save_to_excel(self, bills_data: list, output_dir: str = 'accpay-bills'):
        """Save scraped bill data to Excel file (append if exists, update duplicates)."""
        os.makedirs(output_dir, exist_ok=True)

        # Create output file path on first save
        if self.output_file is None:
            self.output_file = os.path.join(output_dir, f'accpay_bills_scraped.xlsx')

        # Define headers
        headers = [
            'BillID', 'BillNumber', 'BillDate', 'DueDate', 'Reference',
            'SupplierName', 'SupplierID', 'SupplierAddress',
            'BillStatus', 'TaxMode',
            'Subtotal', 'TotalTax', 'Total', 'AmountDue',
            'AttachmentCount', 'Payments', 'LineItems'
        ]

        # Check if file exists
        if os.path.exists(self.output_file):
            # Load existing workbook
            wb = load_workbook(self.output_file)
            ws = wb.active

            # Build a map of existing BillIDs to their row numbers
            existing_ids = {}
            for row_idx, row in enumerate(ws.iter_rows(min_row=2, values_only=False), start=2):
                bill_id = row[0].value  # BillID is first column
                if bill_id:
                    existing_ids[bill_id] = row_idx

            print(f"  📝 Loaded existing file with {len(existing_ids)} records...")
        else:
            # Create new workbook
            wb = Workbook()
            ws = wb.active
            ws.title = 'ACCPAY Bills'
            ws.append(headers)
            existing_ids = {}
            print(f"  📄 Creating new file...")

        # Process new bills data
        updated_count = 0
        added_count = 0

        for bill in bills_data:
            bill_id = bill.get('BillID', '')
            row_data = [bill.get(h, '') for h in headers]

            if bill_id in existing_ids:
                # Update existing row
                row_idx = existing_ids[bill_id]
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


    def process_bills(self, save_every: int = 5):
        """Process all bill IDs with proactive crash detection and recovery."""
        bill_ids = self.load_bill_ids()

        if not bill_ids:
            print("✗ No bill IDs to process!")
            return

        self.validate_url_pattern()

        print(f"\n📊 Processing {len(bill_ids)} ACCPAY bills...")
        print("-" * 80)

        bills_data = []
        saved_count = 0
        successful = 0
        failed = 0
        start_time = time.time()

        max_retries = 1
        retry_delay = 2
        base_timeout = 2

        for idx, bill_id in enumerate(bill_ids, 1):
            try:
                elapsed = time.time() - start_time
                avg_time = elapsed / idx if idx > 0 else 0
                remaining = (len(bill_ids) - idx) * avg_time
                eta = f"{int(remaining//60)}m {int(remaining%60)}s" if remaining > 0 else "---"

                print(f"[{idx}/{len(bill_ids)}] {bill_id[:8]}... (ETA: {eta})", end=" ")

                bill_data = None
                last_error = None

                # Retry loop with crash recovery
                for attempt in range(max_retries):
                    try:
                        timeout = base_timeout * (2**attempt)
                        wait_time = 0.5 * (2 ** attempt)

                        bill_data = self.extract_bill_data(bill_id, timeout, wait_time)

                        if bill_data and bill_data.get('BillNumber'):
                            line_items_json = bill_data.get('LineItems', '')
                            has_project_info = self._has_project_info_in_line_items(line_items_json)

                            if not has_project_info and attempt < max_retries - 1:
                                last_error = "Project info not fully loaded"
                                print(f"\n  ⚠ Attempt {attempt + 1} - project info missing. Retrying...", end="")
                                time.sleep(retry_delay)
                                continue

                            break
                        else:
                            last_error = "No bill number extracted"
                            if attempt < max_retries - 1:
                                print(f"\n  ⚠ Attempt {attempt + 1} failed. Retrying...", end="")
                                time.sleep(retry_delay)

                    except (WebDriverException, InvalidSessionIdException) as e:
                        # CRASH DETECTED!
                        if self._is_crash_error(e):
                            print(f"\n  🚨 CRASH on attempt {attempt + 1}!")
                            self._restart_browser_after_crash()

                            if attempt < max_retries - 1:
                                print(f"  ♻️  Retrying bill {bill_id[:8]}...")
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
                if bill_data and bill_data.get('BillNumber'):
                    bills_data.append(bill_data)
                    supplier_name = bill_data.get('SupplierName', 'N/A')[:30]
                    print(f"✓ {bill_data['BillNumber']} - {supplier_name}")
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
                if idx % save_every == 0 and len(bills_data) > saved_count:
                    try:
                        # Save only new bills since last save
                        new_bills = bills_data[saved_count:]
                        self.save_to_excel(new_bills)
                        saved_count = len(bills_data)
                        print(f"  💾 Progress saved ({idx}/{len(bill_ids)})")
                    except Exception as e:
                        print(f"  ⚠ Save error: {e}")

                if idx < len(bill_ids) and bill_data:
                    time.sleep(0.5)

            except KeyboardInterrupt:
                print("\n⚠ Interrupted by user")
                if bills_data:
                    self.save_to_excel(bills_data)
                raise

            except Exception as e:
                print(f"\n⚠ Unexpected error: {str(e)}")
                failed += 1

        # Final save - save any remaining unsaved bills
        if len(bills_data) > saved_count:
            new_bills = bills_data[saved_count:]
            self.save_to_excel(new_bills)

        total_time = time.time() - start_time

        print("-" * 80)
        print(f"\n📊 Summary:")
        print(f"  ✓ Successful: {successful}")
        print(f"  ✗ Failed: {failed}")
        print(f"  🚨 Crashes recovered: {self.crash_count}")
        print(f"  ⏱ Total: {int(total_time//60)}m {int(total_time%60)}s")
        if bill_ids:
            print(f"  ⚡ Avg: {total_time/len(bill_ids):.1f}s per bill")

    def cleanup(self):
        """Close browser."""
        if self.driver:
            try:
                self.driver.quit()
            except:
                pass


def main():
    """Main function - Configure your inputs here!"""

    sample_bill_url = "https://go.xero.com/AccountsPayable/View.aspx?InvoiceID=3e553936-964f-473c-bbea-9e5e73a0c5e6"

    # Ask user which file to process
    print("\n" + "=" * 80)
    print("SELECT BILL IDS FILE TO SCRAPE")
    print("=" * 80)
    print("(A) accpay_ids.txt - ALL bills")
    print("(U) accpay_ids_to_scrape.txt - UPDATED bills only")
    print("=" * 80)

    choice = input('Which file do you want to scrape? [A/U]: ').strip().upper()

    if choice == 'U':
        accpay_ids_file = "accpay-bills/accpay_ids_to_scrape.txt"
        print(f"✓ Selected: Updated bills only")
    elif choice == 'A':
        accpay_ids_file = "accpay-bills/accpay_ids.txt"
        print(f"✓ Selected: All bills")
    else:
        print("Invalid choice. Defaulting to ALL bills.")
        accpay_ids_file = "accpay-bills/accpay_ids.txt"

    # Auto-find IDs file if not found (keep existing logic)
    if not os.path.exists(accpay_ids_file):
        print(f"⚠ Specified file not found: {accpay_ids_file}")
        print("Looking for ACCPAY bill ID files...")
        if os.path.exists('accpay-bills'):
            txt_files = sorted([f for f in os.listdir('accpay-bills') if f.endswith('.txt')], reverse=True)
            if txt_files:
                accpay_ids_file = os.path.join('accpay-bills', txt_files[0])
                print(f"✓ Using: {accpay_ids_file}")
            else:
                print("✗ No ACCPAY ID files found!")
                return
        else:
            print("✗ accpay-bills folder not found!")
            return

    scraper = XeroAccpayBillScraper(
        ids_file=accpay_ids_file,
        sample_bill_url=sample_bill_url,
        headless=False
    )

    try:
        scraper.setup_driver()

        if not scraper.check_xero_login():
            scraper.manual_login_prompt()

        scraper.process_bills(save_every=50)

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