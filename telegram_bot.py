#!/usr/bin/env python3
"""
🤖 Xero Automation Telegram Bot - Final Version
Features: Queue, Timeout, Retry, Cancel, Health Checks, Persistence, Interactive Auth.
Includes Monkey-Patching for Scraper Login to support Telegram OTP.
"""

import os
import sys
import logging
import asyncio
import traceback
import builtins
from datetime import datetime, timezone, timedelta
from queue import Queue, Empty
from concurrent.futures import ThreadPoolExecutor
from collections import deque
from telegram import Update
from telegram.ext import ApplicationBuilder, ContextTypes, CommandHandler, MessageHandler, filters
from typing import Optional, Tuple
import time

# Import Selenium for the Patch
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.common.keys import Keys

# Import your existing modules
try:
    # Use environment variables with fallback to credentials.py
    TELEGRAM_BOT_TOKEN = os.getenv('TELEGRAM_BOT_TOKEN')
    ALLOWED_USER_ID = os.getenv('ALLOWED_USER_ID')
    XERO_EMAIL = os.getenv('XERO_EMAIL')
    XERO_PASSWORD = os.getenv('XERO_PASSWORD')

    # Fallback to credentials.py if env vars not set
    if not TELEGRAM_BOT_TOKEN:
        from credentials import TELEGRAM_BOT_TOKEN, ALLOWED_USER_ID, XERO_EMAIL, XERO_PASSWORD

    import collect_from_xero
    from xero_accrec_sales_scrapper import XeroAccrecInvoiceScraper
    from xero_accpay_bills_scrapper import XeroAccpayBillScraper
    from Invoices_full_pipeline import XeroInvoicePipeline
    from Bills_full_pipeline import XeroBillsPipeline
    from xero_token_manager import XeroTokenManager
except ImportError as e:
    print(f"❌ Missing dependency: {e}")
    exit(1)

# Configure Logging
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# ==============================================================================
# CONFIGURATION
# ==============================================================================
INPUT_TIMEOUT_SECONDS = 300  # 5 minutes for OTP/password prompts
MAX_RETRIES = 3
RETRY_DELAY_SECONDS = 5
LOG_BATCH_INTERVAL = 5  # seconds


# ==============================================================================
# MONKEY PATCH: Scraper Login Logic
# ==============================================================================
def patch_scrapers():
    """
    Overrides the manual_login_prompt method in the scraper classes.
    This injects logic to detect 2FA fields and ask the user via Telegram (input).
    """

    def new_manual_login_prompt(self):
        print("\n🤖 ATTEMPTING LOGIN (TELEGRAM AUTH)")
        wait = WebDriverWait(self.driver, 10)

        # 1. Email
        try:
            print(f"📧 Entering email: {XERO_EMAIL}")
            try:
                email_field = wait.until(EC.element_to_be_clickable((By.ID, "xl-form-email")))
            except:
                email_field = None

            if email_field:
                email_field.click()
                self.driver.execute_script("""
                    var el = arguments[0]; var val = arguments[1];
                    var s = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype,'value').set;
                    s.call(el, val);
                    el.dispatchEvent(new Event('input',{bubbles:true}));
                    el.dispatchEvent(new Event('change',{bubbles:true}));
                """, email_field, XERO_EMAIL)

            # 2. Password
            print("🔑 Entering password...")
            pass_field = self.driver.find_element(By.ID, "xl-form-password")
            pass_field.click()
            self.driver.execute_script("""
                var el = arguments[0]; var val = arguments[1];
                var s = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype,'value').set;
                s.call(el, val);
                el.dispatchEvent(new Event('input',{bubbles:true}));
                el.dispatchEvent(new Event('change',{bubbles:true}));
            """, pass_field, XERO_PASSWORD)

            # Submit
            print("🚀 Clicking Login...")
            try:
                self.driver.find_element(By.ID, "xl-form-submit").click()
            except:
                self.driver.find_element(By.CSS_SELECTOR, "button[data-automationid='LoginSubmit--button']").click()
        except Exception as e:
            print(f"ℹ️ Login step info: {e}")

        # 3. Handle 2FA
        time.sleep(3)
        if "two-factor" in self.driver.current_url or "identity.xero.com" in self.driver.current_url:
            print("\n📱 2FA CHECK...")

            try:
                auth_inputs = self.driver.find_elements(By.CSS_SELECTOR,
                                                        "input[data-automationid='auth-onetimepassword--input']")

                if auth_inputs:
                    print("📱 2FA REQUIRED: OTP Input found.")
                    # This input() call will be intercepted by the bot and sent to Telegram
                    code = input(f"Enter 6-digit 2FA code for {XERO_EMAIL}")

                    auth_inputs[0].send_keys(code)
                    print("✅ Code entered into browser")

                    # Try to check 'Trust this device'
                    try:
                        checkbox_label = self.driver.find_element(By.CSS_SELECTOR,
                                                                  "label[data-automationid='auth-remembermecheckbox']")
                        real_input = checkbox_label.find_element(By.TAG_NAME, "input")

                        if not real_input.is_selected():
                            print("✅ Checking 'Trust this device'...")
                            try:
                                checkbox_label.click()
                            except:
                                print("⚠️ Click intercepted, forcing via JS...")
                                self.driver.execute_script("arguments[0].click();", real_input)
                        else:
                            print("✓ 'Trust this device' was already checked")
                    except Exception as e:
                        print(f"⚠️ Could not check Trust box: {e}")

                    # Click Confirm
                    confirm_btns = self.driver.find_elements(By.CSS_SELECTOR,
                                                             "button[data-automationid='auth-submitcodebutton']")
                    if confirm_btns:
                        confirm_btns[0].click()
                        print("🚀 Clicked Confirm")
                else:
                    print("ℹ️ No OTP input found. If it says 'Check your phone', please approve it manually.")

            except Exception as e:
                print(f"⚠️ 2FA Interaction Error: {e}")

        # 4. Wait for Success
        print("⏳ Waiting for dashboard...")
        try:
            WebDriverWait(self.driver, 120).until(
                lambda d: "identity.xero.com" not in d.current_url and "login" not in d.current_url
            )
            print("✅ Login successful!")
            self.is_logged_in = True

            # FIX: Auto-detect org code immediately after login to prevent URL errors
            if hasattr(self, '_detect_org_shortcode_from_page'):
                try:
                    self._detect_org_shortcode_from_page()
                except:
                    pass

            return True
        except:
            print("❌ Login timed out or failed.")
            return False

    # Apply the patch to both classes
    XeroAccrecInvoiceScraper.manual_login_prompt = new_manual_login_prompt
    XeroAccpayBillScraper.manual_login_prompt = new_manual_login_prompt
    print("🩹 Scraper login logic patched for Telegram interaction.")


