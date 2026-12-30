import os
import re
import random
import string
import sys
import tempfile
import time
import requests

from PySide6.QtCore import QObject, Signal, QMetaObject, Qt
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from system.logic.ip_geo import get_ip_geo, apply_ip_geo_cdp, get_ip_geo_from_browser


def _is_frozen():
    return bool(getattr(sys, "frozen", False) or globals().get("__compiled__"))


def _app_base_dir():
    if _is_frozen():
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def _resource_base_dir():
    return os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


APP_BASE_DIR = _app_base_dir()
RESOURCE_BASE_DIR = _resource_base_dir()
BASE_DIR = APP_BASE_DIR
SYSTEM_DIR = os.path.join(APP_BASE_DIR, "system")
RESOURCE_SYSTEM_DIR = os.path.join(RESOURCE_BASE_DIR, "system")
DRIVER_PATH = os.path.join(SYSTEM_DIR, "driver", "chromedriver.exe")
RESOURCE_DRIVER_PATH = os.path.join(RESOURCE_SYSTEM_DIR, "driver", "chromedriver.exe")


def _resolve_driver_path():
    for p in (DRIVER_PATH, RESOURCE_DRIVER_PATH):
        if p and os.path.exists(p):
            return p
    return DRIVER_PATH
NAMES_DIR = os.path.join(RESOURCE_SYSTEM_DIR, "reg_names")
if not os.path.isdir(NAMES_DIR):
    NAMES_DIR = os.path.join(SYSTEM_DIR, "reg_names")
UA_URL = "https://metmengjong.github.io/user-agent/user-agent.txt"
STATUS_TAG = "[CREATE ACC]"


def _tag_status(msg):
    text = str(msg or "").strip()
    if not text:
        return ""
    if text.startswith("["):
        end = text.find("]")
        if 0 < end <= 16:
            text = text[end + 1:].strip()
    return f"{STATUS_TAG} {text}" if text else ""

MONTHS = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
]

PHONE_NUMBER_RULES = {
    "Khmer": {"prefixes": ["010", "093", "012", "070", "011", "016"], "length": 9},
    "USA":   {"prefixes": ["12026", "13037", "14049", "14843"], "length": 11},
    "Thai":  {"prefixes": ["081", "086", "092"], "length": 10},
}

DEFAULT_DEVICE_MODELS = [
    "SM-S928B", "Pixel 8 Pro", "OnePlus 12", "Xiaomi 14 Pro", "Galaxy S24 Ultra",
    "Vivo X100 Pro", "Oppo Find X7 Pro", "Realme GT5 Pro", "Honor Magic6 Pro",
    "Huawei P60 Pro", "Asus ROG Phone 8 Pro", "iPhone 15 Pro Max", "Sony Xperia 1 V",
    "Nothing Phone (2)", "Redmi K70 Pro", "Motorola Edge 50 Ultra",
]


def load_names_from_file(filename):
    path = os.path.join(NAMES_DIR, filename)
    if not os.path.exists(path):
        return []
    with open(path, "r", encoding="utf-8") as f:
        return [line.strip() for line in f if line.strip()]


def load_user_agents_from_file(url="https://metmengjong.github.io/user-agent/user-agent.txt"):
    try:
        resp = requests.get(url, timeout=10)
        if resp.status_code == 200:
            uas = [l.strip() for l in resp.text.splitlines() if l.strip()]
            return uas
    except Exception:
        pass
    return []


def extract_device_model(ua):
    match = re.search(r"\(([^)]+)\)", ua)
    if match:
        parts = match.group(1).split(";")
        keywords = ["SM-", "Pixel", "OnePlus", "Xiaomi", "Galaxy", "Vivo", "Oppo",
                     "Realme", "Honor", "Huawei"]
        for part in parts:
            if any(kw in part for kw in keywords):
                return part.strip()
    return random.choice(DEFAULT_DEVICE_MODELS)


def random_geolocation():
    return random.uniform(-90, 90), random.uniform(-180, 180), random.uniform(5, 100)


