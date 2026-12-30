import json
import os
import secrets
import tempfile
import time
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException, NoSuchElementException
from PySide6.QtCore import QObject, Signal, QMetaObject, Qt, Slot

from system.logic import angkorphonesms, yshshopmails
from system.logic.browser import random_line, DEVICE_DIR, DRIVER_PATH, BASE_DIR
from system.logic.chrome_option import build_chrome_options, position_window
from system.logic.checkuid import check_uid, check_uid_health
from system.logic.setup_info import CONTACT_POINTS_URL, remove_pending_contacts, remove_phone_number, add_yandex_contact, enable_2fa, upload_profile_photo, upload_cover_photo
from system.logic.ip_geo import get_ip_geo, apply_ip_geo_cdp, get_ip_geo_from_browser
from system.logic.get_page import inject_cookies

STATUS_TAG = "[VERIFY]"

_CHANGE_PHONE_TRIGGERS = (
    "//*[normalize-space()='Change mobile number or email' or normalize-space()='Change Mobile Number or Email']",
    "//span[normalize-space()='Change phone' or normalize-space()='Change Phone' or normalize-space()='Change contact' or normalize-space()='Change']",
    "//span[normalize-space()='Try another way' or normalize-space()='Try Another Way' or normalize-space()='Add phone' or normalize-space()='Add a phone number' or normalize-space()='Edit']",
    "//button[contains(translate(., 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'change phone') or contains(translate(., 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'try another way')]",
    "//div[@role='button'][contains(translate(., 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'change phone') or contains(translate(., 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'try another way')]",
    "//a[contains(translate(., 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'change phone') or contains(translate(., 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'try another way')]",
    '//*[@id="facebook"]/body/div[4]/div[1]/div/div[2]/div/div/div/div/div/div/div[2]/div[2]/div[3]/div/div/div[2]/div/div[2]/div[1]/div/div[1]/div/div/div',
)

_VERIFY_MARKERS = (
    "confirm your identity", "verify your identity", "security check",
    "enter the code", "didn't get the code", "didn't receive the code",
    "change phone", "change contact", "email or mobile number",
    "add a phone", "add your phone", "try another way",
)

_PHONE_INPUT_XPATHS = (
    '//input[@id=//label[normalize-space()="Email or mobile number"]/@for]',
    '//label[normalize-space()="Email or mobile number"]/preceding::input[1]',
    '//input[@aria-label="Email or mobile number" or @placeholder="Email or mobile number" or @name="contact_point"]',
    '//input[@type="tel" or @inputmode="tel"]',
)

_ADD_BUTTON_XPATHS = (
    "//div[@role='button'][.//span[normalize-space()='Add']]",
    "//span[normalize-space()='Add']",
    "//button[normalize-space()='Add' or normalize-space()='Continue' or normalize-space()='Next']",
    "//div[@role='button'][normalize-space()='Add' or normalize-space()='Continue' or normalize-space()='Next']",
    "//span[normalize-space()='Add']",
    '//*[@id="facebook"]/body/div[4]/div[1]/div/div[2]/div/div/div/div/div/div[2]/div/div[3]/div/div/div/div/div/div[2]/div[2]/div/div/div[1]/div/span/span',
)


def _tag_status(msg):
    text = str(msg or "").strip()
    if not text:
        return ""
    if text.startswith("["):
        end = text.find("]")
        if 0 < end <= 16:
            text = text[end + 1:].strip()
    return f"{STATUS_TAG} {text}" if text else ""