# Apply patch immediately on load
patch_scrapers()

# ==============================================================================
# GLOBAL STATE
# ==============================================================================
input_queue = Queue()
waiting_for_input = False
input_expires_at = None
active_jobs = {}  # user_id -> {"task": Task, "type": str, "start_time": datetime}

# Global reference to force-flush logs
current_log_queue = None


class CancellationToken:
    """Thread-safe cancellation token"""

    def __init__(self):
        self.cancelled = False
        self._lock = asyncio.Lock()

    async def cancel(self):
        async with self._lock:
            self.cancelled = True

    def is_cancelled(self):
        return self.cancelled


class JobCancelledError(Exception):
    """Raised when a job is cancelled by the user"""
    pass


def custom_input(prompt=""):
    """
    Enhanced input with timeout and better context.
    Checks for cancellation via sys.stdout if available.
    """
    global waiting_for_input, input_expires_at, current_log_queue

    prompt_lower = prompt.lower()
    request_type = "information"
    extra_context = ""
    is_password = False

    if "email" in prompt_lower:
        request_type = "email address"
    elif "code" in prompt_lower or "otp" in prompt_lower or "2fa" in prompt_lower:
        request_type = "2FA code"
        extra_context = f"\n📧 Account: {XERO_EMAIL}\n(Check this inbox or authenticator app)\n⏰ You have {INPUT_TIMEOUT_SECONDS // 60} minutes to respond"
    elif "password" in prompt_lower:
        request_type = "password"
        is_password = True
        extra_context = f"\n⏰ You have {INPUT_TIMEOUT_SECONDS // 60} minutes to respond"

    # Check cancellation before printing
    if isinstance(sys.stdout, StreamToLogger) and \
            sys.stdout.cancel_token and \
            sys.stdout.cancel_token.is_cancelled():
        raise JobCancelledError("Job cancelled")

    # Send prompt to Telegram
    print(f"\n🔑 ACTION REQUIRED: {prompt}")
    if extra_context:
        print(extra_context)
    print(f"👉 Please reply to this message with the {request_type}.")

    # Force flush logs
    sys.stdout.flush()

    # Wait for reply with timeout loop
    waiting_for_input = True
    with input_queue.mutex:
        input_queue.queue.clear()

    input_expires_at = datetime.now(timezone.utc) + timedelta(seconds=INPUT_TIMEOUT_SECONDS)

    try:
        while datetime.now(timezone.utc) < input_expires_at:
            # Check cancellation logic periodically
            if isinstance(sys.stdout, StreamToLogger) and \
                    sys.stdout.cancel_token and \
                    sys.stdout.cancel_token.is_cancelled():
                raise JobCancelledError("Job cancelled during input wait")

            try:
                # Wait 1 second for input
                user_input = input_queue.get(block=True, timeout=1)
                log_value = "***" if is_password else user_input
                print(f"✅ Received input: {log_value}")
                return user_input
            except Empty:
                continue  # Loop back to check cancellation

        print(f"⏰ Input timeout after {INPUT_TIMEOUT_SECONDS} seconds")
        raise TimeoutError(f"No response received within {INPUT_TIMEOUT_SECONDS} seconds")
    finally:
        waiting_for_input = False
        input_expires_at = None


# ==============================================================================
# ENHANCED JOB QUEUE
# ==============================================================================

class JobQueue:
    def __init__(self):
        self.is_busy = False
        self.current_user = None
        self.current_job_type = None
        self.current_cancel_token = None
        self.queue = deque()
        self.lock = asyncio.Lock()

    async def add_job(self, user_id: int, username: str, job_type: str, update: Update,
                      context: ContextTypes.DEFAULT_TYPE) -> Tuple[bool, str]:
        async with self.lock:
            for queued_user_id, _, queued_job_type, _, _ in self.queue:
                if queued_user_id == user_id and queued_job_type == job_type:
                    return False, "You already have a pending job in the queue."

            if self.is_busy and self.current_user == user_id and self.current_job_type == job_type:
                return False, "You already have a job running."

            self.queue.append((user_id, username, job_type, update, context))
            position = len(self.queue)
            return True, str(position)

    async def start_job(self, user_id: int, username: str, job_type: str, cancel_token: CancellationToken):
        async with self.lock:
            self.is_busy = True
            self.current_user = user_id
            self.current_username = username
            self.current_job_type = job_type
            self.current_cancel_token = cancel_token

    async def finish_job(self):
        async with self.lock:
            self.is_busy = False
            self.current_user = None
            self.current_username = None
            self.current_job_type = None
            self.current_cancel_token = None
            if self.queue:
                return self.queue.popleft()
            return None

    async def cancel_user_job(self, user_id: int) -> Tuple[bool, str]:
        async with self.lock:
            if self.is_busy and self.current_user == user_id:
                if self.current_cancel_token:
                    await self.current_cancel_token.cancel()
                return True, f"Cancelling your running {self.current_job_type} job..."

            original_len = len(self.queue)
            self.queue = deque([job for job in self.queue if job[0] != user_id])
            removed = original_len - len(self.queue)

            if removed > 0:
                return True, f"Removed {removed} job(s) from queue."

            return False, "You don't have any active jobs."

    async def get_queue_status(self) -> str:
        async with self.lock:
            if not self.is_busy and not self.queue:
                return "✅ Bot is idle"
            status = []
            if self.is_busy:
                # UPDATED: Shows Username instead of ID
                display_name = self.current_username or f"User {self.current_user}"
                status.append(f"🔄 Currently running: {self.current_job_type} (User: {display_name})")
            if self.queue:
                status.append(f"📋 Queue: {len(self.queue)} job(s) waiting")
                for idx, (uid, uname, jtype, _, _) in enumerate(self.queue, 1):
                    status.append(f"  {idx}. {jtype} - {uname or uid}")
            return "\n".join(status)


