import os
import re
import tempfile
import time
import pyotp
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException
from PySide6.QtCore import Qt, QObject, Signal, QMetaObject, Slot

from system.logic.browser import random_line, normalize_2fa_secret, DEVICE_DIR, DRIVER_PATH, BASE_DIR
from system.logic.chrome_option import build_chrome_options, position_window
from system.logic.ip_geo import get_ip_geo, apply_ip_geo_cdp
from system.logic.get_page import inject_cookies


def enable_2fa(driver, emit_status, stop_flag, entry):
    TWO_FACTOR_URL = "https://accountscenter.facebook.com/password_and_security/two_factor"
    emit_status("Enabling 2FA...")

    driver.get(TWO_FACTOR_URL)
    time.sleep(5)

    if stop_flag():
        return False

    emit_status("Looking for Facebook in 2FA settings...")
    try:
        fb_option = WebDriverWait(driver, 10).until(
            EC.element_to_be_clickable((By.XPATH, "//div[normalize-space()='Facebook']/ancestor::div[@role='button']"))
        )
        driver.execute_script("arguments[0].click();", fb_option)
        time.sleep(3)
    except TimeoutException:
        emit_status("Could not find Facebook 2FA option")
        return False

    if stop_flag():
        return False

    # ---------- Try to enter password (optional step) ----------
    pwd_entered = False
    try:
        pwd_input = WebDriverWait(driver, 5).until(
            EC.presence_of_element_located((By.XPATH, "//label[text()='Password']/preceding::input[1]"))
        )
        pwd = entry.get("Password", "")
        if pwd:
            emit_status("Entering password...")
            pwd_input.send_keys(pwd)
            time.sleep(1)
            try:
                continue_btn = driver.find_element(
                    By.XPATH,
                    "//div[@role='button']//span[normalize-space()='Continue']/ancestor::div[@role='button']"
                )
                driver.execute_script("arguments[0].click();", continue_btn)
                time.sleep(3)
            except Exception:
                pass
            pwd_entered = True
    except TimeoutException:
        # Password form not found — skip straight to continue_btn2
        emit_status("Password form not found, skipping...")

    if stop_flag():
        return False

    # ---------- Always try continue_btn2 (needed whether or not password was entered) ----------
    try:
        continue_btn2 = WebDriverWait(driver, 5).until(
            EC.element_to_be_clickable(
                (By.XPATH,
                 "//div[@role='button']//span[normalize-space()='Continue']/ancestor::div[@role='button']")
            )
        )
        driver.execute_script("arguments[0].click();", continue_btn2)
        emit_status("Continue clicked")
        time.sleep(3)
    except Exception:
        if pwd_entered:
            emit_status("No further Continue button found")
        else:
            emit_status("No Continue button found")

    if stop_flag():
        return False

    # ========== STEP 1: Click Copy key ==========
    emit_status("Getting 2FA key...")
    try:
        copy_btn = WebDriverWait(driver, 10).until(
            EC.element_to_be_clickable((By.XPATH, "//div[@role='button' and normalize-space()='Copy key']"))
        )
        driver.execute_script("arguments[0].click();", copy_btn)
        emit_status("Copy key clicked")
        time.sleep(2)
    except TimeoutException:
        emit_status("Could not find Copy key button")
        return False

    if stop_flag():
        return False

    # ========== STEP 2: Extract key from PAGE ==========
    emit_status("Extracting 2FA key from page...")
    key = None

    try:
        page_text = driver.find_element(By.TAG_NAME, "body").text
        matches = re.findall(
            r'([A-Z2-7]{4}\s[A-Z2-7]{4}\s[A-Z2-7]{4}\s[A-Z2-7]{4}\s[A-Z2-7]{4}\s[A-Z2-7]{4}\s[A-Z2-7]{4}\s[A-Z2-7]{4})',
            page_text
        )
        if matches:
            key = matches[0].replace(" ", "")
            emit_status(f"Found key on page: {key[:8]}...")
    except Exception as e:
        emit_status(f"Page extraction failed: {str(e)}")

    if not key:
        try:
            elements = driver.find_elements(By.XPATH, "//div[contains(@class, 'copy')]//following::div[1]")
            for elem in elements:
                text = elem.text.strip()
                clean = text.replace(" ", "")
                if len(clean) == 32 and re.match(r'^[A-Z2-7]{32}$', clean):
                    key = clean
                    emit_status(f"Found key in element: {key[:8]}...")
                    break
        except:
            pass

    if key and len(key) == 32:
        entry["2FA"] = key
        emit_status(f"2FA key saved to table: {key[:8]}...")
    else:
        emit_status(f"Could not get valid 2FA key")
        return False

    if stop_flag():
        return False

    # ========== STEP 3: Click "Enter code" ==========
    emit_status("Clicking Enter code...")
    try:
        enter_code_btn = WebDriverWait(driver, 10).until(
            EC.element_to_be_clickable((By.XPATH, "//div[@role='button' and normalize-space()='Enter code']"))
        )
        driver.execute_script("arguments[0].click();", enter_code_btn)
        emit_status("Enter code clicked")
        time.sleep(3)
    except TimeoutException:
        emit_status("Could not find Enter code button")
        return False

    if stop_flag():
        return False

    # ========== STEP 4: Generate and enter OTP ==========
    try:
        emit_status("Entering OTP code...")

        code_inputs = driver.find_elements(By.XPATH, "//input[@type='text' and @maxlength='6']")

        if not code_inputs or len(code_inputs) < 6:
            code_input = WebDriverWait(driver, 5).until(
                EC.presence_of_element_located(
                    (By.XPATH, "//label[normalize-space()='Enter code']/preceding-sibling::input")
                )
            )
            code_inputs = [code_input]

        secret = entry.get("2FA", "")
        if not secret:
            emit_status("No 2FA secret found")
            return False

        totp = pyotp.TOTP(normalize_2fa_secret(secret))
        code = totp.now()
        emit_status(f"Generated OTP: {code}")

        if len(code_inputs) >= 6:
            for i, input_box in enumerate(code_inputs[:6]):
                input_box.clear()
                input_box.send_keys(code[i])
                time.sleep(0.1)
        else:
            code_inputs[0].clear()
            code_inputs[0].send_keys(code)

        time.sleep(1)

        try:
            next_btn = WebDriverWait(driver, 5).until(
                EC.element_to_be_clickable(
                    (By.XPATH,
                     "//div[@role='button']//span[normalize-space()='Next']/ancestor::div[@role='button']")
                )
            )
            driver.execute_script("arguments[0].click();", next_btn)
            emit_status("Next clicked")
        except:
            try:
                confirm_btn = WebDriverWait(driver, 5).until(
                    EC.element_to_be_clickable(
                        (By.XPATH,
                         "//div[@role='button']//span[normalize-space()='Confirm']/ancestor::div[@role='button']")
                    )
                )
                driver.execute_script("arguments[0].click();", confirm_btn)
                emit_status("Confirm clicked")
            except:
                if len(code_inputs) >= 6:
                    code_inputs[-1].send_keys("\n")
                else:
                    code_inputs[0].send_keys("\n")
                emit_status("Pressed Enter")

        time.sleep(3)

        emit_status("2FA enabled successfully!")
        return True

    except Exception as e:
        emit_status(f"Error: {str(e)}")
        return False
    