class VerifyNoveryWorker(QObject):
    finished = Signal()
    error = Signal(str)
    progress = Signal(str, int)
    step_done = Signal(int)
    driver_ready = Signal(object)

    def __init__(self, entry, api_key, country, visual_row, enable_2fa=False, remove_old=False, remove_phone=False, add_yandex=False, yandex_user="", yandex_pass="", monitor_index=0, provider="angkorphonesms", service="facebook", upload_profile=False, profile_folder="", chrome_config=None, grid_index=0, debug_dir="", debug_stop_before_rent=False, upload_cover=False, cover_folder=""):
        super().__init__()
        self.entry = entry
        self.api_key = api_key
        self.country = country.lower()
        self.provider = provider
        self.service = service
        self.driver = None
        self._stop_flag = False
        self._visual_row = visual_row
        self._enable_2fa = enable_2fa
        self._remove_old = remove_old
        self._remove_phone = remove_phone
        self._add_yandex = add_yandex
        self._yandex_user = yandex_user
        self._yandex_pass = yandex_pass
        self._monitor_index = monitor_index
        self._ysh_full_data = ""
        self._upload_profile = upload_profile
        self._profile_folder = profile_folder
        self._upload_cover = upload_cover
        self._cover_folder = cover_folder
        self._chrome_config = chrome_config or {}
        self._grid_index = grid_index
        self._old_contact = ""
        self._debug_dir = str(debug_dir or "").strip()
        self._debug_stop_before_rent = bool(debug_stop_before_rent)
        self._debug_step = 0

    def _emit_status(self, msg):
        self.progress.emit(_tag_status(msg), self._visual_row)

    def _safe_get(self, url):
        """Navigate with a bounded wait; stop pending loads instead of hanging."""
        try:
            self.driver.get(url)
            return True
        except TimeoutException:
            try:
                self.driver.execute_script("window.stop();")
            except Exception:
                pass
            return False
        except Exception:
            return False

    def _snap(self, label):
        if not self._debug_dir or not self.driver:
            return
        try:
            os.makedirs(self._debug_dir, exist_ok=True)
            self._debug_step += 1
            slug = "".join(c if c.isalnum() or c in "-_" else "_" for c in str(label))
            base = os.path.join(self._debug_dir, f"{self._debug_step:02d}_{slug}")
            try:
                self.driver.save_screenshot(base + ".png")
            except Exception as exc:
                self._emit_status(f"Debug screenshot failed ({label}): {exc}")
            try:
                with open(base + ".html", "w", encoding="utf-8") as fh:
                    fh.write(self.driver.page_source or "")
            except Exception:
                pass
            try:
                body = (self.driver.find_element(By.TAG_NAME, "body").text or "").strip()
            except Exception:
                body = ""
            self._emit_status(f"Debug {label}: {self.driver.current_url} | {body[:220].replace(chr(10), ' ')}")
        except Exception:
            pass

    def stop(self):
        self._stop_flag = True
        if self.driver:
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

            self._old_contact = (self.entry.get("Phone", "") or "").strip()

            uid = self.entry.get("UID", "").strip()
            if uid:
                self._emit_status("Checking health...")
                health = check_uid_health(uid)
                # Only a definite "Die" aborts here. "Unknown" (e.g. a live account
                # without a profile photo, or a transient Graph error) continues and
                # is decided later by the real browser session.
                if health == "Die":
                    self.entry["Status"] = "Die"
                    self._emit_status("Die")
                    self.finished.emit()
                    return
                if health == "Unknown":
                    self._emit_status("Health check inconclusive - verifying in browser...")

            self._emit_status("Opening browser...")
            profile_dir = tempfile.mkdtemp(prefix="fb_verify_")

            ua = self.entry.get("User-Agents", "").strip() or random_line(
                os.path.join(DEVICE_DIR, "chrome_user-agents.txt")
            )
            if ua:
                self.entry["User-Agents"] = ua
            ip_geo = get_ip_geo()
            lang = (ip_geo or {}).get("locale") or random_line(os.path.join(DEVICE_DIR, "languages.txt"))
            timezone = (ip_geo or {}).get("timezone") or random_line(os.path.join(DEVICE_DIR, "timezones.txt"))

            options = build_chrome_options(
                user_data_dir=profile_dir,
                ua=ua,
                lang=lang,
                timezone=timezone,
                scale_factor=self._chrome_config.get("scale_factor", "0.7"),
            )

            service = Service(executable_path=DRIVER_PATH)
            self.driver = webdriver.Chrome(service=service, options=options)
            try:
                self.driver_ready.emit(self.driver)
            except Exception:
                pass
            try:
                self.driver.set_page_load_timeout(45)
            except Exception:
                pass
            apply_ip_geo_cdp(self.driver, ip_geo)
            wait = WebDriverWait(self.driver, 15)

            self._emit_status("Injecting cookies...")
            self._safe_get("https://facebook.com")
            time.sleep(2)
            bgeo = get_ip_geo_from_browser(self.driver)
            if bgeo:
                apply_ip_geo_cdp(self.driver, bgeo)
                self.entry["IP address"] = bgeo.get("ip", "") or self.entry.get("IP address", "")
                loc = ", ".join([x for x in [bgeo.get("city", ""), bgeo.get("country", "")] if x])
                self.entry["Location"] = loc or self.entry.get("Location", "")
                self.step_done.emit(self._visual_row)

            inject_res = inject_cookies(
                self.driver, cookie_raw, log=self._emit_status,
                stop_flag=lambda: self._stop_flag,
            )
            if not inject_res.get("ok"):
                self._emit_status(
                    f"Cookie inject incomplete: missing={inject_res.get('missing')} "
                    f"injected={inject_res.get('injected')}/{inject_res.get('total')} "
                    f"attempts={inject_res.get('attempts')}"
                )
                self._snap("cookie_inject_incomplete")

            self._safe_get("https://facebook.com")
            try:
                position_window(
                    self.driver,
                    self._grid_index,
                    grid_columns=int(self._chrome_config.get("grid_columns", 4)),
                    monitor_index=self._monitor_index,
                )
            except Exception:
                pass
            self._snap("after_cookie_inject")

            if self._stop_flag:
                self.finished.emit()
                return

            self._emit_status("Progress...")
            self._step_click_no_code()
            self._snap("after_click_no_code")
            if self._stop_flag:
                self.finished.emit()
                return

            # 282 "confirm you're human" checkpoint: not a phone verification page and
            # cannot be solved here - it must be unlocked with the UNLOCK 282 task first.
            if self._is_282_checkpoint():
                self._emit_status("Still 282")
                self._emit_status("Checkpoint 282 (confirm you're human) - unlock it with UNLOCK 282 first")
                self.entry["Status"] = "Still 282"
                self.entry["Reason"] = "Checkpoint 282 (confirm you're human) - run UNLOCK 282 first"
                self._snap("checkpoint_282")
                self._quit_driver()
                self.finished.emit()
                return

            if self._needs_phone_verification():
                self._emit_status("Renting phone number...")
                try:
                    order_id, phone = self._step_rent_and_input_phone()
                except Exception as exc:
                    msg = str(exc).splitlines()[0][:140] if str(exc) else type(exc).__name__
                    self._emit_status(f"Phone verification input not found: {msg}")
                    self._snap("phone_input_failed")
                    self._quit_driver()
                    self.finished.emit()
                    return
                if order_id is None:
                    self.finished.emit()
                    return
                self.entry["Phone"] = phone
                if self._stop_flag:
                    self.finished.emit()
                    return

                self._emit_status("Waiting for SMS code...")
                sms_ok = self._step_wait_sms_and_continue(order_id)

                if not sms_ok:
                    self.entry["Phone"] = ""
                    self.entry["Status"] = "Verify Fail"
                    self._emit_status("Verify Fail")
                    self._quit_driver()
                    self.finished.emit()
                    return
            else:
                self._emit_status("No verification required")

            if self._stop_flag:
                self.finished.emit()
                return

            if self._enable_2fa:
                ok = enable_2fa(self.driver, self._emit_status, lambda: self._stop_flag, self.entry)
                if ok:
                    self._emit_status("2FA enabled")
                else:
                    self._emit_status("2FA enable failed")
                self.step_done.emit(self._visual_row)

            if self._stop_flag:
                self.finished.emit()
                return

            need_contact_points = self._add_yandex or self._remove_old or self._remove_phone
            if need_contact_points:
                self._emit_status("Navigating to contact points...")
                self.driver.get(CONTACT_POINTS_URL)
                time.sleep(5)

                if self._stop_flag:
                    self.finished.emit()
                    return

                if self._add_yandex and self._yandex_user and self._yandex_pass:
                    self._emit_status("Adding Yandex email...")
                    add_yandex_contact(self.driver, self._emit_status, lambda: self._stop_flag,
                                      self._yandex_user, self._yandex_pass, self.entry)
                    self.step_done.emit(self._visual_row)

                if self._stop_flag:
                    self.finished.emit()
                    return

                if self._remove_old:
                    remove_pending_contacts(self.driver, self._emit_status, lambda: self._stop_flag)
                    old_contact = self._old_contact or (self.entry.get("Phone", "") or "").strip()
                    if old_contact:
                        self._emit_status(f"Removing old contact {old_contact}...")
                        if remove_phone_number(self.driver, self._emit_status, lambda: self._stop_flag, old_contact):
                            # The "old contact" often IS the value stored in Phone (an email or a
                            # number); clear it so the remove_phone step does not delete it twice.
                            if str(self.entry.get("Phone", "") or "").strip() == old_contact:
                                self.entry["Phone"] = ""
                    self.step_done.emit(self._visual_row)

                if self._stop_flag:
                    self.finished.emit()
                    return

                if self._remove_phone:
                    phone = self.entry.get("Phone", "")
                    if phone:
                        if remove_phone_number(self.driver, self._emit_status, lambda: self._stop_flag, phone):
                            self.entry["Phone"] = ""
                    self.step_done.emit(self._visual_row)

            if self._stop_flag:
                self.finished.emit()
                return

            if self._upload_profile and self._profile_folder:
                try:
                    upload_profile_photo(self.driver, self._emit_status, lambda: self._stop_flag, self._profile_folder)
                    self.step_done.emit(self._visual_row)
                except Exception as e:
                    self._emit_status(f"Profile upload error: {e}")
                self._snap("after_profile_upload")

            if self._stop_flag:
                self.finished.emit()
                return

            if self._upload_cover and self._cover_folder:
                try:
                    upload_cover_photo(self.driver, self._emit_status, lambda: self._stop_flag, self._cover_folder, snap=self._snap)
                    self.step_done.emit(self._visual_row)
                except Exception as e:
                    self._emit_status(f"Cover upload error: {e}")
                self._snap("after_cover_upload")

            self._emit_status("Checking account health...")
            self._safe_get("https://web.facebook.com/me")
            time.sleep(2)
            result = check_uid_health(uid) if uid else "Live"
            if result == "Unknown":
                # Graph can't tell (no profile photo / temporary error): trust the
                # browser session we are holding right now.
                result = "Live" if self._browser_session_alive() else "Die"
            self._emit_status(result)

            self._quit_driver()
            self.finished.emit()
        except Exception:
            if not self._stop_flag:
                import traceback
                self.error.emit(traceback.format_exc())
            self._quit_driver()
            self.finished.emit()

    def _browser_session_alive(self):
        """True when the current browser session still holds a logged-in Facebook session."""
        try:
            cookies = self.driver.get_cookies() or []
        except Exception:
            return False
        names = {str(c.get("name")) for c in cookies if isinstance(c, dict)}
        if not {"c_user", "xs"}.issubset(names):
            return False
        try:
            url = str(self.driver.current_url or "").lower()
        except Exception:
            url = ""
        if any(m in url for m in ("/login", "checkpoint", "recover", "two_step_verification")):
            return False
        return True

    def _is_282_checkpoint(self):
        """True on the 'confirm you're human to use your account' (282) checkpoint page."""
        try:
            body = (self.driver.find_element(By.TAG_NAME, "body").text or "").lower()
        except Exception:
            body = ""
        markers = (
            "confirm you're human", "confirm you\u2019re human",
            "you're human to use your account", "you\u2019re human to use your account",
            "confirm you are human",
        )
        if not any(m in body for m in markers):
            return False
        # A phone/contact entry page is handled by the phone-verification flow instead.
        try:
            if self.driver.find_elements(
                By.XPATH,
                "//input[@type='tel' or @inputmode='tel' or @name='contact_point' "
                "or @autocomplete='one-time-code']",
            ):
                return False
        except Exception:
            pass
        return True

    def _needs_phone_verification(self):
        try:
            if self._is_282_checkpoint():
                return False
            url = (self.driver.current_url or "").lower()
            try:
                body = (self.driver.find_element(By.TAG_NAME, "body").text or "").lower()
            except Exception:
                body = ""
            if any(word in url for word in ("checkpoint", "security", "identity")):
                # A checkpoint only counts as phone verification when the page really
                # asks for a phone / contact / OTP (a bare "checkpoint" URL alone used
                # to rent a number for pages like the 282 human-checkpoint).
                phone_markers = (
                    "enter the code", "didn't get the code", "didn't receive the code",
                    "didn\u2019t get the code", "didn\u2019t receive the code",
                    "change phone", "change mobile", "change contact",
                    "email or mobile number", "add a phone", "add your phone",
                    "try another way",
                )
                return any(m in body for m in phone_markers)
            return any(marker in body for marker in _VERIFY_MARKERS)
        except Exception:
            return False

    def _safe_click(self, el):
        try:
            el.click()
            return
        except Exception:
            self.driver.execute_script("arguments[0].click();", el)

    def _step_click_no_code(self):
        try:
            el = self._find_first((
                "//span[normalize-space()=\"I didn't get the code\"]",
                "//*[normalize-space()=\"I didn't receive the code\" or normalize-space()=\"Didn't receive the code?\"]",
            ), EC.element_to_be_clickable, timeout=10)
            self._safe_click(el)
            time.sleep(5)
        except TimeoutException:
            pass

    def _find_first(self, xpaths, condition, timeout=15):
        def _locate(driver):
            for xpath in xpaths:
                try:
                    elements = driver.find_elements(By.XPATH, xpath)
                except Exception:
                    continue
                for el in elements:
                    try:
                        if condition is EC.element_to_be_clickable:
                            if el.is_displayed() and el.is_enabled():
                                return el
                        elif condition is EC.visibility_of_element_located:
                            if el.is_displayed():
                                return el
                        elif el:
                            return el
                    except Exception:
                        continue
            return False
        return WebDriverWait(self.driver, timeout).until(_locate)

    def _step_rent_and_input_phone(self):
        try:
            self._find_first(_PHONE_INPUT_XPATHS, EC.presence_of_element_located, timeout=5)
        except TimeoutException:
            try:
                el = self._find_first(_CHANGE_PHONE_TRIGGERS, EC.element_to_be_clickable, timeout=15)
            except TimeoutException:
                self._snap("change_phone_not_found")
                raise Exception("Could not find change phone input")
            self._snap("before_change_phone_click")
            self._safe_click(el)
            time.sleep(3)
            try:
                self._find_first(_PHONE_INPUT_XPATHS, EC.presence_of_element_located, timeout=10)
            except TimeoutException:
                self._snap("phone_input_not_found")
                raise Exception("Could not find change phone input")

        self._snap("phone_input_ready")
        if self._debug_stop_before_rent:
            self._emit_status("Debug stop before renting phone")
            return None, None

        if self.provider == "yshshopmails":
            order_id, ident = yshshopmails.rent_number(self.api_key, service=self.service)
            self._ysh_full_data = ident
            phone = ident.split("|")[0].strip()
        else:
            order_id, phone = angkorphonesms.rent_number(self.api_key, country=self.country)

        phone_input = self._find_first(_PHONE_INPUT_XPATHS, EC.presence_of_element_located, timeout=10)
        phone_input.clear()
        phone_input.send_keys(phone)
        time.sleep(2)

        try:
            add_btn = self._find_first(_ADD_BUTTON_XPATHS, EC.element_to_be_clickable, timeout=10)
        except TimeoutException:
            raise Exception("Could not find add phone button")
        self._safe_click(add_btn)
        time.sleep(3)
        self._snap("after_phone_submit")

        return order_id, phone

    def _step_wait_sms_and_continue(self, order_id):
        if self.provider == "yshshopmails":
            self._emit_status("Checking OTP...")
            if self.service in ("hotmailnew", "outlooknew", "hotmailtrust", "outlooktrust"):
                sms = yshshopmails.get_code_oath2(self._ysh_full_data, log=self._emit_status)
            else:
                sms = yshshopmails.wait_for_sms(self.api_key, order_id, log=self._emit_status)
        else:
            sms = angkorphonesms.wait_for_sms(self.api_key, order_id)
        if not sms:
            self._emit_status("OTP not received")
            return False

        self._emit_status(f"OTP received: {sms}")
        try:
            otp_input = self._find_first((
                "//input[@maxlength='5']",
                "//input[@autocomplete='one-time-code']",
                "//input[@maxlength='6' or @maxlength='8']",
            ), EC.presence_of_element_located, timeout=10)
            otp_input.clear()
            otp_input.send_keys(sms)
            time.sleep(1)
        except TimeoutException:
            self._emit_status("Failed to enter OTP")
            return False

        try:
            continue_btn = WebDriverWait(self.driver, 10).until(
                EC.element_to_be_clickable(
                    (By.XPATH, "//span[normalize-space()='Continue']")
                )
            )
            self._safe_click(continue_btn)
            time.sleep(5)
        except TimeoutException:
            pass

        return True

    def _parse_cookies(self, raw):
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