job_queue = JobQueue()

# ==============================================================================
# ASYNC EXECUTION
# ==============================================================================

executor = ThreadPoolExecutor(max_workers=2)


async def to_thread(func, *args, **kwargs):
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(executor, lambda: func(*args, **kwargs))


async def retry_with_backoff(func, max_retries=MAX_RETRIES, delay=RETRY_DELAY_SECONDS,
                             cancel_token: Optional[CancellationToken] = None):
    last_exception = None
    for attempt in range(max_retries):
        if cancel_token and cancel_token.is_cancelled():
            raise asyncio.CancelledError("Job cancelled by user")
        try:
            return await func()
        except asyncio.CancelledError:
            raise
        except Exception as e:
            last_exception = e
            if attempt < max_retries - 1:
                wait_time = delay * (2 ** attempt)
                print(f"⚠️ Attempt {attempt + 1} failed: {str(e)[:100]}")
                print(f"🔄 Retrying in {wait_time} seconds...")
                await asyncio.sleep(wait_time)
            else:
                print(f"❌ All {max_retries} attempts failed")
    raise last_exception


# ==============================================================================
# LOGGING & STDOUT REDIRECTION
# ==============================================================================

class ProgressTracker:
    def __init__(self):
        self.total = 0
        self.current = 0
        self.stage = ""

    def set_stage(self, stage: str, total: int = 0):
        self.stage = stage
        self.total = total
        self.current = 0

    def increment(self):
        self.current += 1

    def get_status(self) -> str:
        if self.total > 0:
            percent = (self.current / self.total) * 100
            bar_length = 20
            filled = int(bar_length * self.current / self.total)
            bar = "█" * filled + "░" * (bar_length - filled)
            return f"{self.stage}: [{bar}] {self.current}/{self.total} ({percent:.1f}%)"
        return self.stage


progress_tracker = ProgressTracker()


class StreamToLogger:
    def __init__(self, logger, level=logging.INFO, cancel_token=None):
        self.logger = logger
        self.level = level
        self.buffer = ""
        self.cancel_token = cancel_token

    def write(self, buf):
        # CHECK FOR CANCELLATION ON EVERY PRINT
        if self.cancel_token and self.cancel_token.is_cancelled():
            raise JobCancelledError("Job cancelled via Telegram")

        self.buffer += buf
        if "\n" in self.buffer:
            lines = self.buffer.split("\n")
            for line in lines[:-1]:
                if line.strip():
                    self.logger.log(self.level, line.strip())
            self.buffer = lines[-1]

    def flush(self):
        if self.buffer.strip():
            self.logger.log(self.level, self.buffer.strip())
            self.buffer = ""


class TelegramQueueHandler(logging.Handler):
    def __init__(self, message_queue: Queue):
        super().__init__()
        self.message_queue = message_queue
        self.setFormatter(logging.Formatter('%(message)s'))

    def emit(self, record):
        try:
            if record.name.startswith(('selenium', 'urllib3', 'requests', 'asyncio',
                                       'telegram', 'httpx', 'httpcore', 'h11')):
                return
            log_entry = self.format(record)
            self.message_queue.put(log_entry)
        except Exception:
            self.handleError(record)


async def log_sender_task(bot, chat_id, message_queue: Queue, stop_event: asyncio.Event,
                          cancel_token: CancellationToken, interval=LOG_BATCH_INTERVAL):
    logger.info(f"📡 Log sender started - updates every {interval} seconds")
    buffer = []
    last_progress = ""

    try:
        while not stop_event.is_set() and not cancel_token.is_cancelled():
            while not message_queue.empty():
                try:
                    buffer.append(message_queue.get_nowait())
                except Empty:
                    break

            current_progress = progress_tracker.get_status()
            if current_progress != last_progress and current_progress:
                buffer.append(f"\n📊 {current_progress}")
                last_progress = current_progress

            if buffer:
                text_block = "\n".join(buffer)
                buffer.clear()
                if len(text_block) > 3800:
                    chunks = [text_block[i:i + 3800] for i in range(0, len(text_block), 3800)]
                    for chunk in chunks:
                        try:
                            await bot.send_message(chat_id=chat_id, text=f"```\n{chunk}\n```", parse_mode='Markdown')
                            await asyncio.sleep(1)
                        except Exception:
                            pass
                else:
                    try:
                        await bot.send_message(chat_id=chat_id, text=f"```\n{text_block}\n```", parse_mode='Markdown')
                    except Exception:
                        pass

            try:
                await asyncio.wait_for(stop_event.wait(), timeout=interval)
            except asyncio.TimeoutError:
                continue

        if not message_queue.empty():
            while not message_queue.empty():
                try:
                    buffer.append(message_queue.get_nowait())
                except Empty:
                    break
            if buffer:
                await bot.send_message(chat_id=chat_id, text=f"```\n{chr(10).join(buffer)}\n```", parse_mode='Markdown')
    except Exception as e:
        sys.__stderr__.write(f"Log sender crashed: {e}\n")


# ==============================================================================
# WORKFLOW LOGIC
# ==============================================================================