def random_timezone():
    zones = [
        "America/New_York", "Europe/London", "Asia/Tokyo", "Australia/Sydney",
        "Africa/Cairo", "America/Los_Angeles", "Europe/Paris", "Asia/Shanghai",
        "America/Chicago", "America/Denver", "America/Toronto", "America/Sao_Paulo",
        "Europe/Berlin", "Europe/Madrid", "Europe/Rome", "Europe/Amsterdam",
        "Asia/Singapore", "Asia/Hong_Kong", "Asia/Seoul", "Asia/Dubai",
        "Asia/Kolkata", "Asia/Bangkok", "Asia/Jakarta", "Asia/Kuala_Lumpur",
        "Asia/Manila", "Asia/Ho_Chi_Minh",
    ]
    return random.choice(zones)


class RegFastWorker(QObject):
    finished = Signal()
    error = Signal(str)
    progress = Signal(str)
    draft_progress = Signal(str, str)
    account_created = Signal(dict)
    driver_ready = Signal(object)

    def __init__(self, config):
        super().__init__()
        self.config = config
        self._stop_flag = False
        self.driver = None
        self._temp_dir = None
        self._fail_reason = ""
        self._draft_emitted = False
        self._succeeded = False
        self._active_draft_id = ""
        self._draft_data = {}

    def stop(self):
        self._stop_flag = True
        if self.driver:
            try:
                QMetaObject.invokeMethod(self.driver.quit, Qt.ConnectionType.QueuedConnection)
            except Exception:
                try:
                    self.driver.quit()
                except Exception:
                    pass

    def _emit(self, msg):
        text = str(msg or "")
        if text.startswith("Error:"):
            self._fail_reason = text
        tagged = _tag_status(text)
        self.progress.emit(tagged)
        if self._active_draft_id:
            self.draft_progress.emit(self._active_draft_id, tagged)

    def _build_draft_account(self, full_name, ip_geo, draft_id, date_create=None,
                             status="Draft (Entering name...)", gender=""):
        return {
            "draft_id": draft_id,
            "is_draft": True,
            "name": full_name,
            "ip_address": (ip_geo or {}).get("ip", ""),
            "location": ", ".join([
                x for x in [(ip_geo or {}).get("city", ""), (ip_geo or {}).get("country", "")] if x
            ]),
            "gender": gender or "",
            "friend_count": "",
            "date_create": date_create or time.strftime("%Y-%m-%d %H:%M:%S"),
            "status": _tag_status(status),
        }

    def run(self):
        try:
            cfg = self.config
            num_loops = cfg.get("num_loops", 1)
            loop_delay = cfg.get("loop_delay", 10)

            for loop_idx in range(num_loops):
                if self._stop_flag:
                    break

                if loop_idx > 0:
                    self._emit(f"Waiting {loop_delay}s before next loop...")
                    time.sleep(loop_delay)

                if self._stop_flag:
                    break

                self._emit(f"Loop {loop_idx + 1}/{num_loops} | Starting...")
                try:
                    self._do_run(loop_idx)
                except Exception as e:
                    self._emit(f"Error: {e}")
                    self.error.emit(str(e))
                finally:
                    self._cleanup_driver()
        except Exception as e:
            self._emit(f"Error: {e}")
            self.error.emit(str(e))
        finally:
            self.finished.emit()

    def _do_run(self, loop_idx=0):
        self._fail_reason = ""
        self._draft_emitted = False
        self._succeeded = False
        self._active_draft_id = ""
        self._draft_data = {}
        try:
            self._do_run_impl(loop_idx)
        except Exception as e:
            self._fail_reason = f"Error: {e}"
            raise
        finally:
            if self._draft_emitted and not self._succeeded:
                reason = (
                    "Stopped by user" if self._stop_flag
                    else (self._fail_reason or "Registration failed before c_user")
                )
                failure_data = dict(self._draft_data or {})
                failure_data.update({
                    "draft_id": self._active_draft_id,
                    "is_draft": False,
                    "status": "Failed",
                    "reason": reason,
                    "gender": (self._draft_data or {}).get("gender") or "",
                    "friend_count": (self._draft_data or {}).get("friend_count") or "",
                })
                self.account_created.emit(failure_data)

    def _do_run_impl(self, loop_idx=0):
        cfg = self.config
        draft_id = f"{loop_idx}_{int(time.time() * 1000)}"
        self._active_draft_id = draft_id
        language = cfg.get("language", "English")
        password_mode = cfg.get("password_mode", "Random")
        manual_password = cfg.get("manual_password", "")
        browser_mode = cfg.get("browser_mode", "Chrome")
        registration_mode = cfg.get("registration_mode", "Phone")
        country = cfg.get("country", "Khmer")
        fix_phone = cfg.get("fix_phone", False)
        custom_prefix = cfg.get("custom_prefix", "")
        random_digits = cfg.get("random_digits", 6)
        email_domains = cfg.get("email_domains", {})

        browser_index = cfg.get("browser_index", 0)

        if self._stop_flag:
            return

        self._emit("Loading user agents...")
        user_agents = load_user_agents_from_file()
        if not user_agents:
            self._emit("Error: No user agents loaded")
            return

        if self._stop_flag:
            return

        self._emit("Loading name lists...")
        suffix = language if language != "Khmer_English" else "KHMER_ENGLISH"
        first_names = load_names_from_file(f"FIRST_NAMES_{suffix}.txt") or ["User"]
        last_names = load_names_from_file(f"LAST_NAMES_{suffix}.txt") or ["Account"]
        first_name = random.choice(first_names)
        last_name = random.choice(last_names)

        draft_data = self._build_draft_account(f"{first_name} {last_name}", None, draft_id, status="Draft / Starting...")
        self._draft_data = draft_data
        self._draft_emitted = True
        self.account_created.emit(dict(draft_data))

        if self._stop_flag:
            return

        GRID_COLUMNS = 5
        self._emit("Launching browser...")
        user_agent = random.choice(user_agents)
        device_model = extract_device_model(user_agent)
        ip_geo = get_ip_geo()
        latitude = (ip_geo or {}).get("latitude")
        longitude = (ip_geo or {}).get("longitude")
        accuracy = (ip_geo or {}).get("accuracy", 50)
        timezone = (ip_geo or {}).get("timezone") or random_timezone()
        lang = (ip_geo or {}).get("locale") or "en-US"
        if latitude is None or longitude is None:
            latitude, longitude, accuracy = random_geolocation()

        self._temp_dir = tempfile.mkdtemp(prefix="reg_fb_")

        win_w, win_h = random.choice([
            (291, 460)
        ])

        row, col = divmod(browser_index, GRID_COLUMNS)

        options = webdriver.ChromeOptions()

        if browser_mode == "Hide":
            options.add_argument("--headless")
            options.add_argument("--disable-gpu")

        options.add_argument("--disable-popup-blocking")
        options.add_argument("--disable-features=IsolateOrigins,site-per-process")
        options.add_argument("--disable-background-timer-throttling")
        options.add_argument("--disable-renderer-backgrounding")
        options.add_argument("--disable-ipc-flooding-protection")
        options.add_argument("--disable-site-isolation-trials")
        options.add_argument("--remote-allow-origins=*")
        options.add_argument("--allow-running-insecure-content")
        options.add_argument("--disable-rtc-smoothness-algorithm")
        options.add_argument("--disable-media-stream")
        options.add_argument("--disable-3d-apis")
        options.add_argument("--force-webrtc-ip-handling-policy=disable_non_proxied_udp")
        options.add_argument("--mute-audio")
        options.add_argument("--no-sandbox")
        options.add_argument("--start-maximized")
        options.add_argument(f"--lang={lang}")
        options.add_argument(f"--user-agent={user_agent}")
        options.add_experimental_option("prefs", {
            "credentials_enable_service": False,
            "profile.password_manager_enabled": False,
        })
        options.add_argument(f"--window-position={col * win_w},{row * win_h}")
        options.add_argument(f"--window-size={win_w},{win_h}")
        options.add_argument("--disable-webrtc")
        options.add_argument("--disable-infobars")
        options.add_argument("--disable-dev-shm-usage")
        options.add_experimental_option("excludeSwitches", ["enable-automation"])
        options.add_experimental_option("useAutomationExtension", False)
        options.add_argument("--app=https://mobile.facebook.com/reg")

        service = Service(executable_path=_resolve_driver_path())
        self.driver = webdriver.Chrome(service=service, options=options)
        try:
            self.driver_ready.emit(self.driver)
        except Exception:
            pass

        try:
            self.driver.execute_cdp_cmd("Page.addScriptToEvaluateOnNewDocument", {
                "source": """
                    Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
                    Object.defineProperty(navigator, 'mediaDevices', { get: () => undefined });
                """
            })
        except Exception:
            pass

        apply_ip_geo_cdp(self.driver, ip_geo)
        if not ip_geo:
            try:
                self.driver.execute_cdp_cmd("Emulation.setGeolocationOverride", {
                    "latitude": latitude, "longitude": longitude, "accuracy": accuracy,
                })
            except Exception:
                pass
            try:
                self.driver.execute_cdp_cmd("Emulation.setTimezoneOverride", {
                    "timezoneId": timezone,
                })
            except Exception:
                pass

        try:
            self.driver.get("https://mobile.facebook.com/reg")
            time.sleep(2)
            bgeo = get_ip_geo_from_browser(self.driver)
            if bgeo:
                ip_geo = bgeo
        except Exception:
            pass

        try:
            self.driver.execute_script(f"document.title = '{device_model}';")
        except Exception:
            pass

        try:
            self.driver.execute_cdp_cmd("Page.addScriptToEvaluateOnNewDocument", {
                "source": """
                    Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
                    Object.defineProperty(navigator, 'languages', { get: () => ['en-US', 'en'] });
                    Object.defineProperty(navigator, 'plugins', { get: () => [1, 2, 3] });
                    const getContext = HTMLCanvasElement.prototype.getContext;
                    HTMLCanvasElement.prototype.getContext = function(type, ...args) {
                        const context = getContext.apply(this, [type, ...args]);
                        if (type === 'webgl' || type === 'experimental-webgl') {
                            const getParameter = context.getParameter;
                            context.getParameter = function(param) {
                                if (param === 37445) return "FakeVendor";
                                if (param === 37446) return "FakeRenderer";
                                return getParameter(param);
                            };
                        }
                        return context;
                    };
                    Object.defineProperty(navigator, 'mediaDevices', {
                        get: () => ({
                            enumerateDevices: async () => [
                                { kind: 'videoinput', label: 'Fake Camera', deviceId: 'camera1' },
                                { kind: 'audioinput', label: 'Fake Microphone', deviceId: 'microphone1' }
                            ]
                        })
                    });
                    Object.defineProperty(RTCPeerConnection.prototype, 'createDataChannel', {
                        value: function() { return {}; }
                    });
                    const originalUserAgent = navigator.userAgent;
                    Object.defineProperty(navigator, 'userAgent', {
                        get: () => originalUserAgent.replace("HeadlessChrome", "Chrome")
                    });
                    Object.defineProperty(navigator, 'hardwareConcurrency', { get: () => 4 });
                    Object.defineProperty(window, 'screen', {
                        get: () => ({
                            width: 1920, height: 1080,
                            availWidth: 1920, availHeight: 1080
                        })
                    });
                """
            })
        except Exception:
            pass

        if self._stop_flag:
            return

        time.sleep(random.uniform(5, 9))

        self._emit("Entering name...")
        prev_draft = dict(self._draft_data or {})
        draft_data = self._build_draft_account(f"{first_name} {last_name}", ip_geo, draft_id)
        if prev_draft.get("friend_count"):
            draft_data["friend_count"] = prev_draft["friend_count"]
        if prev_draft.get("gender"):
            draft_data["gender"] = prev_draft["gender"]
        self._draft_data = draft_data
        self._draft_emitted = True
        self.account_created.emit(dict(draft_data))

        try:
            el = self.driver.find_element(By.XPATH, '//*[@id="firstname_input"]')
            el.send_keys(first_name)
            time.sleep(random.uniform(0.1, 0.3))
        except Exception as e:
            self._emit(f"Error: First name input failed: {e}")
            return

        time.sleep(random.uniform(1, 1))

        try:
            el = self.driver.find_element(By.XPATH, '//*[@id="lastname_input"]')
            el.send_keys(last_name)
            time.sleep(random.uniform(0.1, 0.3))
        except Exception as e:
            self._emit(f"Error: Last name input failed: {e}")
            return

        time.sleep(random.uniform(2, 3))

        self._emit("Clicking Next (1)...")
        try:
            btn = self.driver.find_element(By.XPATH, '//*[@id="mobile-reg-form"]/div[9]/div[2]/button[1]')
            btn.click()
            time.sleep(random.uniform(1, 3))
        except Exception as e:
            self._emit(f"Error: Next button 1 failed: {e}")
            return

        if self._stop_flag:
            return

        time.sleep(random.uniform(3, 3))
        self._emit("Entering DOB...")
        month = random.choice(MONTHS)
        day = random.randint(1, 26)
        year = random.randint(1980, 2005)
        dob = f"{day:02d}/{MONTHS.index(month)+1:02d}/{year}"
        draft_data["date_of_birth"] = dob
        draft_data["status"] = _tag_status("Draft / Registering...")
        self.account_created.emit(dict(draft_data))

        try:
            self.driver.find_element(By.XPATH, '//*[@id="month"]').send_keys(month)
            time.sleep(random.uniform(1, 1))
            self.driver.find_element(By.XPATH, '//*[@id="day"]').send_keys(str(day))
            time.sleep(random.uniform(1, 1))
            self.driver.find_element(By.XPATH, '//*[@id="year"]').send_keys(str(year))
            time.sleep(random.uniform(1, 1))
        except Exception as e:
            self._emit(f"Error: DOB input failed: {e}")
            return

        time.sleep(random.uniform(3, 3))
        self._emit("Clicking Next (2)...")
        try:
            btn = self.driver.find_element(By.XPATH, '//*[@id="mobile-reg-form"]/div[9]/div[2]/button[1]')
            btn.click()
            time.sleep(random.uniform(1, 3))
        except Exception as e:
            self._emit(f"Error: Next button 2 failed: {e}")
            return

        if self._stop_flag:
            return

        phone_number = ""
        email = ""

        if registration_mode == "Phone":
            self._emit("Entering phone number...")
            if fix_phone and custom_prefix:
                suffix = "".join([str(random.randint(0, 9)) for _ in range(random_digits)])
                phone_number = custom_prefix + suffix
            else:
                rules = PHONE_NUMBER_RULES.get(country, PHONE_NUMBER_RULES["Khmer"])
                prefix = random.choice(rules["prefixes"])
                suffix_len = rules["length"] - len(prefix)
                suffix = "".join([str(random.randint(0, 9)) for _ in range(max(0, suffix_len))])
                phone_number = prefix + suffix

            try:
                el = self.driver.find_element(By.XPATH, '//*[@id="contactpoint_step_input"]')
                el.send_keys(phone_number)
                time.sleep(random.uniform(1, 3))
            except Exception as e:
                self._emit(f"Error: Phone input failed: {e}")
                return
        else:
            self._emit("Entering email...")
            try:
                email_btn = self.driver.find_element(By.XPATH, '//*[@id="mobile-reg-form"]/div[11]/div/a[1]')
                email_btn.click()
                time.sleep(random.uniform(1, 3))
            except Exception:
                pass

            domains = ["@gmail.com", "@hotmail.com", "@yahoo.com", "@yandex.com"]
            selected_domain = None
            for d_name, d_flag in email_domains.items():
                if d_flag:
                    selected_domain = f"@{d_name}.com"
                    break
            domain = selected_domain or random.choice(domains)

            rand_first = random.choice(load_names_from_file("FIRST_NAMES_ENGLISH.txt") or ["user"])
            rand_last = random.choice(load_names_from_file("LAST_NAMES_ENGLISH.txt") or ["name"])
            rand_digits = "".join([str(random.randint(0, 9)) for _ in range(5)])
            email = f"{rand_first.lower()}{rand_last.lower()}{rand_digits}{domain}"

            try:
                el = self.driver.find_element(By.XPATH, '//*[@id="contactpoint_step_input"]')
                el.send_keys(email)
                time.sleep(random.uniform(1, 2))
            except Exception as e:
                self._emit(f"Error: Email input failed: {e}")
                return

        draft_data["phone"] = phone_number
        draft_data["email"] = email
        self.account_created.emit(dict(draft_data))

        if self._stop_flag:
            return

        time.sleep(random.uniform(2, 3))
        self._emit("Clicking Next (3)...")
        try:
            btn = self.driver.find_element(By.XPATH, '//*[@id="mobile-reg-form"]/div[9]/div[2]/button[1]')
            btn.click()
            time.sleep(random.uniform(2, 2))
        except Exception as e:
            self._emit(f"Error: Next button 3 failed: {e}")
            return

        time.sleep(random.uniform(3, 3))
        self._emit("Selecting gender...")
        gender = random.choice(["Female", "Male"])
        draft_data["gender"] = gender
        draft_data["friend_count"] = draft_data.get("friend_count") or ""
        self.account_created.emit(dict(draft_data))
        try:
            xpath = '//*[@id="Female"]' if gender == "Female" else '//*[@id="Male"]'
            self.driver.find_element(By.XPATH, xpath).click()
            time.sleep(random.uniform(1, 1))
        except Exception as e:
            self._emit(f"Error: Gender selection failed: {e}")
            return

        time.sleep(random.uniform(3, 3))
        self._emit("Clicking Final Next...")
        try:
            btn = self.driver.find_element(
                By.XPATH,
                '//button[@type="submit" and @value="Next" '
                'and contains(@class, "_54k8") and contains(@data-sigil, "multi_step_next")]'
            )
            btn.click()
            time.sleep(random.uniform(2, 3))
        except Exception as e:
            self._emit(f"Error: Final Next failed: {e}")
            return

        if self._stop_flag:
            return

        self._emit("Setting password...")
        if password_mode == "Manual" and manual_password:
            password = manual_password
        else:
            chars = string.ascii_letters + string.digits + "@$#%"
            password = "".join(random.choice(chars) for _ in range(12))

        draft_data.update({
            "gender": gender,
            "password": password,
        })
        self.account_created.emit(dict(draft_data))

        try:
            el = self.driver.find_element(By.XPATH, '//*[@id="password_step_input"]')
            el.send_keys(password)
            time.sleep(random.uniform(1, 2))
        except Exception as e:
            self._emit(f"Error: Password input failed: {e}")
            return

        time.sleep(random.randint(4, 5))
        self._emit("Submitting...")
        try:
            btn = self.driver.find_element(By.XPATH, '//*[@id="mobile-reg-form"]/div[9]/div[2]/button[4]')
            btn.click()
            time.sleep(30)
        except Exception as e:
            self._emit(f"Error: Final submit failed: {e}")
            return

        if self._stop_flag:
            return

        self._emit("Extracting account data...")
        try:
            time.sleep(random.uniform(1, 1))
            try:
                save_btn = self.driver.find_element(By.XPATH,
                    '/html/body/div[1]/div/div[2]/div[1]/div/div/div/div/div/div[1]/div/div/div/div[3]/div/div/div/div[2]/div/div/div/div[2]/div/div/div[1]/div/div/div/div/div/div/div/div/div/span')
                save_btn.click()
            except Exception:
                self._emit("Error: Reg failed - save button not found")
                return

            cookies_list = self.driver.get_cookies()
            cookies_str = ""
            for c in cookies_list[:-1]:
                cookies_str += c["name"] + "=" + c["value"] + ";"
            if cookies_list:
                cookies_str += cookies_list[-1]["name"] + "=" + cookies_list[-1]["value"]

            uid = ""
            if "c_user=" in cookies_str:
                uid = cookies_str.split("c_user=")[1].split(";")[0]
            else:
                self._emit("Error: Reg failed - no c_user in cookies")
                return

            account_data = dict(draft_data)
            account_data.update({
                "uid": uid,
                "cookie": cookies_str,
                "gender": draft_data.get("gender") or gender,
                "friend_count": draft_data.get("friend_count") or "",
                "is_draft": False,
                "status": "Done",
            })

            self._succeeded = True
            self._emit("Account created!")
            self.account_created.emit(account_data)

        except Exception as e:
            self._emit(f"Error: Cookie extraction failed: {e}")

    def _cleanup_driver(self):
        if self.driver:
            try:
                self.driver.quit()
            except Exception:
                pass
            self.driver = None
        if self._temp_dir:
            try:
                import shutil
                shutil.rmtree(self._temp_dir, ignore_errors=True)
            except Exception:
                pass
            self._temp_dir = None