class Enable2FAWorker(QObject):
    finished = Signal()
    error = Signal(str)
    progress = Signal(str, int)
    driver_ready = Signal(object)

    def __init__(self, entry, visual_row):
        super().__init__()
        self.entry = entry
        self._visual_row = visual_row
        self.driver = None
        self._stop_flag = False

    def _emit_status(self, msg):
        self.progress.emit(msg, self._visual_row)

    def stop(self):
        self._stop_flag = True
        QMetaObject.invokeMethod(self, "_quit_driver", Qt.ConnectionType.QueuedConnection)

    @Slot()
    def _quit_driver(self):
        if self.driver:
            try:
                self.driver.quit()
            except Exception:
                pass
            self.driver = None

    def run(self):
        try:
            cookie_raw = self.entry.get("Cookie", "").strip()
            if not cookie_raw:
                self.error.emit("No cookie data for this account.")
                self.finished.emit()
                return

            self._emit_status("Opening browser...")
            profile_dir = tempfile.mkdtemp(prefix="fb_2fa_")

            ua = self.entry.get("User-Agents", "").strip() or random_line(
                os.path.join(DEVICE_DIR, "chrome_user-agents.txt")
            )
            ip_geo = get_ip_geo()
            lang = (ip_geo or {}).get("locale") or random_line(os.path.join(DEVICE_DIR, "languages.txt"))
            timezone = (ip_geo or {}).get("timezone") or random_line(os.path.join(DEVICE_DIR, "timezones.txt"))

            options = build_chrome_options(
                user_data_dir=profile_dir,
                ua=ua,
                lang=lang,
                timezone=timezone,
            )

            service = Service(executable_path=DRIVER_PATH)
            self.driver = webdriver.Chrome(service=service, options=options)
            try:
                self.driver_ready.emit(self.driver)
            except Exception:
                pass
            apply_ip_geo_cdp(self.driver, ip_geo)

            self._emit_status("Injecting cookies...")
            self.driver.get("https://facebook.com")
            time.sleep(2)

            inject_res = inject_cookies(
                self.driver, cookie_raw, log=self._emit_status,
                stop_flag=lambda: self._stop_flag,
            )
            if not inject_res.get("ok"):
                self._emit_status(
                    f"Cookie inject incomplete: missing={inject_res.get('missing')} "
                    f"injected={inject_res.get('injected')}/{inject_res.get('total')}"
                )

            if self._stop_flag:
                self.finished.emit()
                return

            self.driver.get("https://facebook.com")
            time.sleep(2)

            if self._stop_flag:
                self.finished.emit()
                return

            result = enable_2fa(self.driver, self._emit_status, lambda: self._stop_flag, self.entry)

            if self._stop_flag:
                self.finished.emit()
                return

            if result:
                self._emit_status("2FA enabled successfully")
            else:
                self._emit_status("2FA enable failed")

            self._quit_driver()
            self.finished.emit()
        except Exception:
            if not self._stop_flag:
                import traceback
                self.error.emit(traceback.format_exc())
            self._quit_driver()
            self.finished.emit()

    def _parse_cookies(self, raw):
        import json
        raw = raw.strip()
        if raw.startswith("["):
            try:
                return json.loads(raw)
            except json.JSONDecodeError:
                pass
        if "\n" in raw:
            return self._parse_netscape(raw)
        return self._parse_semicolon(raw)

    def _parse_semicolon(self, raw):
        cookies = []
        for pair in raw.split(";"):
            pair = pair.strip()
            if "=" not in pair:
                continue
            name, value = pair.split("=", 1)
            cookies.append({
                "name": name.strip(),
                "value": value.strip(),
                "domain": ".facebook.com",
                "path": "/",
                "secure": True,
                "httpOnly": False,
                "sameSite": "Lax",
            })
        return cookies

    def _parse_netscape(self, raw):
        cookies = []
        for line in raw.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split("\t")
            if len(parts) >= 7:
                domain, _, path, secure, expires, name, value = parts[:7]
                cookies.append({
                    "name": name,
                    "value": value,
                    "domain": domain,
                    "path": path,
                    "secure": secure.upper() == "TRUE",
                    "httpOnly": False,
                    "sameSite": "Lax",
                })
        return cookies