def update_specific_run_file(filename):
    try:
        current_run_time = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S')
        script_dir = os.path.dirname(os.path.abspath(__file__))
        file_path = os.path.join(script_dir, filename)
        with open(file_path, 'w', encoding='utf-8') as f:
            f.write(current_run_time)
        print(f"📅 SUCCESS: Updated {filename} to {current_run_time}")
    except Exception as e:
        print(f"⚠️ Failed to update timestamp file {filename}: {e}")


def update_credentials_file(email, password):
    """Safely update credentials in the .env file using python-dotenv."""
    try:
        from dotenv import set_key
        from pathlib import Path
        env_path = Path(os.path.dirname(os.path.abspath(__file__))) / '.env'
        set_key(str(env_path), 'XERO_EMAIL', email)
        set_key(str(env_path), 'XERO_PASSWORD', password)
        print(f"💾 .env updated successfully.")
    except ImportError:
        print("⚠️ python-dotenv not installed — credentials not saved to disk.")
    except Exception as e:
        print(f"⚠️ Failed to update .env: {e}")


def run_auth_workflow_sync(cancel_token: CancellationToken):
    # --- FIX 1: Add XERO_PASSWORD to globals so we can update it ---
    global XERO_EMAIL, XERO_PASSWORD

    original_input = builtins.input
    builtins.input = custom_input
    original_stdout = sys.stdout
    sys.stdout = StreamToLogger(logger, logging.INFO, cancel_token)  # Pass token

    try:
        if cancel_token.is_cancelled(): raise asyncio.CancelledError("Job cancelled")
        print("=" * 60)
        print("🔐 STARTING AUTHENTICATION WORKFLOW")
        print("=" * 60)

        new_email = custom_input("Enter Xero Email Address")
        if cancel_token.is_cancelled(): raise asyncio.CancelledError("Job cancelled")
        new_password = custom_input("Enter Xero Password")

        if cancel_token.is_cancelled(): raise asyncio.CancelledError("Job cancelled")
        print("🔐 Opening browser to validate credentials...")

        from selenium.webdriver.support.ui import WebDriverWait
        from selenium.webdriver.support import expected_conditions as EC
        from selenium.webdriver.common.by import By
        from selenium.common.exceptions import TimeoutException

        def _paste_into_field(driver, element, value):
            """
            Paste value into an input field via system clipboard + Ctrl+V.
            This is the most reliable way to handle passwords with special
            characters (", ~, @, ;, etc.) on Linux without triggering Akamai
            WAF bot detection that flags JS value injection.
            """
            from selenium.webdriver import ActionChains
            from selenium.webdriver.common.keys import Keys
            import subprocess

            # Write to system clipboard (xclip is standard on Ubuntu)
            try:
                proc = subprocess.Popen(
                    ['xclip', '-selection', 'clipboard'],
                    stdin=subprocess.PIPE
                )
                proc.communicate(value.encode('utf-8'))
            except FileNotFoundError:
                # Fall back to xdotool if xclip not installed
                try:
                    subprocess.run(
                        ['xdotool', 'type', '--clearmodifiers', '--', value],
                        check=True
                    )
                    return  # xdotool types directly, no paste needed
                except FileNotFoundError:
                    # Last resort: JS injection (works but may trigger WAF)
                    driver.execute_script("""
                        var el = arguments[0]; var val = arguments[1];
                        var s = Object.getOwnPropertyDescriptor(
                            window.HTMLInputElement.prototype, 'value').set;
                        s.call(el, val);
                        el.dispatchEvent(new Event('input',  {bubbles: true}));
                        el.dispatchEvent(new Event('change', {bubbles: true}));
                    """, element, value)
                    return

            # Clear field and paste from clipboard
            element.click()
            ActionChains(driver) \
                .key_down(Keys.CONTROL).send_keys('a').key_up(Keys.CONTROL) \
                .perform()
            ActionChains(driver) \
                .key_down(Keys.CONTROL).send_keys('v').key_up(Keys.CONTROL) \
                .perform()
            time.sleep(0.3)  # Let Akamai's listeners register the paste event

        def _attempt_login(driver, email, password):
            """
            Fill and submit the Xero login form.
            Returns: 'success' | 'wrong_credentials' | 'timeout'

            Logic:
              - After submit, poll for 12s.
              - If URL leaves the login/identity domain → credentials accepted,
                go to Phase 2 to wait for 2FA (up to 90s).
              - If still on login page after 12s → wrong credentials, regardless
                of which error Xero is showing (avoids fragile CSS selectors).
            """
            wait = WebDriverWait(driver, 10)
            email_field = wait.until(EC.element_to_be_clickable((By.ID, "xl-form-email")))
            email_field.click()
            _paste_into_field(driver, email_field, email)

            # Xero may show email-only first, then reveal password field
            try:
                password_field = driver.find_element(By.ID, "xl-form-password")
            except Exception:
                try:
                    next_btn = driver.find_element(By.ID, "xl-form-submit")
                    next_btn.click()
                    time.sleep(1)
                    password_field = WebDriverWait(driver, 8).until(
                        EC.element_to_be_clickable((By.ID, "xl-form-password"))
                    )
                except Exception:
                    return 'timeout'

            password_field.click()
            _paste_into_field(driver, password_field, password)

            try:
                submit_btn = driver.find_element(By.ID, "xl-form-submit")
                submit_btn.click()
            except Exception:
                submit_btn = driver.find_element(
                    By.CSS_SELECTOR, "button[data-automationid='LoginSubmit--button']"
                )
                submit_btn.click()

            def _on_login_page(d):
                url = d.current_url
                return "identity.xero.com" in url or "login" in url

            def _on_2fa_page(d):
                url = d.current_url.lower()
                return any(k in url for k in [
                    'two-factor', 'twofactor', '2fa', 'mfa',
                    'totp', 'authenticator', 'verify', 'otp'
                ])

            # Phase 1 (12s): poll for URL change
            # - 2FA page detected → switch to 90s wait immediately
            # - Left login domain entirely → success
            # - Still on login page after 12s → wrong credentials
            deadline = time.time() + 12
            while time.time() < deadline:
                time.sleep(0.5)
                if _on_2fa_page(driver):
                    print("📱 2FA detected — requesting code via Telegram...")
                    try:
                        # Find the OTP input field
                        otp_input = WebDriverWait(driver, 10).until(
                            EC.element_to_be_clickable((
                                By.CSS_SELECTOR,
                                "input[data-automationid='auth-onetimepassword--input']"
                            ))
                        )
                        # Ask user for the code via Telegram (custom_input intercepts this)
                        code = custom_input("Enter 6-digit 2FA code")
                        if cancel_token.is_cancelled():
                            raise asyncio.CancelledError("Job cancelled")

                        otp_input.send_keys(code)
                        print("✅ 2FA code entered into browser")

                        # Tick "Trust this device" if available
                        try:
                            checkbox_label = driver.find_element(
                                By.CSS_SELECTOR, "label[data-automationid='auth-remembermecheckbox']"
                            )
                            real_input = checkbox_label.find_element(By.TAG_NAME, "input")
                            if not real_input.is_selected():
                                try:
                                    checkbox_label.click()
                                except Exception:
                                    driver.execute_script("arguments[0].click();", real_input)
                                print("✅ Checked 'Trust this device'")
                        except Exception:
                            pass

                        # Click Confirm
                        try:
                            confirm_btn = driver.find_element(
                                By.CSS_SELECTOR, "button[data-automationid='auth-submitcodebutton']"
                            )
                            confirm_btn.click()
                            print("🚀 Clicked Confirm")
                        except Exception:
                            pass

                        # Wait for redirect away from login/2FA pages
                        try:
                            WebDriverWait(driver, 30).until(lambda d: not _on_login_page(d))
                            return 'success'
                        except TimeoutException:
                            return 'timeout'

                    except asyncio.CancelledError:
                        raise
                    except Exception as e:
                        print(f"⚠️ 2FA entry error: {e}")
                        return 'timeout'
                if not _on_login_page(driver):
                    return 'success'

            # Still on login page after 12s and no 2FA seen → wrong credentials
            return 'wrong_credentials'

        # Spin up browser
        test_scraper = XeroAccrecInvoiceScraper(
            ids_file=None,
            sample_invoice_url="https://go.xero.com/",
            headless=False,
        )
        test_scraper.setup_driver()
        driver = test_scraper.driver

        login_ok = False
        MAX_ATTEMPTS = 3
        current_email, current_password = new_email, new_password
        try:
            # Clear existing Xero session WITHOUT wiping all cookies.
            # delete_all_cookies() removes Akamai trust tokens → Access Denied.
            # Instead, navigate to Xero's logout endpoint which ends the auth
            # session but keeps browser fingerprinting cookies intact.
            print("🧹 Logging out of existing session...")
            try:
                driver.get("https://login.xero.com/id/user/logout")
                time.sleep(2)
            except Exception:
                pass

            # Delete only Xero auth cookies — leave Akamai / CDN cookies alone
            try:
                driver.get("https://login.xero.com/")
                time.sleep(1)
                for cookie in driver.get_cookies():
                    name = cookie.get('name', '').lower()
                    if any(k in name for k in ['xero', 'auth', 'session', 'token', 'xsrf']):
                        try:
                            driver.delete_cookie(cookie['name'])
                        except Exception:
                            pass
            except Exception:
                pass

            driver.get("https://login.xero.com/")
            time.sleep(2)

            for attempt in range(1, MAX_ATTEMPTS + 1):
                if cancel_token.is_cancelled():
                    raise asyncio.CancelledError("Job cancelled")

                print(f"\n🔑 Login attempt {attempt}/{MAX_ATTEMPTS}...")
                try:
                    result = _attempt_login(driver, current_email, current_password)
                except Exception as e:
                    print(f"⚠️ Login attempt error: {e}")
                    result = 'timeout'

                if result == 'success':
                    login_ok = True
                    break

                elif result == 'wrong_credentials':
                    if attempt < MAX_ATTEMPTS:
                        remaining = MAX_ATTEMPTS - attempt
                        print(f"\n❌ Wrong email or password. {remaining} attempt(s) remaining.")
                        current_email = custom_input("Enter Xero Email Address")
                        if cancel_token.is_cancelled():
                            raise asyncio.CancelledError("Job cancelled")
                        current_password = custom_input("Enter Xero Password")
                        # Go back to login page for next attempt
                        driver.get("https://login.xero.com/")
                        time.sleep(2)
                    else:
                        print(f"\n❌ Wrong email or password. All {MAX_ATTEMPTS} attempts exhausted. Credentials NOT saved.")

                else:  # timeout
                    print(f"⏰ Login timed out on attempt {attempt}.")
                    break

        finally:
            test_scraper.cleanup()

        # Update new_email/new_password to whatever was last successfully used
        new_email, new_password = current_email, current_password

        if not login_ok:
            print("\n❌ Login failed — credentials NOT saved. Please check email/password and try again.")
            return False

        # Login verified — now persist to .env and update globals
        update_credentials_file(new_email, new_password)
        XERO_EMAIL = new_email
        XERO_PASSWORD = new_password
        print("\n✅ Login verified. Scraper credentials updated successfully.")
        return True

    except (asyncio.CancelledError, KeyboardInterrupt, JobCancelledError):
        print("🛑 Authentication cancelled by user")
        return False
    except TimeoutError as e:
        print(f"⏰ Authentication timeout: {e}")
        return False
    except Exception as e:
        print(f"❌ Auth Error: {e}")
        traceback.print_exc()
        return False
    finally:
        builtins.input = original_input
        sys.stdout = original_stdout


def run_sales_workflow(cancel_token: CancellationToken, dry_run=False):
    # CRITICAL: Hook input for scraper OTP
    original_input = builtins.input
    builtins.input = custom_input

    original_stdout = sys.stdout
    sys.stdout = StreamToLogger(logger, logging.INFO, cancel_token)  # Pass token

    try:
        if dry_run: print("🧪 DRY RUN MODE")
        print("=" * 60);
        print("🚀 STARTING SALES WORKFLOW");
        print("=" * 60)

        if cancel_token.is_cancelled(): raise asyncio.CancelledError("Job cancelled")

        progress_tracker.set_stage("Step 1: Collecting IDs")
        manager = XeroTokenManager()
        if not manager.get_valid_token(): raise Exception("❌ Invalid Token")

        last_run = collect_from_xero.get_last_run_date(collect_from_xero.SALES_LAST_RUN_FILE)
        collect_from_xero.collect_sales_ids(manager, last_run)

        ids_all = 'accrec-sales/accrec_ids.txt'
        ids_new = 'accrec-sales/accrec_ids_to_scrape.txt'
        scraped_excel = 'accrec-sales/accrec_invoices_scraped.xlsx'

        target_ids_file = ids_all
        should_scrape = True

        if os.path.exists(ids_new):
            with open(ids_new, 'r') as f:
                count = len([1 for line in f if line.strip()])
            if count > 0:
                target_ids_file = ids_new
                print(f"📊 Mode: UPDATE ({count} new IDs)")
                progress_tracker.set_stage("Step 2: Scraping", count)
            elif last_run:
                should_scrape = False
                print("✅ No new invoices found.")
            else:
                print("📊 Mode: FULL")
                with open(ids_all, 'r') as f:
                    total = len([1 for line in f if line.strip()])
                progress_tracker.set_stage("Step 2: Scraping", total)

        if cancel_token.is_cancelled(): raise asyncio.CancelledError("Job cancelled")

        if should_scrape and not dry_run:
            print("🕷️ Step 2: Scraping...")
            # FIX: Use dummy UUID to satisfy Regex check in scraper
            scraper = XeroAccrecInvoiceScraper(
                ids_file=target_ids_file,
                sample_invoice_url="https://go.xero.com/app/!SK!!q/invoicing/view/00000000-0000-0000-0000-000000000000",
                headless=False
            )
            try:
                scraper.setup_driver()
                if not scraper.check_xero_login():
                    scraper.manual_login_prompt()
                scraper.process_invoices(save_every=10)
            finally:
                scraper.cleanup()
        elif dry_run:
            print("🧪 Dry run: Skipping scrape")
        else:
            print("⏭️ Skipping scrape.")

        if cancel_token.is_cancelled(): raise asyncio.CancelledError("Job cancelled")

        progress_tracker.set_stage("Step 3: Pipeline processing")
        if not os.path.exists(scraped_excel) and not dry_run: raise FileNotFoundError("❌ Scraping output missing")

        if not dry_run:
            pipeline = XeroInvoicePipeline(scraped_excel_path=scraped_excel, invoice_ids_file=ids_all)
            pipeline.run()
            update_specific_run_file(collect_from_xero.SALES_LAST_RUN_FILE)
            return 'xero_invoices_final.xlsx'
        else:
            print("🧪 Dry run complete - no files generated")
            return None

    except (asyncio.CancelledError, KeyboardInterrupt, JobCancelledError):  # Catch interrupts
        print("🛑 Sales workflow cancelled by user")
        # Ensure cleanup is triggered via cancellation token if caught here
        raise asyncio.CancelledError("Job cancelled")
    finally:
        sys.stdout = original_stdout
        builtins.input = original_input


def run_bills_workflow(cancel_token: CancellationToken, dry_run=False):
    # CRITICAL: Hook input
    original_input = builtins.input
    builtins.input = custom_input

    original_stdout = sys.stdout
    sys.stdout = StreamToLogger(logger, logging.INFO, cancel_token)  # Pass token

    try:
        if dry_run: print("🧪 DRY RUN MODE")
        print("=" * 60);
        print("🚀 STARTING BILLS WORKFLOW");
        print("=" * 60)

        if cancel_token.is_cancelled(): raise asyncio.CancelledError("Job cancelled")

        progress_tracker.set_stage("Step 1: Collecting IDs")
        manager = XeroTokenManager()
        if not manager.get_valid_token(): raise Exception("❌ Invalid Token")

        last_run = collect_from_xero.get_last_run_date(collect_from_xero.BILLS_LAST_RUN_FILE)
        collect_from_xero.collect_bills_ids(manager, last_run)

        ids_all = 'accpay-bills/accpay_ids.txt'
        ids_new = 'accpay-bills/accpay_ids_to_scrape.txt'
        scraped_excel = 'accpay-bills/accpay_bills_scraped.xlsx'

        target_ids_file = ids_all
        should_scrape = True

        if os.path.exists(ids_new):
            with open(ids_new, 'r') as f:
                count = len([1 for line in f if line.strip()])
            if count > 0:
                target_ids_file = ids_new
                print(f"📊 Mode: UPDATE ({count} new IDs)")
                progress_tracker.set_stage("Step 2: Scraping", count)
            elif last_run:
                should_scrape = False
                print("✅ No new bills found.")
            else:
                print("📊 Mode: FULL")
                with open(ids_all, 'r') as f:
                    total = len([1 for line in f if line.strip()])
                progress_tracker.set_stage("Step 2: Scraping", total)

        if cancel_token.is_cancelled(): raise asyncio.CancelledError("Job cancelled")

        if should_scrape and not dry_run:
            print("🕷️ Step 2: Scraping...")
            # FIX: Use dummy UUID to satisfy Regex check in scraper
            scraper = XeroAccpayBillScraper(
                ids_file=target_ids_file,
                sample_bill_url="https://go.xero.com/AccountsPayable/View.aspx?InvoiceID=00000000-0000-0000-0000-000000000000",
                headless=False
            )
            try:
                scraper.setup_driver()
                if not scraper.check_xero_login():
                    scraper.manual_login_prompt()
                scraper.process_bills(save_every=10)
            finally:
                scraper.cleanup()
        elif dry_run:
            print("🧪 Dry run: Skipping scrape")
        else:
            print("⏭️ Skipping scrape.")

        if cancel_token.is_cancelled(): raise asyncio.CancelledError("Job cancelled")

        progress_tracker.set_stage("Step 3: Pipeline processing")
        if not os.path.exists(scraped_excel) and not dry_run: raise FileNotFoundError("❌ Scraping output missing")

        if not dry_run:
            pipeline = XeroBillsPipeline(scraped_excel_path=scraped_excel, bill_ids_file=ids_all)
            pipeline.run()
            update_specific_run_file(collect_from_xero.BILLS_LAST_RUN_FILE)
            return 'xero_bills_final.xlsx'
        else:
            print("🧪 Dry run complete - no files generated")
            return None

    except (asyncio.CancelledError, KeyboardInterrupt, JobCancelledError):  # Catch interrupts
        print("🛑 Bills workflow cancelled by user")
        raise asyncio.CancelledError("Job cancelled")
    finally:
        sys.stdout = original_stdout
        builtins.input = original_input


# ==============================================================================
# JOB PROCESSOR (Enhanced)
# ==============================================================================

async def process_job(user_id: int, username: str, job_type: str, update: Update,
                      context: ContextTypes.DEFAULT_TYPE, dry_run=False):
    chat_id = update.effective_chat.id
    cancel_token = CancellationToken()
    global current_log_queue

    active_jobs[user_id] = {
        "task": asyncio.current_task(),
        "type": job_type,
        "start_time": datetime.now(timezone.utc),
        "cancel_token": cancel_token
    }

    status_msg = await context.bot.send_message(
        chat_id=chat_id,
        text=f"🚀 Starting {job_type}{'(DRY RUN)' if dry_run else ''}...\n💡 Use /cancel to stop"
    )

    log_queue = Queue()
    current_log_queue = log_queue  # Track for input flushing
    queue_handler = TelegramQueueHandler(log_queue)
    root_logger = logging.getLogger()
    root_logger.addHandler(queue_handler)
    stop_event = asyncio.Event()
    log_task = asyncio.create_task(
        log_sender_task(context.bot, chat_id, log_queue, stop_event, cancel_token, interval=LOG_BATCH_INTERVAL)
    )

    try:
        await job_queue.start_job(user_id, username, job_type, cancel_token)

        if job_type == "Auth":
            async def auth_job():
                return await to_thread(run_auth_workflow_sync, cancel_token)

            result = await retry_with_backoff(auth_job, cancel_token=cancel_token)
            if result:
                await context.bot.send_message(chat_id=chat_id, text="✅ Authentication Complete!")
            else:
                await context.bot.send_message(chat_id=chat_id, text="⚠️ Authentication incomplete")
        else:
            final_file = None
            if job_type == "Invoices":
                async def invoice_job():
                    return await to_thread(run_sales_workflow, cancel_token, dry_run)

                final_file = await retry_with_backoff(invoice_job, cancel_token=cancel_token)
            else:
                async def bills_job():
                    return await to_thread(run_bills_workflow, cancel_token, dry_run)

                final_file = await retry_with_backoff(bills_job, cancel_token=cancel_token)

            stop_event.set()
            await log_task

            if final_file and os.path.exists(final_file):
                await status_msg.edit_text("✅ Uploading...")
                with open(final_file, 'rb') as f:
                    await context.bot.send_document(
                        chat_id=chat_id,
                        document=f,
                        filename=f"{job_type}_{datetime.now().strftime('%Y%m%d_%H%M')}.xlsx",
                        caption=f"✅ {job_type} completed successfully!"
                    )
            elif dry_run:
                await context.bot.send_message(chat_id=chat_id, text="🧪 Dry run completed - no changes made")
            else:
                await status_msg.edit_text(f"✅ Up to date! No new {job_type.lower()}.")

    except asyncio.CancelledError:
        stop_event.set()
        await log_task
        await context.bot.send_message(chat_id=chat_id, text=f"🛑 {job_type} job cancelled")
    except Exception as e:
        stop_event.set()
        await log_task
        logging.error(f"Failed: {e}")
        await context.bot.send_message(chat_id=chat_id, text=f"❌ Failed: {str(e)[:300]}")
    finally:
        root_logger.removeHandler(queue_handler)
        active_jobs.pop(user_id, None)
        current_log_queue = None

        next_job = await job_queue.finish_job()
        if next_job:
            nid, nname, njtype, nupdate, ncontext = next_job
            await context.bot.send_message(
                chat_id=nupdate.effective_chat.id,
                text=f"✅ Your turn! Starting {njtype}..."
            )
            asyncio.create_task(process_job(nid, nname, njtype, nupdate, ncontext))


# ==============================================================================
# TELEGRAM HANDLERS
# ==============================================================================

def _is_authorized(update: Update) -> bool:
    """Returns True if the user is allowed to use the bot."""
    return not ALLOWED_USER_ID or str(update.effective_user.id) == str(ALLOWED_USER_ID)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not _is_authorized(update):
        return await update.message.reply_text("⛔ Unauthorized user")
    await update.message.reply_text("🤖 *Xero Bot*\nCommands:\n/invoices\n/bills\n/auth\n/cancel\n/status\n/help",
                                    parse_mode='Markdown')


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not _is_authorized(update):
        return await update.message.reply_text("⛔ Unauthorized user")
    help_text = """
📚 *Xero Bot v2.0 - Comprehensive Guide*

*🤖 Core Workflows*
• `/invoices` — Runs the full **Sales (ACCREC)** pipeline.
  1. *Collection:* Fetches Invoice IDs from Xero API.
  2. *Scraping:* Logs into Xero to scrape line items for **new** invoices only.
  3. *Pipeline:* Merges API history + Scraped data -> Generates Excel.
  _Note: If no new invoices are found, scraping is skipped._

• `/bills` — Runs the full **Bills (ACCPAY)** pipeline.
  (Follows the same Collection -> Scraping -> Pipeline process as Invoices).

*🔐 Authentication*
• `/auth` — Update Xero web login credentials (email & password used by the scraper).
  Use this if the bot says "Invalid Token" or login fails.
  _The bot will ask for your Email, Password, and 2FA code interactively in this chat._

*🛠 Utilities & Management*
• `/status` — Shows current queue, active job, and last successful run times.
• `/queue` — Alias for status.
• `/cancel` — Immediately stops your currently running or queued job.
• `/dryrun [invoices|bills]` — Simulates the workflow without opening the browser. Good for testing logic.

*💡 How to handle 2FA*
If the bot asks for a code during a workflow:
1. Look at the chat. It will say "🔑 ACTION REQUIRED".
2. Open your Authenticator App.
3. **Reply** to the bot's message with just the code (e.g., `123456`).

*⚡ Queue System*
• Only one job runs at a time.
• If the bot is busy, your command is added to a **Queue**.
• You will be notified automatically when your job starts.
    """
    await update.message.reply_text(help_text, parse_mode='Markdown')

async def perform_health_check():
    """Check if Xero token is valid"""
    try:
        manager = XeroTokenManager()
        token_valid = manager.get_valid_token()
        return {"token_valid": "✅ Valid" if token_valid else "❌ Invalid"}
    except Exception as e:
        return {"token_valid": f"❌ Error: {str(e)[:50]}"}


async def status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not _is_authorized(update):
        return await update.message.reply_text("⛔ Unauthorized user")
    queue_status = await job_queue.get_queue_status()
    email_status = f"📧 Account: `{XERO_EMAIL}`"
    await update.message.reply_text(f"📊 *Status*\n\n{queue_status}\n\n{email_status}", parse_mode='Markdown')

async def health_check(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not _is_authorized(update):
        return await update.message.reply_text("⛔ Unauthorized user")
    health = await perform_health_check()
    await update.message.reply_text(f"🏥 API: {health['token_valid']}", parse_mode='Markdown')


async def cancel_job(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not _is_authorized(update):
        return await update.message.reply_text("⛔ Unauthorized user")
    user_id = update.effective_user.id
    success, message = await job_queue.cancel_user_job(user_id)
    await update.message.reply_text(f"🛑 {message}")


async def handle_invoices(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await _handle_generic_job(update, context, "Invoices", dry_run=False)


async def handle_bills(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await _handle_generic_job(update, context, "Bills", dry_run=False)


async def handle_auth(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await _handle_generic_job(update, context, "Auth", dry_run=False)


async def handle_dryrun(update: Update, context: ContextTypes.DEFAULT_TYPE):
    args = context.args
    if not args or args[0].lower() not in ['invoices', 'bills']:
        return await update.message.reply_text("Usage: /dryrun invoices OR /dryrun bills")
    job_type = "Invoices" if args[0].lower() == 'invoices' else "Bills"
    await _handle_generic_job(update, context, job_type, dry_run=True)


async def _handle_generic_job(update, context, job_type, dry_run=False):
    if not _is_authorized(update):
        return await update.message.reply_text("⛔ Unauthorized user")

    user_id = update.effective_user.id
    username = update.effective_user.username or update.effective_user.first_name # Capture username
    success, result = await job_queue.add_job(user_id, username, job_type, update, context)

    if not success: return await update.message.reply_text(f"⚠️ {result}")

    if result == "1" and not job_queue.is_busy:
        # Dequeue the item we just pushed, then launch directly
        async with job_queue.lock:
            if job_queue.queue and not job_queue.is_busy:
                job_queue.queue.popleft()
                await update.message.reply_text(f"🚀 Starting {job_type}{'(DRY)' if dry_run else ''}...")
                asyncio.create_task(process_job(user_id, username, job_type, update, context, dry_run))
            else:
                # Another job snuck in between add_job and here — stay queued
                pos = sum(1 for j in job_queue.queue if True)
                await update.message.reply_text(f"⏳ Queued at position {pos}.")
    else:
        await update.message.reply_text(f"⏳ Queued at position {result}.")


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    global waiting_for_input

    if not _is_authorized(update):
        return

    user_id = update.effective_user.id

    # Check if this user is running the current job
    is_job_owner = job_queue.is_busy and job_queue.current_user == user_id

    if waiting_for_input:
        if is_job_owner:
            input_queue.put(update.message.text.strip())
            # Acknowledge receipt
            # await update.message.reply_text("✅")
        else:
            await update.message.reply_text("⚠️ The bot is waiting for input from another user.")
    else:
        # Better fallback: if a job is running, ignore chatty messages unless they look like commands
        if not is_job_owner:
            await update.message.reply_text("🤔 Not sure what you need. Try /start.")


if __name__ == '__main__':
    if not TELEGRAM_BOT_TOKEN or TELEGRAM_BOT_TOKEN == "YOUR_TELEGRAM_BOT_TOKEN_HERE":
        print("❌ TELEGRAM_BOT_TOKEN not set!")
        exit(1)

    print("=" * 60)
    print("🤖 Xero Automation Bot v2.0 - Final")
    print("=" * 60)

    app = ApplicationBuilder().token(TELEGRAM_BOT_TOKEN).build()
    app.add_handler(CommandHandler('start', start))
    app.add_handler(CommandHandler('help', help_command))
    app.add_handler(CommandHandler('status', status))
    app.add_handler(CommandHandler('queue', status))
    app.add_handler(CommandHandler('health', health_check))
    app.add_handler(CommandHandler('cancel', cancel_job))
    app.add_handler(CommandHandler('dryrun', handle_dryrun))
    app.add_handler(CommandHandler('invoices', handle_invoices))
    app.add_handler(CommandHandler('bills', handle_bills))
    app.add_handler(CommandHandler('auth', handle_auth))
    app.add_handler(MessageHandler(filters.TEXT & (~filters.COMMAND), handle_message))

    print("🚀 Bot is now polling...")
    app.run_polling()