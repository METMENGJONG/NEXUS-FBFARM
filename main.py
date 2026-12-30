import sys, json, os, pyotp, shutil, tempfile, time, psutil, socket, random, re
from urllib.parse import quote
from system.logic.chromedriver_update import get_version, update
from PySide6.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QPushButton,
    QMessageBox, QHBoxLayout, QGridLayout, QTableWidget,
    QFileDialog,
    QTableWidgetItem, QHeaderView, QLabel, QDialog, QTextEdit,
    QCheckBox, QGroupBox, QComboBox, QInputDialog, QLineEdit, QMenu,
    QProgressDialog, QFrame, QSpinBox, QLayout, QStackedWidget, QSizePolicy,
    QScrollArea,
)
from PySide6.QtCore import (
    Qt, QSize, QRect, QThread, Signal, QObject, QTimer, QPropertyAnimation,
    QVariantAnimation, QEasingCurve, Property, QEvent,
)
from PySide6.QtGui import QIcon, QPainter, QColor, QFont, QPen
from gui.style import DARK_STYLE, LIGHT_STYLE
from system.logic.chrome_option import build_chrome_options, position_window
from system.logic.browser import random_line, normalize_2fa_secret, read_facebook_name, is_placeholder_facebook_name, DEVICE_DIR, DRIVER_PATH, resolve_device_dir, resolve_driver_path
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.common.exceptions import (
    ElementClickInterceptedException,
    InvalidSessionIdException,
    NoSuchElementException,
    NoSuchWindowException,
    StaleElementReferenceException,
    TimeoutException,
    WebDriverException,
)
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from system.logic.checkuid import check_uid, check_uid_health
from system.logic import angkorphonesms, yshshopmails
from system.logic import yandex_mail
from system.logic import verify_novery as vn
from system.logic import setup_info as si
from system.logic.enable_2fa import Enable2FAWorker
from system.logic.reg_fast import RegFastWorker
from system.logic.active_account import ActiveAccountWorker, ActiveAccountDialog
from system.logic.auto_login import AutoLoginWorker
from system.logic.get_page import (
    AVATAR_SELECTORS,
    MENU_CONTAINER_SELECTORS,
    SEE_ALL_TEXT,
    GetPageWorker,
    extract_pid_from_url,
    inject_cookies as inject_facebook_cookies,
)
from system.logic.post_reel import PostReelWorker
from system.logic.post_image import PostImageWorker
from system.logic.check_page import CheckPageWorker
from system.logic.create_page_worker import (
    AutoCreatePageDialog,
    CreatePageWorker,
    DEFAULT_CREATE_PAGE_CONFIG,
    normalize_create_page_config,
)
from system.logic.ip_geo import get_ip_geo, apply_ip_geo_cdp, get_ip_geo_from_browser
from system.logic.unlock_282_worker import Unlock282Worker, DEFAULT_UNLOCK_282_UA_URL
from system.logic.primary_location import PrimaryLocationWorker
from system.logic.run_log import LOG_PATH as RUN_LOG_PATH, append_run_log
from system.logic.chrome_manager import ChromeManagerDialog, track_driver, find_driver_hwnd
from system.logic.batch_run_worker import (
    BatchRunWorker,
    ON_ERROR_VALUES as BATCH_ON_ERROR_VALUES,
    TASK_LABELS as BATCH_TASK_LABELS,
    TASK_ORDER as BATCH_TASK_ORDER,
)
from system.logic import app_update

APP_VERSION = app_update.APP_VERSION
APP_BASE_DIR = app_update.app_base_dir()
DATA_DIR = os.path.join(APP_BASE_DIR, "accounts")
CONFIG_DIR = os.path.join(APP_BASE_DIR, "config")
CONFIG_FILE = os.path.join(CONFIG_DIR, "setting.json")
APP_UPDATE_OWNER = os.environ.get("NEXUS_GITHUB_OWNER", app_update.GITHUB_OWNER)
APP_UPDATE_REPO = os.environ.get("NEXUS_GITHUB_REPO", app_update.GITHUB_REPO)

FB_COLUMNS = [
    "#", "Name", "UID", "Password", "2FA",
    "Page", "Friend", "IP address", "Location", "Primary location",
    "Gender", "Date of birth", "date create",
    "Mail", "Passwordmail", "Phone", "Cookie", "User-Agents",
    "Status",
]
TABLE_KEYS = list(FB_COLUMNS)
COPY_KEYS = TABLE_KEYS[:-1]
IMPORT_KEYS = TABLE_KEYS[1:-1]

COL_NUM = FB_COLUMNS.index("#")
COL_NAME = FB_COLUMNS.index("Name")
COL_UID = FB_COLUMNS.index("UID")
COL_PASSWORD = FB_COLUMNS.index("Password")
COL_2FA = FB_COLUMNS.index("2FA")
COL_PAGE = FB_COLUMNS.index("Page")
COL_FRIEND_COUNT = FB_COLUMNS.index("Friend")
COL_FRIEND = COL_FRIEND_COUNT
COL_IP = FB_COLUMNS.index("IP address")
COL_IP_ADDRESS = COL_IP
COL_LOCATION = FB_COLUMNS.index("Location")
COL_PRIMARY_LOCATION = FB_COLUMNS.index("Primary location")
COL_GENDER = FB_COLUMNS.index("Gender")
COL_DOB = FB_COLUMNS.index("Date of birth")
COL_DATE_CREATE = FB_COLUMNS.index("date create")
COL_MAIL = FB_COLUMNS.index("Mail")
COL_PASSWORDMAIL = FB_COLUMNS.index("Passwordmail")
COL_PHONE = FB_COLUMNS.index("Phone")
COL_COOKIE = FB_COLUMNS.index("Cookie")
COL_USER_AGENT = FB_COLUMNS.index("User-Agents")
COL_STATUS = FB_COLUMNS.index("Status")
LAST_FB_COL = len(FB_COLUMNS) - 1

STATUS_COL = TABLE_KEYS.index("Status")
WORKER_STATUS_TAGS = {
    "verify": "[VERIFY]",
    "setup": "[SETUP]",
    "login": "[LOGIN]",
    "unlock_282": "[UNLOCK 282]",
    "create_acc": "[CREATE ACC]",
    "active": "[ACTIVE]",
    "post_reel": "[POST REEL]",
    "create_page": "[CREATE PAGE]",
    "batch": "[BATCH]",
    "location": "[LOCATION]",
}
ALL_WORKER_STATUS_TAGS = tuple(WORKER_STATUS_TAGS.values())
UNLOCK_282_TERMINAL_STATUSES = {
    "Live", "Still 282", "Photo Upload Needed", "Session Expired",
    "No Cookie", "Stopped", "Error",
}
PHONE_COL = TABLE_KEYS.index("Phone")
UID_COL = COL_UID
MAIL_COL = TABLE_KEYS.index("Mail")
DEFAULT_IMPORT_COLUMNS = [IMPORT_KEYS.index(k) for k in ("Name", "UID", "Password", "2FA", "Mail")]

TABLE_KEYS_PAGE = [
    "#", "Facebook (admin)", "PID", "Page Name", "Path Video",
    "Path Image", "hashtag", "Note", "Monetization", "Last Avtivity",
    "Reach", "Description",
]
PAGE_SEARCH_COLS = [1, 2, 3]  # facebook (admin), PID, Page Name

# pages[] rows are stored with lower-case keys ("facebook (admin)", "path video",
# "last avtivity", ...) while the table headers use display labels. This map keeps
# the table cells, edits and live updates reading/writing the SAME stored keys.
PAGE_STORE_KEYS = {
    "Facebook (admin)": "facebook (admin)",
    "Path Video": "path video",
    "Path Image": "path image",
    "Note": "note",
    "Monetization": "monetization",
    "Last Avtivity": "last avtivity",
    "Reach": "reach",
    "Description": "description",
}


def page_store_key(key):
    """Stored JSON key for a TABLE_KEYS_PAGE display key."""
    return PAGE_STORE_KEYS.get(key, key)


def page_field_value(entry, key):
    """Read a page field by its table header key (exact, stored alias, then case-insensitive)."""
    if not isinstance(entry, dict):
        return ""
    store = PAGE_STORE_KEYS.get(key)
    candidates = [key]
    if store and store != key:
        candidates.append(store)
    if key == "Facebook (admin)":
        candidates += ["admin_label", "admin"]
    elif key == "Page Name":
        candidates += ["page_name"]
    elif key == "PID":
        candidates += ["page_id", "pid"]
    elif key == "Note":
        candidates += ["category"]
    for cand in candidates:
        val = entry.get(cand)
        if val not in (None, ""):
            return str(val)
    wanted = {c.casefold() for c in candidates}
    for k, v in entry.items():
        if isinstance(k, str) and k.casefold() in wanted and v not in (None, ""):
            return str(v)
    if key == "Facebook (admin)":
        # Created pages sometimes only carry admin_name + uid.
        admin_name = str(entry.get("admin_name") or "").strip()
        uid = str(entry.get("uid") or entry.get("UID") or "").strip()
        if admin_name and uid:
            return f"{admin_name} ({uid})"
        return admin_name or uid
    return ""


PAGE_SWITCH_NOW_XPATHS = [
    '//div[@role="button" and @aria-label="Switch Now"]',
    '//*[normalize-space(text())="Switch Now"]/ancestor::div[@role="button"]',
    '//*[contains(@aria-label, "Switch into") and contains(@aria-label, "Page")]',
]


class BrowserWorker(QObject):
    finished = Signal(object, str, int, str)
    page_failed = Signal(str)
    driver_ready = Signal(object)

    def __init__(self, entry, cat_name, row, monitor_index=0, chrome_config=None,
                 target_url="", pid="", page_name="", grid_index=None):
        super().__init__()
        self.entry = entry
        self.cat_name = cat_name
        self.row = row
        self.monitor_index = monitor_index
        self.chrome_config = chrome_config or {}
        self.target_url = target_url or ""
        self.pid = str(pid or "").strip()
        self.page_name = str(page_name or "").strip()
        # Sequential tiling slot (0,1,2,...). The table row index must NOT be used:
        # a high row number used to push the Chrome window off-screen.
        self.grid_index = grid_index

    def run(self):
        used_ua = None
        name = ""
        driver = None
        profile_dir = None
        try:
            cookie_raw = self.entry.get("Cookie", "").strip()
            if not cookie_raw:
                print("No cookie data for this account.")
                return

            profile_dir = tempfile.mkdtemp(prefix="fb_profile_")

            ua = self.entry.get("User-Agents", "").strip() or random_line(
                os.path.join(resolve_device_dir(), "chrome_user-agents.txt")
            )
            if ua:
                used_ua = ua

            ip_geo = get_ip_geo()
            lang = (ip_geo or {}).get("locale") or random_line(os.path.join(resolve_device_dir(), "languages.txt"))
            timezone = (ip_geo or {}).get("timezone") or random_line(os.path.join(resolve_device_dir(), "timezones.txt"))

            geo = random_line(os.path.join(resolve_device_dir(), "geolocations.txt"))
            lat = lon = None
            if ip_geo:
                lat, lon = ip_geo["latitude"], ip_geo["longitude"]
            elif geo:
                try:
                    lat, lon = [float(x) for x in geo.split(",")[:2]]
                except ValueError:
                    pass
            prefs = {}
            if lat is not None and lon is not None:
                prefs = {
                    "profile.default_content_setting_values.geolocation": 1,
                    "profile.content_settings.exceptions.geolocation": {
                        "https://facebook.com": {
                            "setting": 1,
                            "lat": float(lat),
                            "lon": float(lon),
                        }
                    },
                }

            vendor = random_line(os.path.join(resolve_device_dir(), "webgl_vendors.txt"))
            renderer = random_line(os.path.join(resolve_device_dir(), "webgl_renderers.txt"))
            if vendor or renderer:
                webgl_prefs = {
                    "webgl.vendor": vendor or "",
                    "webgl.renderer": renderer or "",
                }
                webgl_prefs.update(prefs)
                prefs = webgl_prefs

            options = build_chrome_options(
                user_data_dir=profile_dir,
                ua=ua,
                lang=lang,
                timezone=timezone,
                scale_factor=self.chrome_config.get("scale_factor", "0.7"),
                webgl_renderer=renderer,
                webgl_vendor=vendor,
                prefs=prefs if prefs else None,
            )

            service = Service(executable_path=resolve_driver_path())
            driver = webdriver.Chrome(service=service, options=options)
            track_driver(driver)
            apply_ip_geo_cdp(driver, ip_geo)
            driver.get("https://facebook.com")
            time.sleep(2)
            bgeo = get_ip_geo_from_browser(driver)
            if bgeo:
                apply_ip_geo_cdp(driver, bgeo)
                self.entry["IP address"] = bgeo.get("ip", "") or self.entry.get("IP address", "")
                loc = ", ".join([x for x in [bgeo.get("city", ""), bgeo.get("country", "")] if x])
                self.entry["Location"] = loc or self.entry.get("Location", "")
            driver.get("https://facebook.com")
            time.sleep(1)

            inject_res = inject_facebook_cookies(driver, cookie_raw, log=print)
            if not inject_res.get("ok"):
                print(
                    f"[Open Account] Cookie inject incomplete: missing={inject_res.get('missing')} "
                    f"injected={inject_res.get('injected')}/{inject_res.get('total')} "
                    f"attempts={inject_res.get('attempts')}"
                )

            driver.get("https://facebook.com")
            time.sleep(2)
            name = self._read_facebook_name(driver)
            if self.target_url:
                driver.get(self.target_url)
                time.sleep(2)
            if self.pid or self.page_name:
                if not self._switch_into_page(driver):
                    self._log_page_failure(driver, "Page switch failed")
            position_window(
                driver,
                self.grid_index if self.grid_index is not None else self.row,
                grid_columns=int(self.chrome_config.get("grid_columns", 4)),
                monitor_index=self.monitor_index,
                fit_mode=self.chrome_config.get("fit_mode"),
                min_window_width=self.chrome_config.get("min_window_width"),
            )
            try:
                self.driver_ready.emit(driver)
            except Exception:
                pass
        except (NoSuchWindowException, InvalidSessionIdException) as e:
            self._log_page_failure(driver, f"Browser session lost: {e}")
            self._cleanup_failed_browser(driver, profile_dir)
        except WebDriverException as e:
            self._log_page_failure(driver, f"Browser error: {e}")
            self._cleanup_failed_browser(driver, profile_dir)
        except Exception as e:
            print(f"Browser error: {e}")
            if self.pid or self.page_name:
                self._log_page_failure(driver, f"Page open error: {e}")
                self._cleanup_failed_browser(driver, profile_dir)
        finally:
            self.finished.emit(used_ua, self.cat_name, self.row, name)

    @staticmethod
    def _norm_text(text):
        return re.sub(r"\s+", " ", (text or "").strip()).casefold()

    def _session_id(self, driver):
        if driver is None:
            return ""
        try:
            return str(driver.session_id or "")
        except Exception:
            return ""

    def _log_page_failure(self, driver, reason):
        if not (self.pid or self.page_name):
            return
        try:
            url = str(driver.current_url or "")
        except Exception:
            url = ""
        sid = self._session_id(driver)
        msg = (
            f"[Open Page] {reason} | PID={self.pid} | Page Name={self.page_name} "
            f"| URL={url} | session_id={sid}"
        )
        print(msg)
        self.page_failed.emit(msg)

    @staticmethod
    def _cleanup_failed_browser(driver, profile_dir):
        if driver is not None:
            try:
                driver.quit()
            except Exception:
                pass
        if profile_dir:
            try:
                shutil.rmtree(profile_dir, ignore_errors=True)
            except Exception:
                pass

    @staticmethod
    def _element_text(driver, el):
        try:
            return str(driver.execute_script(
                "return arguments[0].innerText || arguments[0].textContent || '';", el
            ) or "")
        except WebDriverException:
            try:
                return str(el.text or "")
            except WebDriverException:
                return ""

    def _switch_now_present(self, driver):
        for xpath in PAGE_SWITCH_NOW_XPATHS:
            try:
                if driver.find_elements(By.XPATH, xpath):
                    return True
            except WebDriverException:
                continue
        return False

    def _is_page_context(self, driver, initial_page_cookies=None):
        try:
            url = str(driver.current_url or "").lower()
        except WebDriverException:
            return False
        pid = re.sub(r"\D", "", self.pid)
        page_key = self._norm_text(self.page_name)
        switching_banner = self._switch_now_present(driver)

        pid_in_url = bool(pid) and (
            f"/{pid}/" in url
            or f"/{pid}?" in url
            or url.rstrip("/").endswith(f"/{pid}")
            or f"pid={pid}" in url
            or f"pageid={pid}" in url
        )
        if pid_in_url and not switching_banner:
            return True

        if page_key and not switching_banner:
            try:
                avatar_labels = [
                    self._norm_text(el.get_attribute("aria-label") or "")
                    for el in driver.find_elements(By.CSS_SELECTOR, AVATAR_SELECTORS)
                ]
            except WebDriverException:
                avatar_labels = []
            if any(page_key in label and "switch to" not in label for label in avatar_labels):
                return True
            try:
                title = self._norm_text(driver.title)
            except WebDriverException:
                title = ""
            if page_key and page_key in title and "facebook" in title:
                return True

        if pid:
            try:
                for c in driver.get_cookies():
                    if c.get("name") in ("page_id", "pid"):
                        val = str(c.get("value", "") or "")
                        if val == pid and (initial_page_cookies is None
                                           or initial_page_cookies.get(c.get("name")) != val):
                            return True
            except WebDriverException:
                pass
        return False

    def _wait_for_page_context(self, driver, initial_page_cookies=None, timeout=12):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self._is_page_context(driver, initial_page_cookies):
                return True
            time.sleep(0.5)
        return False

    def _find_switcher_match(self, driver, roots):
        pid = re.sub(r"\D", "", self.pid)
        page_key = self._norm_text(self.page_name)

        def _matches(label, href=""):
            norm = self._norm_text(label)
            if not norm:
                return False
            if pid and (pid in norm or (href and extract_pid_from_url(href) == pid)):
                return True
            return bool(page_key and (norm == page_key or page_key in norm))

        for root in roots:
            try:
                items = root.find_elements(By.CSS_SELECTOR, '[aria-label^="Switch to "]')
            except WebDriverException:
                items = []
            for el in items:
                try:
                    label = (el.get_attribute("aria-label") or "")[len("Switch to "):]
                except WebDriverException:
                    continue
                if _matches(label):
                    return el

        for root in roots:
            try:
                links = root.find_elements(By.CSS_SELECTOR, "a[href]")
            except WebDriverException:
                links = []
            for el in links:
                try:
                    href = el.get_attribute("href") or ""
                    label = self._element_text(driver, el) or (el.get_attribute("aria-label") or "")
                except WebDriverException:
                    continue
                if _matches(label, href):
                    return el

        for root in roots:
            try:
                items = root.find_elements(
                    By.CSS_SELECTOR,
                    '[role="menuitem"], [role="option"], [role="button"], '
                    '[data-testid*="profile"], [data-testid*="account"]',
                )
            except WebDriverException:
                items = []
            for el in items:
                if _matches(self._element_text(driver, el) or (el.get_attribute("aria-label") or "")):
                    return el
        return None

    def _click_element(self, driver, el):
        try:
            el.click()
            return True
        except (WebDriverException, StaleElementReferenceException):
            try:
                driver.execute_script("arguments[0].click();", el)
                return True
            except WebDriverException:
                return False

    def _open_switcher(self, driver):
        for sel in AVATAR_SELECTORS:
            try:
                el = WebDriverWait(driver, 2).until(
                    EC.element_to_be_clickable((By.CSS_SELECTOR, sel))
                )
            except (TimeoutException, NoSuchElementException, ElementClickInterceptedException, WebDriverException):
                continue
            if self._click_element(driver, el):
                time.sleep(1.5)
                return True
        return False

    def _click_switcher_item(self, driver):
        if not self._open_switcher(driver):
            return False
        roots = []
        for sel in MENU_CONTAINER_SELECTORS:
            try:
                roots.extend(driver.find_elements(By.CSS_SELECTOR, sel))
            except WebDriverException:
                pass
        if not roots:
            roots = [driver]
        match = self._find_switcher_match(driver, roots)
        if match and self._click_element(driver, match):
            return True

        see_all = None
        for root in roots:
            try:
                items = root.find_elements(By.CSS_SELECTOR, '[aria-label="See all profiles"]')
            except WebDriverException:
                items = []
            see_all = next((el for el in items if self._click_element(driver, el)), None)
            if see_all:
                break
        if see_all is None:
            try:
                candidate = WebDriverWait(driver, 2).until(
                    EC.element_to_be_clickable((
                        By.XPATH,
                        f"//div[@role='button'][normalize-space(.)='{SEE_ALL_TEXT}']",
                    ))
                )
                if candidate and self._click_element(driver, candidate):
                    see_all = candidate
            except (TimeoutException, NoSuchElementException, ElementClickInterceptedException, WebDriverException):
                pass
        if see_all:
            time.sleep(2)
            roots = []
            for sel in MENU_CONTAINER_SELECTORS:
                try:
                    roots.extend(driver.find_elements(By.CSS_SELECTOR, sel))
                except WebDriverException:
                    pass
            if not roots:
                roots = [driver]
            match = self._find_switcher_match(driver, roots)
            if match and self._click_element(driver, match):
                return True
        return False

    def _switch_into_page(self, driver):
        pid = re.sub(r"\D", "", self.pid)
        if self._is_page_context(driver):
            return True

        direct_url = ""
        if pid:
            direct_url = f"https://web.facebook.com/{pid}/"
        elif self.page_name:
            direct_url = f"https://web.facebook.com/search/top?q={quote(self.page_name)}"
        if direct_url:
            try:
                driver.get(direct_url)
                time.sleep(2)
            except WebDriverException:
                raise
            if self._is_page_context(driver):
                return True

        initial_page_cookies = {}
        try:
            for c in driver.get_cookies():
                if c.get("name") in ("page_id", "pid"):
                    initial_page_cookies[c.get("name")] = str(c.get("value", "") or "")
        except WebDriverException:
            pass

        if self._click_switcher_item(driver):
            time.sleep(2)
            if self._wait_for_page_context(driver, initial_page_cookies):
                return True
        return False

    def _read_facebook_name(self, driver):
        if not is_placeholder_facebook_name(self.entry.get("Name", "")):
            return ""
        try:
            driver.get("https://www.facebook.com/me")
            time.sleep(3)
            return read_facebook_name(driver)
        except Exception:
            return ""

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


class CheckWorker(QObject):
    finished = Signal(list)
    checked = Signal(str, str, int, int, int)

    def __init__(self, uid_list):
        super().__init__()
        self.uid_list = uid_list

    def run(self):
        results = []
        live = die = 0
        total = len(self.uid_list)
        for i, uid in enumerate(self.uid_list):
            uid = uid.strip()
            result = check_uid_health(uid) if uid else "Die"
            results.append((uid, result))
            if result == "Live":
                live += 1
            elif result == "Die":
                die += 1
            self.checked.emit(uid, result, live, die, total)
        self.finished.emit(results)


class ToggleSwitch(QWidget):
    def __init__(self, parent=None, checked=False):
        super().__init__(parent)
        self._checked = checked
        self._offset = 2.0 if checked else 2.0
        self._track_h = 28
        self._track_w = 50
        self._knob_r = 10
        self.setFixedWidth(self._track_w)
        self.setFixedHeight(self._track_h)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._update_offset(checked, animate=False)

    def _get_offset(self):
        return self._offset

    def _set_offset(self, val):
        self._offset = val
        self.update()

    _offset_prop = Property(float, _get_offset, _set_offset)

    def isChecked(self):
        return self._checked

    def setChecked(self, checked):
        if self._checked == checked:
            return
        self._checked = checked
        self._update_offset(checked, animate=True)

    def _update_offset(self, checked, animate=True):
        end_val = self._track_w - self._knob_r * 2 - 2.0 if checked else 2.0
        if animate:
            anim = QPropertyAnimation(self, b"_offset_prop")
            anim.setDuration(180)
            anim.setEasingCurve(QEasingCurve.Type.InOutCubic)
            anim.setStartValue(self._offset)
            anim.setEndValue(end_val)
            self._anim = anim
            anim.start()
        else:
            self._offset = end_val
            self.update()

    def mousePressEvent(self, event):
        self.setChecked(not self._checked)
        self.stateChanged.emit(1 if self._checked else 0)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        on_color = QColor("#d4af37")
        off_color = QColor("#888888")
        track_color = on_color if self._checked else off_color

        p.setBrush(track_color)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(0, 0, self._track_w, self._track_h, self._track_h // 2, self._track_h // 2)

        knob_x = int(self._offset)
        knob_cx = knob_x + self._knob_r
        knob_cy = self._track_h // 2
        knob_r = self._knob_r

        p.setBrush(QColor("#ffffff"))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(knob_x, knob_cy - knob_r, knob_r * 2, knob_r * 2)

        icon_pen = QPen(track_color, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        p.setPen(icon_pen)
        p.setBrush(Qt.BrushStyle.NoBrush)

        if self._checked:
            cx = knob_cx
            cy = knob_cy
            p.drawLine(int(cx), int(cy - 5), int(cx), int(cy + 5))
            p.drawLine(int(cx - 5), int(cy), int(cx + 5), int(cy))
            p.drawLine(int(cx - 4), int(cy - 4), int(cx + 4), int(cy + 4))
            p.drawLine(int(cx + 4), int(cy - 4), int(cx - 4), int(cy + 4))
            p.drawEllipse(int(cx - 3), int(cy - 3), 6, 6)
        else:
            cx = knob_cx
            cy = knob_cy
            p.setBrush(track_color)
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(int(cx - 5), int(cy - 5), 11, 11)
            p.setBrush(QColor("#ffffff"))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(int(cx + 1), int(cy - 6), 9, 9)

        p.end()

    stateChanged = Signal(int)


class ColumnSettingsDialog(QDialog):
    """'Display Columns' popup - toggles account-table column visibility.

    This dialog only decides which columns are *shown*. Hidden columns keep
    their table cells and their values in the account records, so saving /
    exporting / copying / searching / tasks still see all FB_COLUMNS fields,
    and re-checking a column restores it immediately.
    """

    def __init__(self, parent=None, visible_columns=None, visible_page_columns=None):
        super().__init__(parent)
        self.setWindowTitle("Display Columns")
        self.setMinimumWidth(560)
        self.setStyleSheet("QGroupBox { padding: 4px 8px 6px; margin-top: 10px; }")
        self.visible_columns = list(visible_columns if visible_columns is not None else FB_COLUMNS)
        self.visible_page_columns = list(
            visible_page_columns if visible_page_columns is not None else TABLE_KEYS_PAGE
        )

        layout = QVBoxLayout(self)
        layout.setSpacing(8)
        layout.setContentsMargins(8, 8, 8, 8)

        info = QLabel("Unchecking a column only hides it. No account or page data is deleted or changed.")
        info.setWordWrap(True)
        layout.addWidget(info)

        self._checkboxes = self._build_group(
            layout, "Display Columns (Facebook accounts table)", FB_COLUMNS, self.visible_columns
        )
        self._page_checkboxes = self._build_group(
            layout, "Display Columns (Pages table)", TABLE_KEYS_PAGE, self.visible_page_columns
        )

        btn_row = QHBoxLayout()
        self.select_all_btn = QPushButton("Select All")
        self.select_all_btn.clicked.connect(self._on_select_all)
        btn_row.addWidget(self.select_all_btn)
        self.reset_btn = QPushButton("Reset Default")
        self.reset_btn.clicked.connect(self._on_reset_default)
        btn_row.addWidget(self.reset_btn)
        btn_row.addStretch()
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)
        save_btn = QPushButton("Apply / Save")
        save_btn.clicked.connect(self._on_save)
        btn_row.addWidget(save_btn)
        layout.addLayout(btn_row)

    @staticmethod
    def _build_group(parent_layout, title, names, selected):
        grp = QGroupBox(title)
        grid = QGridLayout(grp)
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(6)
        selected_set = set(selected)
        boxes = {}
        for i, name in enumerate(names):
            cb = QCheckBox(name)
            cb.setChecked(name in selected_set)
            boxes[name] = cb
            grid.addWidget(cb, i // 3, i % 3)
        parent_layout.addWidget(grp)
        return boxes

    def _on_select_all(self):
        for cb in list(self._checkboxes.values()) + list(self._page_checkboxes.values()):
            cb.setChecked(True)

    def _on_reset_default(self):
        # Default = every column of both tables visible.
        for cb in list(self._checkboxes.values()) + list(self._page_checkboxes.values()):
            cb.setChecked(True)

    def _on_save(self):
        self.visible_columns = [
            name for name in FB_COLUMNS if self._checkboxes[name].isChecked()
        ]
        self.visible_page_columns = [
            name for name in TABLE_KEYS_PAGE if self._page_checkboxes[name].isChecked()
        ]
        self.accept()


class _TabFxOverlay(QWidget):
    """Translucent rounded wash drawn over a tab button (hover / press feedback).

    Only this tiny overlay is repainted - no stylesheet repolish and no geometry
    change of the button, so the surrounding layout never shifts.
    """

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._alpha = 0.0
        self._color = QColor(212, 175, 55)
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(140)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._on_anim)

    def _on_anim(self, value):
        try:
            self._alpha = float(value)
        except (TypeError, ValueError):
            self._alpha = 0.0
        self.update()

    def fade_to(self, alpha, duration=140):
        target = max(0.0, min(1.0, float(alpha)))
        self._anim.stop()
        self._anim.setDuration(max(1, int(duration)))
        self._anim.setStartValue(float(self._alpha))
        self._anim.setEndValue(target)
        self._anim.start()

    def set_alpha_now(self, alpha):
        self._anim.stop()
        self._alpha = max(0.0, min(1.0, float(alpha)))
        self.update()

    def set_color(self, color):
        self._color = QColor(color)
        self.update()

    def paintEvent(self, event):
        if self._alpha <= 0.01:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        col = QColor(self._color)
        col.setAlphaF(self._alpha)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(col)
        painter.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 6, 6)


class _TabPulse(QWidget):
    """Slow glowing border drawn over BATCH RUN while a batch run is active."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._level = 0.0
        self._color = QColor(245, 208, 97)
        self.hide()

    def set_color(self, color):
        self._color = QColor(color)
        self.update()

    def set_level(self, level):
        try:
            self._level = max(0.0, min(1.0, float(level)))
        except (TypeError, ValueError):
            self._level = 0.0
        if not self.isVisible():
            self.show()
        self.raise_()
        self.update()

    def stop(self):
        self._level = 0.0
        if self.isVisible():
            self.hide()
        self.update()

    def paintEvent(self, event):
        if self._level <= 0.01:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        alpha = 0.22 + 0.58 * self._level
        glow = QColor(self._color)
        glow.setAlphaF(alpha * 0.30)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(glow)
        painter.drawRoundedRect(self.rect(), 8, 8)
        border = QColor(self._color)
        border.setAlphaF(alpha)
        pen = QPen(border)
        pen.setWidthF(1.8)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(self.rect().adjusted(1, 1, -2, -2), 6, 6)


class _TabIndicator(QWidget):
    """Sliding highlight + underline for the FACEBOOK / BATCH RUN / PAGE tab bar."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._fill = QColor(245, 208, 97, 44)
        self._bar = QColor(255, 224, 137)
        self._anim = QPropertyAnimation(self, b"geometry", self)
        self._anim.setDuration(180)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.hide()

    def set_colors(self, fill, bar):
        self._fill = QColor(fill)
        self._bar = QColor(bar)
        self.update()

    def move_to(self, rect, animate=True):
        target = QRect(rect)
        if animate and self.isVisible():
            self._anim.stop()
            self._anim.setStartValue(self.geometry())
            self._anim.setEndValue(target)
            self._anim.start()
        else:
            self._anim.stop()
            self.setGeometry(target)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = self.rect()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._fill)
        painter.drawRoundedRect(rect.adjusted(1, 1, -1, -1), 6, 6)
        painter.setBrush(self._bar)
        painter.drawRoundedRect(rect.adjusted(5, rect.height() - 4, -5, -1), 1.5, 1.5)


class TabBarAnimator(QObject):
    """Lightweight animations for the FACEBOOK / BATCH RUN / PAGE tab bar.

    * sliding highlight/underline (geometry animation, 180 ms ease-out)
    * hover / press wash (alpha fade on a small overlay widget, no layout change)
    * slow border pulse on BATCH RUN while a batch run is active
    """

    HOVER_ALPHA = 0.16
    PRESS_ALPHA = 0.34

    def __init__(self, container, buttons, parent=None):
        super().__init__(parent or container)
        self.container = container
        self.buttons = [b for b in buttons if b is not None]
        self._active = None
        self._overlays = {}
        self._pulse_widgets = {}
        self._pulse_btn = None
        self.indicator = _TabIndicator(container)
        for btn in self.buttons:
            overlay = _TabFxOverlay(btn)
            overlay.setGeometry(btn.rect())
            self._overlays[btn] = overlay
            pulse = _TabPulse(btn)
            pulse.setGeometry(btn.rect())
            self._pulse_widgets[btn] = pulse
            btn.installEventFilter(self)
        container.installEventFilter(self)
        self._pulse_anim = QVariantAnimation(self)
        self._pulse_anim.setDuration(1700)
        self._pulse_anim.setLoopCount(-1)
        self._pulse_anim.setStartValue(0.0)
        self._pulse_anim.setKeyValueAt(0.5, 1.0)
        self._pulse_anim.setEndValue(0.0)
        self._pulse_anim.setEasingCurve(QEasingCurve.Type.InOutSine)
        self._pulse_anim.valueChanged.connect(self._on_pulse_tick)

    # ---------------------------------------------------------------- indicator
    def _rect_for(self, btn):
        return QRect(btn.x(), btn.y(), btn.width(), btn.height())

    def slide_to(self, button, animate=True):
        if button not in self._overlays:
            return
        rect = self._rect_for(button)
        self.indicator.raise_()
        if not self.indicator.isVisible():
            self.indicator.move_to(rect, animate=False)
            self.indicator.show()
        else:
            self.indicator.move_to(rect, animate=animate)

    def set_active(self, button, animate=True):
        if button not in self._overlays:
            return
        self._active = button
        self.slide_to(button, animate=animate)

    def refresh(self, animate=False):
        if self._active is not None:
            self.slide_to(self._active, animate=animate)

    # ------------------------------------------------------------------- pulse
    def _on_pulse_tick(self, value):
        if self._pulse_btn is None:
            return
        widget = self._pulse_widgets.get(self._pulse_btn)
        if widget is not None:
            widget.set_level(value)

    def set_running(self, button, running):
        if running and button in self._pulse_widgets:
            self._pulse_btn = button
            widget = self._pulse_widgets[button]
            widget.setGeometry(button.rect())
            widget.set_level(0.5)
            self._pulse_anim.stop()
            self._pulse_anim.start()
            return
        self._pulse_anim.stop()
        self._pulse_btn = None
        for widget in self._pulse_widgets.values():
            widget.stop()

    def is_pulsing(self):
        return self._pulse_btn is not None and self._pulse_anim.state() == QVariantAnimation.State.Running

    # ------------------------------------------------------------------- theme
    def set_theme(self, theme):
        if str(theme or "").lower() == "light":
            self.indicator.set_colors(QColor(212, 175, 55, 52), QColor(122, 92, 0))
            wash, pulse = QColor(212, 175, 55), QColor(184, 134, 11)
        else:
            self.indicator.set_colors(QColor(245, 208, 97, 44), QColor(255, 224, 137))
            wash, pulse = QColor(245, 208, 97), QColor(245, 208, 97)
        for overlay in self._overlays.values():
            overlay.set_color(wash)
        for widget in self._pulse_widgets.values():
            widget.set_color(pulse)

    # ------------------------------------------------------------------ events
    def eventFilter(self, obj, event):
        etype = event.type()
        if obj is self.container:
            if etype in (QEvent.Type.Resize, QEvent.Type.Show, QEvent.Type.LayoutRequest):
                self.refresh(animate=False)
            return super().eventFilter(obj, event)
        btn = obj if obj in self._overlays else None
        if btn is None:
            return super().eventFilter(obj, event)
        overlay = self._overlays[btn]
        if etype == QEvent.Type.Resize:
            overlay.setGeometry(btn.rect())
            self._pulse_widgets[btn].setGeometry(btn.rect())
            if btn is self._active:
                self.refresh(animate=False)
        elif etype == QEvent.Type.Move:
            if btn is self._active:
                self.refresh(animate=False)
        elif etype == QEvent.Type.EnabledChange:
            if not btn.isEnabled():
                overlay.fade_to(0.0, 80)
        elif etype == QEvent.Type.Enter:
            if btn.isEnabled():
                overlay.fade_to(self.HOVER_ALPHA)
        elif etype == QEvent.Type.Leave:
            overlay.fade_to(0.0)
        elif etype == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
            self.slide_to(btn, animate=True)
            if btn.isEnabled():
                overlay.fade_to(self.PRESS_ALPHA, 70)
        elif etype == QEvent.Type.MouseButtonRelease:
            try:
                still_hovered = btn.rect().contains(btn.mapFromGlobal(btn.cursor().pos()))
            except Exception:
                still_hovered = False
            overlay.fade_to(self.HOVER_ALPHA if still_hovered and btn.isEnabled() else 0.0)
            self.refresh(animate=True)
        return super().eventFilter(obj, event)


class BatchTaskRow(QWidget):
    """Task row: checkbox + task-name button, styled like the main header pairs."""

    def __init__(self, key, label, checked=False, tooltip="", on_change=None, on_drag=None,
                 on_click=None, parent=None):
        super().__init__(parent)
        self.key = key
        self._on_change = on_change
        self._on_drag = on_drag
        self._on_click = on_click
        self._drag_active = False
        self._press_pos = None
        self._drag_moved = False
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        self.checkbox = QCheckBox()
        self.checkbox.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.checkbox.setChecked(bool(checked))
        self.button = QPushButton(label)
        self.button.setMinimumHeight(36)
        self.button.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self.button.setEnabled(bool(checked))
        layout.addWidget(self.checkbox)
        layout.addWidget(self.button)
        layout.addStretch()
        if tooltip:
            self.setToolTip(tooltip)
            self.checkbox.setToolTip(tooltip)
            self.button.setToolTip(tooltip)
        self.checkbox.toggled.connect(self._on_checkbox_toggled)
        self.button.clicked.connect(self._on_button_clicked)
        self.button.installEventFilter(self)

    def is_checked(self):
        return self.checkbox.isChecked()

    def set_checked(self, checked):
        self.checkbox.setChecked(bool(checked))

    def _on_checkbox_toggled(self, checked):
        self.button.setEnabled(bool(checked))
        if self._on_change is not None:
            self._on_change(self)

    def _on_button_clicked(self):
        # A click (no drag movement) on the enabled task name opens its settings popup.
        if self._drag_moved:
            self._drag_moved = False
            return
        if self._on_click is not None and self.is_checked():
            self._on_click(self)

    def eventFilter(self, obj, event):
        """Track press/move/release on the task button to tell clicks from drags."""
        if obj is self.button:
            etype = event.type()
            if etype == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
                self._press_pos = event.globalPosition().toPoint()
                self._drag_moved = False
            elif etype == QEvent.Type.MouseMove and self._press_pos is not None:
                pos = event.globalPosition().toPoint()
                if (pos - self._press_pos).manhattanLength() >= 8:
                    self._drag_moved = True
                    if self._on_drag is not None:
                        self._on_drag(self, pos)
            elif etype == QEvent.Type.MouseButtonRelease:
                self._press_pos = None
        return super().eventFilter(obj, event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_active = True
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._drag_active and self._on_drag is not None:
            self._on_drag(self, event.globalPosition().toPoint())
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self._drag_active = False
        super().mouseReleaseEvent(event)


class BatchRunDialog(QDialog):
    """Batch Run Setup: pick tasks, set their order, error policy and delay."""

    def __init__(self, parent=None, config=None, header_states=None, on_open_settings=None):
        super().__init__(parent)
        self.setWindowTitle("Batch Run Setup")
        # Same window size as the Settings popup (on_settings: min 800x600, resize 900x600).
        self.setMinimumSize(800, 600)
        self.resize(900, 600)
        self._on_open_settings = on_open_settings
        cfg = dict(config) if isinstance(config, dict) else {}
        header = header_states if isinstance(header_states, dict) else {}
        saved_steps = cfg.get("steps") if isinstance(cfg.get("steps"), list) else None
        saved_order = cfg.get("order") if isinstance(cfg.get("order"), list) else None
        if saved_steps or saved_order:
            base = saved_order or saved_steps
            order = [s for s in base if s in BATCH_TASK_ORDER]
            order += [s for s in BATCH_TASK_ORDER if s not in order]
            checked = {s for s in (saved_steps or []) if s in BATCH_TASK_ORDER}
        else:
            order = list(BATCH_TASK_ORDER)
            checked = {s for s in BATCH_TASK_ORDER if header.get(s)}
        self.steps = [s for s in order if s in checked]
        self.task_order = list(order)
        on_error = str(cfg.get("on_error", "skip") or "skip")
        self.on_error = on_error if on_error in BATCH_ON_ERROR_VALUES else "skip"
        try:
            self.delay = max(0, min(300, int(cfg.get("delay", 3) or 0)))
        except (TypeError, ValueError):
            self.delay = 3
        self.reuse_settings = bool(cfg.get("reuse_settings", True))

        layout = QVBoxLayout(self)
        info = QLabel(
            "Save the checked tasks below, then press the main \"Start\" button to run them in this "
            "order for every selected account inside ONE Chrome session (no Chrome restart).\n"
            "UNLOCK 282 and CREATE ACCOUNT launch their own mobile Chrome session by design.\n"
            "Note: ticked task checkboxes in the main header always win - Start runs that single "
            "task; uncheck them to run this Batch Run."
        )
        info.setWordWrap(True)
        layout.addWidget(info)

        # Same 2 x 4 arrangement as the main window header:
        #   Row 0: VERIFY NOVERY | SETUP INFO | AUTO LOGIN | UNLOCK 282
        #   Row 1: CREATE ACCOUNT | ACTIVE ACCOUNT | POST REEL | CREATE PAGE
        task_group = QGroupBox(
            "Tasks (check to include \u00b7 click a task name for its settings \u00b7 drag to reorder)"
        )
        self._task_grid = QGridLayout(task_group)
        self._task_grid.setContentsMargins(10, 10, 10, 10)
        self._task_grid.setHorizontalSpacing(8)
        self._task_grid.setVerticalSpacing(6)
        for idx, key in enumerate(order):
            row = BatchTaskRow(
                key, BATCH_TASK_LABELS.get(key, key.upper()),
                checked=(key in checked),
                tooltip=("This task starts its own mobile Chrome session."
                         if key in ("unlock", "create_acc")
                         else "Click for settings, drag onto another task to swap order."),
                on_drag=self._drag_row,
                on_click=self._open_task_settings,
            )
            self._task_grid.addWidget(
                row, idx // 4, idx % 4,
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            )
        for col in range(4):
            self._task_grid.setColumnStretch(col, 1)
        self._task_grid.setRowStretch(2, 1)
        layout.addWidget(task_group, 1)

        opt_group = QGroupBox("Execution Options")
        opt_layout = QGridLayout(opt_group)
        opt_layout.addWidget(QLabel("On error:"), 0, 0)
        self.on_error_combo = QComboBox()
        self.on_error_combo.addItem("Skip to next task", "skip")
        self.on_error_combo.addItem("Retry once", "retry")
        self.on_error_combo.addItem("Stop account", "stop")
        err_idx = self.on_error_combo.findData(self.on_error)
        if err_idx >= 0:
            self.on_error_combo.setCurrentIndex(err_idx)
        opt_layout.addWidget(self.on_error_combo, 0, 1)

        opt_layout.addWidget(QLabel("Delay between tasks (seconds):"), 1, 0)
        self.delay_spin = QSpinBox()
        self.delay_spin.setRange(0, 300)
        self.delay_spin.setValue(int(self.delay))
        opt_layout.addWidget(self.delay_spin, 1, 1, Qt.AlignmentFlag.AlignLeft)

        self.reuse_cb = QCheckBox(
            "Reuse existing task settings (Active Account, Post Reel, Create Page, Verify, Setup, Login...)"
        )
        self.reuse_cb.setChecked(bool(self.reuse_settings))
        opt_layout.addWidget(self.reuse_cb, 2, 0, 1, 2)
        layout.addWidget(opt_group)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        self.save_btn = QPushButton("Save")
        self.save_btn.setDefault(True)
        self.save_btn.clicked.connect(self._on_save)
        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(self.save_btn)
        layout.addLayout(btn_row)

    def _open_task_settings(self, row):
        """Open the task's own settings popup (modal, on top of this dialog)."""
        if row is None or not row.is_checked() or self._on_open_settings is None:
            return
        try:
            self._on_open_settings(row.key, self)
        except Exception as exc:
            print(f"[Batch Run] settings popup error: {exc}")

    def _rows_in_order(self):
        """Rows in execution order: grid reading order (row 0 left->right, then row 1)."""
        rows = []
        for r in range(self._task_grid.rowCount()):
            for c in range(self._task_grid.columnCount()):
                item = self._task_grid.itemAtPosition(r, c)
                w = item.widget() if item is not None else None
                if isinstance(w, BatchTaskRow):
                    rows.append(w)
        return rows

    def _grid_pos(self, row):
        for r in range(self._task_grid.rowCount()):
            for c in range(self._task_grid.columnCount()):
                item = self._task_grid.itemAtPosition(r, c)
                if item is not None and item.widget() is row:
                    return r, c
        return None

    def _drag_row(self, row, global_pos):
        """Drag one task onto another to swap their grid positions."""
        rows = self._rows_in_order()
        if row not in rows or len(rows) < 2:
            return
        target = None
        for r in rows:
            if r is row:
                continue
            top_left = r.mapToGlobal(r.rect().topLeft())
            bottom_right = r.mapToGlobal(r.rect().bottomRight())
            if (top_left.x() <= global_pos.x() <= bottom_right.x()
                    and top_left.y() <= global_pos.y() <= bottom_right.y()):
                target = r
                break
        if target is None:
            return
        pos_a = self._grid_pos(row)
        pos_b = self._grid_pos(target)
        if pos_a is None or pos_b is None or pos_a == pos_b:
            return
        align = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        self._task_grid.removeWidget(row)
        self._task_grid.removeWidget(target)
        self._task_grid.addWidget(row, pos_b[0], pos_b[1], align)
        self._task_grid.addWidget(target, pos_a[0], pos_a[1], align)

    def _collect(self):
        rows = self._rows_in_order()
        self.task_order = [r.key for r in rows]
        self.steps = [r.key for r in rows if r.is_checked()]
        err = self.on_error_combo.currentData() or "skip"
        self.on_error = err if err in BATCH_ON_ERROR_VALUES else "skip"
        self.delay = int(self.delay_spin.value())
        self.reuse_settings = bool(self.reuse_cb.isChecked())

    def _on_save(self):
        self._collect()
        self.accept()


class DataEntryForm(QWidget):
    def __init__(self):
        super().__init__()
        self.categories = {}
        self.current_cat = None
        self._view_mode = "accounts"
        self._workers = []
        self._copy_columns = list(range(len(COPY_KEYS)))
        self._import_columns = list(DEFAULT_IMPORT_COLUMNS)
        self._column_schema_migrated = False
        self._angkorphonesms_api_key = ""
        self._angkorphonesms_country = "KH"
        self._yshshopmails_api_key = ""
        self._yshshopmails_service = "facebook"
        self._verify_use_angkor = True
        self._verify_use_ysh = True
        self._yandex_username = ""
        self._yandex_password = ""
        self._thread_count = 1
        self._browser_queue = []
        self._active_browsers = 0
        self._browser_counter = 0
        self._primary_loc_queue = []
        self._active_primary_locs = 0
        self._primary_loc_counter = 0
        self._setup_enable_2fa = False
        self._setup_remove_old = False
        self._setup_remove_phone = False
        self._setup_add_yandex = False
        self._setup_upload_profile = False
        self._setup_profile_folder = ""
        self._setup_upload_cover = False
        self._setup_cover_folder = ""
        self._verify_queue = []
        self._active_verifies = 0
        self._setup_queue = []
        self._active_setups = 0
        self._2fa_queue = []
        self._active_2fas = 0
        self._active_create_accs = 0
        self._working_seconds = 0
        self._working_timer = QTimer()
        self._working_timer.timeout.connect(self._tick_working_timer)
        self._create_acc_num_browsers = 4
        self._create_acc_num_loops = 1
        self._create_acc_language = "English"
        self._create_acc_password_mode = "Random"
        self._create_acc_manual_password = ""
        self._create_acc_browser_mode = "Chrome"
        self._create_acc_registration_mode = "Phone"
        self._create_acc_country = "Khmer"
        self._create_acc_fix_phone = False
        self._create_acc_custom_prefix = ""
        self._create_acc_random_digits = 6
        self._create_acc_email_domains = {"hotmail": False, "gmail": False, "yahoo": False, "yandex": False}
        self._active_account_config = {}
        self._active_account_queue = []
        self._active_accounts_running = 0
        self._post_reel_configs = {}
        self._post_reel_queue = []
        self._active_post_reels = 0
        self._post_image_queue = []
        self._active_post_images = 0
        self._check_page_queue = []
        self._active_check_pages = 0
        self._check_page_counter = 0
        self._create_page_configs = {}
        self._create_page_default_config = normalize_create_page_config(DEFAULT_CREATE_PAGE_CONFIG)
        self._create_page_queue = []
        self._active_create_pages = 0
        self._create_page_counter = 0
        self._create_page_batch_used = set()
        self._create_page_batch_counters = {}
        self._create_page_batch_cat = ""
        self._create_page_batch_had_success = False
        self._auto_login_queue = []
        self._active_auto_logins = 0
        self._get_page_queue = []
        self._active_get_pages = 0
        self._draft_rows = {}
        self._unlock_282_api_key = ""
        self._unlock_282_ua_url = DEFAULT_UNLOCK_282_UA_URL
        self._unlock_282_timeout = 120
        self._unlock_282_retries = 3
        self._unlock_282_upload_image = ""
        self._unlock_282_random_image = False
        self._unlock_282_delete_used = False
        self._batch_run_config = {
            "steps": [], "order": [], "on_error": "skip", "delay": 3, "reuse_settings": True,
        }
        self._batch_worker = None
        self._active_batches = 0
        self._batch_counter = 0
        self._batch_popup_open = False
        self.tab_anim = None
        self._unlock_282_queue = []
        self._active_unlock_282 = 0
        self._unlock_282_counter = 0
        self._unlock_282_workers = []
        self._unlock_282_queued = set()
        self._unlock_282_batch_cats = set()
        self._auto_login_use_mail = False
        self._auto_login_use_uid = False
        self._auto_login_no_2fa = False
        self._theme = "dark"
        self._selected_monitor = 0
        self._chrome_options = {}
        self._chrome_manager = False
        self._chrome_manager_dialog = None
        self._main_geometry = None
        self._chrome_manager_geometry = None
        self._chrome_manager_slot_w_pct = 20
        self._chrome_manager_slot_h_pct = 20
        self._auto_update_enabled = True
        self._update_check_on_startup = True
        self._update_repo_owner = APP_UPDATE_OWNER
        self._update_repo_name = APP_UPDATE_REPO
        self._update_check_thread = None
        self._update_check_worker = None
        self._update_download_thread = None
        self._update_download_worker = None
        self._update_prompt_open = False
        self._update_last_result = None
        self._visible_columns = list(FB_COLUMNS)
        self._visible_page_columns = list(TABLE_KEYS_PAGE)
        self._load_config()
        if self._column_schema_migrated:
            self._save_config()
        self.setWindowTitle(f"NEXUS-FBFARM v{APP_VERSION}")
        self.setMinimumSize(1200, 600)
        self.setup_ui()
        self.load_data()
        self._restore_main_geometry()
        try:
            append_run_log(
                "[APP]",
                f"Application started - categories={len(self.categories)} log_file={RUN_LOG_PATH}",
            )
        except Exception:
            pass

        if bool(getattr(self, "_auto_update_enabled", True)) and bool(getattr(self, "_update_check_on_startup", True)):
            QTimer.singleShot(1500, lambda: self.check_for_updates(manual=False))

    def setup_ui(self):
        layout = QVBoxLayout(self)

        top_frame = QFrame()
        top_layout = QGridLayout(top_frame)
        top_layout.setContentsMargins(10, 6, 10, 6)
        top_layout.setHorizontalSpacing(8)
        top_layout.setVerticalSpacing(6)

        _img_dir = os.path.join(os.path.dirname(__file__), "images")

        def _feature_pair(check_box, button):
            pair = QWidget()
            pair_layout = QHBoxLayout(pair)
            pair_layout.setContentsMargins(0, 0, 0, 0)
            pair_layout.setSpacing(6)
            check_box.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            button.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
            pair_layout.addWidget(check_box)
            pair_layout.addWidget(button)
            pair_layout.addStretch()
            return pair

        def _add_pair(check_box, button, row, col):
            top_layout.addWidget(
                _feature_pair(check_box, button), row, col,
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            )

        # Row 0: Verify Novery | Setup Info | Auto Login
        self.verify_cb = QCheckBox("")
        self.verify_cb.toggled.connect(self._on_verify_cb_toggled)
        self.verify_btn = QPushButton("VERIFY NOVERY")
        self.verify_btn.setMinimumHeight(36)
        self.verify_btn.setEnabled(False)
        self.verify_btn.clicked.connect(self.on_verify_novery)
        _add_pair(self.verify_cb, self.verify_btn, 0, 0)

        self.setup_cb = QCheckBox("")
        self.setup_cb.toggled.connect(self._on_setup_cb_toggled)
        self.setup_info_btn = QPushButton("SETUP INFO")
        self.setup_info_btn.setMinimumHeight(36)
        self.setup_info_btn.setEnabled(False)
        self.setup_info_btn.clicked.connect(self.on_setup_info)
        _add_pair(self.setup_cb, self.setup_info_btn, 0, 1)

        self.auto_login_cb = QCheckBox("")
        self.auto_login_cb.toggled.connect(self._on_auto_login_cb_toggled)
        self.auto_login_btn = QPushButton("AUTO LOGIN")
        self.auto_login_btn.setMinimumHeight(36)
        self.auto_login_btn.setEnabled(False)
        self.auto_login_btn.clicked.connect(self.on_auto_login)
        _add_pair(self.auto_login_cb, self.auto_login_btn, 0, 2)

        self.unlock_282_cb = QCheckBox("")
        self.unlock_282_cb.toggled.connect(self._on_unlock_282_cb_toggled)
        self.unlock_282_btn = QPushButton("UNLOCK 282")
        self.unlock_282_btn.setMinimumHeight(36)
        self.unlock_282_btn.setEnabled(False)
        self.unlock_282_btn.clicked.connect(self.on_unlock_282_settings)
        _add_pair(self.unlock_282_cb, self.unlock_282_btn, 0, 3)

        # Row 1: Create Account | Active Account | Post Reel | Create Page
        self.create_acc_cb = QCheckBox("")
        self.create_acc_cb.toggled.connect(self._on_create_acc_cb_toggled)
        self.create_acc_btn = QPushButton("CREATE ACCOUNT")
        self.create_acc_btn.setMinimumHeight(36)
        self.create_acc_btn.setEnabled(False)
        self.create_acc_btn.clicked.connect(self.on_create_account)
        _add_pair(self.create_acc_cb, self.create_acc_btn, 1, 0)

        self.active_acc_cb = QCheckBox("")
        self.active_acc_cb.toggled.connect(self._on_active_acc_cb_toggled)
        self.active_acc_btn = QPushButton("ACTIVE ACCOUNT")
        self.active_acc_btn.setMinimumHeight(36)
        self.active_acc_btn.setEnabled(False)
        self.active_acc_btn.clicked.connect(self.on_active_account)
        _add_pair(self.active_acc_cb, self.active_acc_btn, 1, 1)

        self.post_reel_cb = QCheckBox("")
        self.post_reel_cb.toggled.connect(self._on_post_reel_cb_toggled)
        self.post_reel_btn = QPushButton("POST REEL")
        self.post_reel_btn.setMinimumHeight(36)
        self.post_reel_btn.setEnabled(False)
        self.post_reel_btn.clicked.connect(self.on_post_reel)
        _add_pair(self.post_reel_cb, self.post_reel_btn, 1, 2)

        self.create_page_cb = QCheckBox("")
        self.create_page_cb.toggled.connect(self._on_create_page_cb_toggled)
        self.create_page_btn = QPushButton("CREATE PAGE")
        self.create_page_btn.setMinimumHeight(36)
        self.create_page_btn.setEnabled(False)
        self.create_page_btn.clicked.connect(self.on_create_page)
        _add_pair(self.create_page_cb, self.create_page_btn, 1, 3)

        top_layout.setColumnStretch(3, 1)

        right_controls_frame = QFrame(top_frame)
        right_controls_frame.setObjectName("right_controls_frame")
        self.right_controls_frame = right_controls_frame
        right_layout = QGridLayout(right_controls_frame)
        right_layout.setContentsMargins(8, 6, 8, 6)
        right_layout.setHorizontalSpacing(8)
        right_layout.setVerticalSpacing(6)

        self.working_time_label = QLabel("00:00:00")
        self.working_time_label.setMinimumHeight(36)
        self.working_time_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        right_layout.addWidget(self.working_time_label, 0, 0)

        settings_btn = QPushButton(" SETTING")
        settings_btn.setIcon(QIcon(os.path.join(_img_dir, "setting.png")))
        settings_btn.setMinimumHeight(36)
        settings_btn.clicked.connect(self.on_settings)
        right_layout.addWidget(settings_btn, 0, 1)

        Update_btn = QPushButton(" UPDATE")
        Update_btn.setIcon(QIcon(os.path.join(_img_dir, "update.png")))
        Update_btn.setMinimumHeight(36)
        Update_btn.clicked.connect(self.on_Update)
        right_layout.addWidget(Update_btn, 0, 2)

        self.theme_toggle = ToggleSwitch()
        self.theme_toggle.setMinimumHeight(36)
        self.theme_toggle.stateChanged.connect(self._toggle_theme)
        right_layout.addWidget(
            self.theme_toggle, 0, 3,
            Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
        )

        self.start_btn = QPushButton(" Start")
        self.start_btn.setIcon(QIcon(os.path.join(_img_dir, "start-button.png")))
        self.start_btn.clicked.connect(self._on_start)
        self.start_btn.setMinimumHeight(36)
        self.start_btn.setEnabled(False)
        right_layout.addWidget(self.start_btn, 1, 0)

        self.stop_btn = QPushButton(" Stop")
        self.stop_btn.setIcon(QIcon(os.path.join(_img_dir, "stop-button.png")))
        self.stop_btn.setMinimumHeight(36)
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self._on_stop)
        right_layout.addWidget(self.stop_btn, 1, 1)

        self.kill_btn = QPushButton(" Kill CHROME")
        self.kill_btn.setIcon(QIcon(os.path.join(_img_dir, "kill.png")))
        self.kill_btn.setMinimumHeight(36)
        self.kill_btn.clicked.connect(self._on_kill)
        right_layout.addWidget(self.kill_btn, 1, 2)

        # Icon-only menu button under the light/dark theme switch (row 1, col 3):
        # no text, transparent background, no border.
        self.menu_btn = QPushButton()
        self.menu_btn.setObjectName("menu_btn")
        self.menu_btn.setIcon(QIcon(os.path.join(_img_dir, "menu.png")))
        self.menu_btn.setIconSize(QSize(22, 22))
        self.menu_btn.setToolTip("Menu")
        self.menu_btn.setAccessibleName("Menu")
        self.menu_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.menu_btn.setFlat(True)
        self.menu_btn.setStyleSheet(
            "QPushButton#menu_btn { background: transparent; border: none; padding: 0px;"
            " min-width: 36px; max-width: 36px; min-height: 36px; max-height: 36px; }"
            "QPushButton#menu_btn:hover { background: rgba(212, 175, 55, 60); border: none; }"
            "QPushButton#menu_btn:pressed { background: rgba(212, 175, 55, 120); border: none; }"
            "QPushButton#menu_btn:disabled { background: transparent; border: none; }"
        )
        self.menu_btn.setFixedSize(36, 36)
        self.menu_btn.clicked.connect(self.on_display_columns)
        right_layout.addWidget(
            self.menu_btn, 1, 3,
            Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
        )

        top_layout.addWidget(right_controls_frame, 0, 4, 2, 1, Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(top_frame)

        cat_frame = QFrame()
        cat_layout = QHBoxLayout(cat_frame)
        cat_layout.setContentsMargins(10, 6, 10, 6)
        cat_layout.setSpacing(6)
        cat_layout.addWidget(QLabel("\U0001F4C1 Category:"))
        self.cat_combo = QComboBox()
        self.cat_combo.setMinimumWidth(180)
        self.cat_combo.setMinimumHeight(36)
        self.cat_combo.currentTextChanged.connect(self.on_category_changed)
        cat_layout.addWidget(self.cat_combo)

        _cat_icon_size = QSize(22, 22)
        new_cat_btn = QPushButton()
        new_cat_btn.setObjectName("cat_icon_btn")
        new_cat_btn.setIcon(QIcon(os.path.join(_img_dir, "add.png")))
        new_cat_btn.setIconSize(_cat_icon_size)
        new_cat_btn.setMinimumWidth(44)
        new_cat_btn.setMaximumWidth(44)
        new_cat_btn.setMinimumHeight(36)
        new_cat_btn.setToolTip("New Category")
        new_cat_btn.setAccessibleName("New Category")
        new_cat_btn.clicked.connect(self.on_new_category)
        del_cat_btn = QPushButton()
        del_cat_btn.setObjectName("cat_icon_btn")
        del_cat_btn.setIcon(QIcon(os.path.join(_img_dir, "delete.png")))
        del_cat_btn.setIconSize(_cat_icon_size)
        del_cat_btn.setMinimumWidth(44)
        del_cat_btn.setMaximumWidth(44)
        del_cat_btn.setMinimumHeight(36)
        del_cat_btn.setToolTip("Delete Category")
        del_cat_btn.setAccessibleName("Delete Category")
        del_cat_btn.clicked.connect(self.on_delete_category)
        cat_layout.addWidget(new_cat_btn)
        cat_layout.addWidget(del_cat_btn)
        self.facebook_btn = QPushButton("FACEBOOK")
        self.facebook_btn.setObjectName("view_switch_btn")
        self.facebook_btn.setIcon(QIcon(os.path.join(_img_dir, "facebook.png")))
        self.facebook_btn.setIconSize(_cat_icon_size)
        self.facebook_btn.setMinimumHeight(36)
        self.facebook_btn.setCheckable(True)
        self.facebook_btn.setChecked(True)
        self.facebook_btn.clicked.connect(self.on_facebook)

        self.page_btn = QPushButton("PAGE")
        self.page_btn.setObjectName("view_switch_btn")
        self.page_btn.setIcon(QIcon(os.path.join(_img_dir, "page.png")))
        self.page_btn.setIconSize(_cat_icon_size)
        self.page_btn.setMinimumHeight(36)
        self.page_btn.setCheckable(True)
        self.page_btn.clicked.connect(self.on_page)

        # BATCH RUN sits centred between the FACEBOOK and PAGE view buttons.
        self.batch_btn = QPushButton(" BATCH RUN")
        self.batch_btn.setObjectName("batch_tab_btn")
        self.batch_btn.setIcon(QIcon(os.path.join(_img_dir, "action.png")))
        self.batch_btn.setIconSize(_cat_icon_size)
        self.batch_btn.setMinimumHeight(36)
        self.batch_btn.setToolTip("Run multiple tasks in one continuous Chrome session")
        self.batch_btn.clicked.connect(self.on_batch_run)

        view_switch_widget = QWidget()
        view_switch_layout = QHBoxLayout(view_switch_widget)
        view_switch_layout.setContentsMargins(0, 2, 0, 2)
        view_switch_layout.setSpacing(10)
        view_switch_layout.addStretch(1)
        view_switch_layout.addWidget(self.facebook_btn)
        view_switch_layout.addWidget(self.batch_btn)
        view_switch_layout.addWidget(self.page_btn)
        view_switch_layout.addStretch(1)

        # Subtle tab-bar animations (sliding indicator, hover/press wash, run pulse).
        self.tab_anim = TabBarAnimator(
            view_switch_widget,
            (self.facebook_btn, self.batch_btn, self.page_btn),
            self,
        )
        self.tab_anim.set_theme(getattr(self, "_theme", "dark"))
        self.tab_anim.set_active(self.facebook_btn, animate=False)

        self._view_btn_group = None
        try:
            from PySide6.QtWidgets import QButtonGroup
            self._view_btn_group = QButtonGroup(self)
            self._view_btn_group.setExclusive(True)
            self._view_btn_group.addButton(self.facebook_btn, 0)
            self._view_btn_group.addButton(self.page_btn, 1)
        except Exception:
            pass

        cat_layout.addStretch()
        import_btn = QPushButton(" Import")
        import_btn.setIcon(QIcon(os.path.join(_img_dir, "import.png")))
        import_btn.setIconSize(_cat_icon_size)
        import_btn.setMinimumHeight(36)
        import_btn.clicked.connect(self.on_import)
        cat_layout.addWidget(import_btn)

        search_label = QLabel("\U0001F50D Search UID:")
        search_label.setMinimumHeight(36)
        cat_layout.addWidget(search_label)
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("\U0001F50D Filter UID...")
        self.search_input.setMinimumWidth(160)
        self.search_input.setMinimumHeight(36)
        self.search_input.textChanged.connect(self.on_search)
        cat_layout.addWidget(self.search_input)

        layout.addWidget(view_switch_widget)
        layout.addWidget(cat_frame)

        # Stacked widget to switch between Facebook accounts and Pages
        self._stacked_widget = QStackedWidget()

        # Facebook Accounts Table (index 0)
        self.table = QTableWidget(0, len(FB_COLUMNS))
        self.table.setHorizontalHeaderLabels(FB_COLUMNS)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.DoubleClicked)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self.on_table_context_menu)
        self.table.itemSelectionChanged.connect(self.on_selection_changed)
        self.table.cellChanged.connect(self.on_cell_changed)
        self.facebook_table = self.table
        self._stacked_widget.addWidget(self.table)

        # Page Table (index 1) - new Page management table
        self.page_table = QTableWidget(0, len(TABLE_KEYS_PAGE))
        self.page_table.setHorizontalHeaderLabels(TABLE_KEYS_PAGE)
        self.page_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.page_table.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
        self.page_table.setEditTriggers(QTableWidget.EditTrigger.DoubleClicked)
        self.page_table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.page_table.customContextMenuRequested.connect(self.on_page_table_context_menu)
        self.page_table.itemSelectionChanged.connect(self.on_selection_changed)
        self.page_table.cellChanged.connect(self.on_page_cell_changed)
        self._stacked_widget.addWidget(self.page_table)

        layout.addWidget(self._stacked_widget)
        self._view_mode = "accounts"
        self._row_height = 34
        self.table.setWordWrap(False)
        header = self.table.horizontalHeader()
        header.setHighlightSections(False)
        header.setCascadingSectionResizes(False)
        header.setMinimumSectionSize(60)
        header.setStretchLastSection(True)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(0, 60)
        for col in range(1, len(FB_COLUMNS)):
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)
        for col, width in {
            1: 180, 2: 110, 3: 110, 4: 100,
            5: 90, 6: 100, 7: 130, 8: 140, 9: 80,
            10: 110, 11: 150, 12: 180, 13: 130, 14: 110,
            15: 220, 16: 200, 17: 120,
        }.items():
            self.table.setColumnWidth(col, width)
        header.setSectionResizeMode(STATUS_COL, QHeaderView.ResizeMode.Stretch)
        vheader = self.table.verticalHeader()
        vheader.setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        vheader.setDefaultSectionSize(self._row_height)
        vheader.setMinimumSectionSize(self._row_height)
        vheader.setMaximumSectionSize(self._row_height)
        vheader.setDefaultAlignment(Qt.AlignmentFlag.AlignCenter)
        vheader.setHighlightSections(False)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.DoubleClicked)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self.on_table_context_menu)
        self.table.itemSelectionChanged.connect(self.on_selection_changed)
        self.table.setAlternatingRowColors(True)
        self.table.setSortingEnabled(True)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._recalc_table_layout()

        self.footer_label = QLabel("Total accounts: 0")
        self.cpu_label = QLabel("CPU: 0%")
        self.cpu_label.setObjectName("cpu_label")
        self.cpu_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.net_label = QLabel("NET: -- ms")
        self.net_label.setObjectName("net_label")
        self.net_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.ram_label = QLabel("RAM: 0%")
        self.ram_label.setObjectName("ram_label")
        self.ram_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        footer_layout = QHBoxLayout()
        footer_layout.setContentsMargins(0, 0, 0, 0)
        footer_layout.addWidget(self.footer_label)
        footer_layout.addStretch()
        footer_layout.addWidget(self.net_label)
        footer_layout.addSpacing(16)
        footer_layout.addWidget(self.cpu_label)
        footer_layout.addSpacing(16)
        footer_layout.addWidget(self.ram_label)
        layout.addLayout(footer_layout)

        self._monitor_timer = QTimer(self)
        self._monitor_timer.timeout.connect(self._update_system_monitor)
        self._monitor_timer.start(2000)
        self._update_system_monitor()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "table"):
            self._recalc_table_layout()

    def cat_path(self, name):
        return os.path.join(DATA_DIR, f"{name}.json")

    def _load_config(self):
        try:
            os.makedirs(CONFIG_DIR, exist_ok=True)
            if os.path.exists(CONFIG_FILE):
                with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                    cfg = json.load(f)
                    raw_copy = cfg.get("copy_columns", list(range(len(COPY_KEYS))))
                    raw_import = cfg.get("import_columns", list(DEFAULT_IMPORT_COLUMNS))
                    schema = int(cfg.get("column_schema", 1))
                    if schema < 2:
                        raw_copy = [i + 4 if i >= 5 else i for i in raw_copy]
                        raw_import = [i + 4 if i >= 5 else i for i in raw_import]
                        schema = 2
                        self._column_schema_migrated = True
                    if schema < 3:
                        dob_after = TABLE_KEYS.index("Date of birth")
                        raw_copy = [i + 1 if i >= dob_after else i for i in raw_copy]
                        raw_import = [i + 1 if i >= dob_after else i for i in raw_import]
                        schema = 3
                        self._column_schema_migrated = True
                    if schema < 4:
                        raw_copy = [
                            (i + 2 if i >= 8 else (i + 1 if i >= 6 else i))
                            for i in raw_copy
                        ]
                        raw_import = [
                            (i + 2 if i >= 7 else (i + 1 if i >= 5 else i))
                            for i in raw_import
                        ]
                        schema = 4
                        self._column_schema_migrated = True
                    if schema < 5:
                        # "Primary location" column inserted after "Location".
                        primary_at = FB_COLUMNS.index("Primary location")
                        raw_copy = [i + 1 if i >= primary_at else i for i in raw_copy]
                        raw_import = [
                            i + 1 if i >= (primary_at - 1) else i
                            for i in raw_import
                        ]
                        schema = 5
                        self._column_schema_migrated = True
                    self._copy_columns = [i for i in raw_copy if 0 <= i < len(COPY_KEYS)]
                    self._import_columns = [i for i in raw_import if 0 <= i < len(IMPORT_KEYS)]
                    self._angkorphonesms_api_key = cfg.get("angkorphonesms_api_key", "")
                    self._angkorphonesms_country = cfg.get("angkorphonesms_country", "KH")
                    self._yshshopmails_api_key = cfg.get("yshshopmails_api_key", "")
                    self._yshshopmails_service = cfg.get("yshshopmails_service", "facebook")
                    self._verify_use_angkor = cfg.get("verify_use_angkor", True)
                    self._verify_use_ysh = cfg.get("verify_use_ysh", True)
                    self._yandex_username = cfg.get("yandex_username", "")
                    self._yandex_password = cfg.get("yandex_password", "")
                    self._setup_enable_2fa = cfg.get("setup_enable_2fa", False)
                    self._setup_remove_old = cfg.get("setup_remove_old", False)
                    self._setup_remove_phone = cfg.get("setup_remove_phone", False)
                    self._setup_add_yandex = cfg.get("setup_add_yandex", False)
                    self._setup_upload_profile = cfg.get("setup_upload_profile", False)
                    self._setup_profile_folder = cfg.get("setup_profile_folder", "")
                    self._setup_upload_cover = cfg.get("setup_upload_cover", False)
                    self._setup_cover_folder = cfg.get("setup_cover_folder", "")
                    self._thread_count = cfg.get("thread_count", 1)
                    self._create_acc_num_browsers = cfg.get("create_acc_num_browsers", 4)
                    self._create_acc_num_loops = cfg.get("create_acc_num_loops", 1)
                    self._create_acc_language = cfg.get("create_acc_language", "English")
                    self._create_acc_password_mode = cfg.get("create_acc_password_mode", "Random")
                    self._create_acc_manual_password = cfg.get("create_acc_manual_password", "")
                    self._create_acc_browser_mode = cfg.get("create_acc_browser_mode", "Chrome")
                    self._create_acc_registration_mode = cfg.get("create_acc_registration_mode", "Phone")
                    self._create_acc_country = cfg.get("create_acc_country", "Khmer")
                    self._create_acc_fix_phone = cfg.get("create_acc_fix_phone", False)
                    self._create_acc_custom_prefix = cfg.get("create_acc_custom_prefix", "")
                    self._create_acc_random_digits = cfg.get("create_acc_random_digits", 6)
                    self._create_acc_email_domains = cfg.get("create_acc_email_domains", {"hotmail": False, "gmail": False, "yahoo": False, "yandex": False})
                    self._active_account_config = cfg.get("active_account_config", {})
                    self._post_reel_configs = cfg.get("post_reel_configs", {})
                    _legacy = cfg.get("post_reel_config", {})
                    if _legacy and not self._post_reel_configs:
                        self._post_reel_configs["_default"] = _legacy
                    self._create_page_default_config = normalize_create_page_config(
                        cfg.get("create_page_config", {})
                    )
                    raw_cp_configs = cfg.get("create_page_configs", {})
                    self._create_page_configs = (
                        {
                            k: normalize_create_page_config(v)
                            for k, v in raw_cp_configs.items()
                            if isinstance(v, dict)
                        }
                        if isinstance(raw_cp_configs, dict) else {}
                    )
                    if isinstance(self._create_page_configs.get("_default"), dict):
                        self._create_page_default_config = normalize_create_page_config(
                            self._create_page_configs["_default"]
                        )
                    else:
                        self._create_page_configs["_default"] = dict(self._create_page_default_config)
                    self._selected_monitor = cfg.get("selected_monitor", 0)
                    self._theme = "dark"
                    raw_visible = cfg.get("visible_columns")
                    if isinstance(raw_visible, list):
                        wanted = {str(x) for x in raw_visible}
                        picked = [c for c in FB_COLUMNS if c in wanted]
                        if raw_visible and not picked:
                            picked = list(FB_COLUMNS)  # unknown/corrupt names -> default
                        self._visible_columns = picked
                    raw_visible_pages = cfg.get("visible_page_columns")
                    if isinstance(raw_visible_pages, list):
                        wanted_pages = {str(x) for x in raw_visible_pages}
                        picked_pages = [c for c in TABLE_KEYS_PAGE if c in wanted_pages]
                        if raw_visible_pages and not picked_pages:
                            picked_pages = list(TABLE_KEYS_PAGE)  # unknown/corrupt names -> default
                        self._visible_page_columns = picked_pages
                    self._auto_login_use_mail = bool(cfg.get("auto_login_use_mail", False))
                    self._auto_login_use_uid = bool(cfg.get("auto_login_use_uid", False))
                    self._auto_login_no_2fa = bool(cfg.get("auto_login_no_2fa", False))
                    self._unlock_282_api_key = str(cfg.get("unlock_282_api_key", "") or "").strip()
                    self._unlock_282_ua_url = (
                        str(cfg.get("unlock_282_ua_url", "") or DEFAULT_UNLOCK_282_UA_URL).strip()
                        or DEFAULT_UNLOCK_282_UA_URL
                    )
                    try:
                        self._unlock_282_timeout = max(5, min(1800, int(cfg.get("unlock_282_timeout", 120) or 120)))
                    except (TypeError, ValueError):
                        self._unlock_282_timeout = 120
                    try:
                        self._unlock_282_retries = max(1, min(20, int(cfg.get("unlock_282_retries", 3) or 3)))
                    except (TypeError, ValueError):
                        self._unlock_282_retries = 3
                    self._unlock_282_upload_image = str(cfg.get("unlock_282_upload_image", "") or "").strip()
                    self._unlock_282_random_image = bool(cfg.get("unlock_282_random_image", False))
                    self._unlock_282_delete_used = bool(cfg.get("unlock_282_delete_used", False))
                    raw_batch = cfg.get("batch_run_config")
                    if isinstance(raw_batch, dict):
                        raw_steps = raw_batch.get("steps") if isinstance(raw_batch.get("steps"), list) else []
                        raw_order = raw_batch.get("order") if isinstance(raw_batch.get("order"), list) else []
                        batch_err = str(raw_batch.get("on_error", "skip") or "skip")
                        try:
                            batch_delay = max(0, min(300, int(raw_batch.get("delay", 3) or 0)))
                        except (TypeError, ValueError):
                            batch_delay = 3
                        self._batch_run_config = {
                            "steps": [s for s in raw_steps if s in BATCH_TASK_ORDER],
                            "order": [s for s in raw_order if s in BATCH_TASK_ORDER],
                            "on_error": batch_err if batch_err in BATCH_ON_ERROR_VALUES else "skip",
                            "delay": batch_delay,
                            "reuse_settings": bool(raw_batch.get("reuse_settings", True)),
                        }
                    raw_chrome = cfg.get("chrome_option", {})
                    self._chrome_options = {
                        "monitor_index": int(raw_chrome.get("monitor_index", self._selected_monitor)),
                        "grid_columns": int(raw_chrome.get("grid_columns", self._active_account_config.get("grid_columns", 4))),
                        "scale_factor": str(raw_chrome.get("scale_factor", self._active_account_config.get("scale_factor", "0.7"))),
                        "fit_mode": str(raw_chrome.get("fit_mode", "grid")),
                        "min_window_width": int(raw_chrome.get("min_window_width", 500)),
                    }
                    self._chrome_manager = bool(cfg.get("chrome_manager", False))
                    raw_main_geo = cfg.get("main_geometry")
                    self._main_geometry = raw_main_geo if isinstance(raw_main_geo, dict) else None
                    raw_cm_geo = cfg.get("chrome_manager_geometry")
                    self._chrome_manager_geometry = raw_cm_geo if isinstance(raw_cm_geo, dict) else None
                    try:
                        self._chrome_manager_slot_w_pct = max(
                            10, min(49, int(cfg.get("chrome_manager_slot_w_pct", 20) or 20))
                        )
                    except (TypeError, ValueError):
                        self._chrome_manager_slot_w_pct = 20
                    try:
                        self._chrome_manager_slot_h_pct = max(
                            10, min(49, int(cfg.get("chrome_manager_slot_h_pct", 20) or 20))
                        )
                    except (TypeError, ValueError):
                        self._chrome_manager_slot_h_pct = 20
                    self._auto_update_enabled = bool(cfg.get("auto_update_enabled", True))
                    self._update_check_on_startup = bool(cfg.get("update_check_on_startup", True))
                    self._update_repo_owner = str(cfg.get("update_repo_owner", APP_UPDATE_OWNER) or APP_UPDATE_OWNER).strip()
                    self._update_repo_name = str(cfg.get("update_repo_name", APP_UPDATE_REPO) or APP_UPDATE_REPO).strip()
        except Exception:
            pass

    def _save_config(self):
        try:
            os.makedirs(CONFIG_DIR, exist_ok=True)
            payload = {}
            if os.path.exists(CONFIG_FILE):
                try:
                    with open(CONFIG_FILE, "r", encoding="utf-8") as rf:
                        loaded = json.load(rf)
                    if isinstance(loaded, dict):
                        payload.update(loaded)
                except Exception:
                    pass
            payload.update({
                    "column_schema": 5,
                    "copy_columns": self._copy_columns,
                    "import_columns": self._import_columns,
                    "angkorphonesms_api_key": self._angkorphonesms_api_key,
                    "angkorphonesms_country": self._angkorphonesms_country,
                    "yshshopmails_api_key": self._yshshopmails_api_key,
                    "yshshopmails_service": self._yshshopmails_service,
                    "verify_use_angkor": self._verify_use_angkor,
                    "verify_use_ysh": self._verify_use_ysh,
                    "yandex_username": self._yandex_username,
                    "yandex_password": self._yandex_password,
                    "setup_enable_2fa": self._setup_enable_2fa,
                    "setup_remove_old": self._setup_remove_old,
                    "setup_remove_phone": self._setup_remove_phone,
                    "setup_add_yandex": self._setup_add_yandex,
                    "setup_upload_profile": self._setup_upload_profile,
                    "setup_profile_folder": self._setup_profile_folder,
                    "setup_upload_cover": self._setup_upload_cover,
                    "setup_cover_folder": self._setup_cover_folder,
                    "thread_count": self._thread_count,
                    "create_acc_num_browsers": self._create_acc_num_browsers,
                    "create_acc_num_loops": self._create_acc_num_loops,
                    "create_acc_language": self._create_acc_language,
                    "create_acc_password_mode": self._create_acc_password_mode,
                    "create_acc_manual_password": self._create_acc_manual_password,
                    "create_acc_browser_mode": self._create_acc_browser_mode,
                    "create_acc_registration_mode": self._create_acc_registration_mode,
                    "create_acc_country": self._create_acc_country,
                    "create_acc_fix_phone": self._create_acc_fix_phone,
                    "create_acc_custom_prefix": self._create_acc_custom_prefix,
                    "create_acc_random_digits": self._create_acc_random_digits,
                    "create_acc_email_domains": self._create_acc_email_domains,
                    "active_account_config": self._active_account_config,
                    "post_reel_configs": self._post_reel_configs,
                    "create_page_config": self._create_page_default_config,
                    "create_page_configs": self._create_page_configs,
                    "chrome_option": self._chrome_options,
                    "chrome_manager": bool(getattr(self, "_chrome_manager", False)),
                    "main_geometry": getattr(self, "_main_geometry", None),
                    "chrome_manager_geometry": getattr(self, "_chrome_manager_geometry", None),
                    "chrome_manager_slot_w_pct": int(getattr(self, "_chrome_manager_slot_w_pct", 20) or 20),
                    "chrome_manager_slot_h_pct": int(getattr(self, "_chrome_manager_slot_h_pct", 20) or 20),
                    "auto_update_enabled": bool(getattr(self, "_auto_update_enabled", True)),
                    "update_check_on_startup": bool(getattr(self, "_update_check_on_startup", True)),
                    "update_repo_owner": str(getattr(self, "_update_repo_owner", APP_UPDATE_OWNER) or APP_UPDATE_OWNER).strip(),
                    "update_repo_name": str(getattr(self, "_update_repo_name", APP_UPDATE_REPO) or APP_UPDATE_REPO).strip(),
                    "selected_monitor": self._selected_monitor,
                    "theme": "dark",
                    "visible_columns": list(self._visible_columns),
                    "visible_page_columns": list(self._visible_page_columns),
                    "auto_login_use_mail": self._auto_login_use_mail,
                    "auto_login_use_uid": self._auto_login_use_uid,
                    "auto_login_no_2fa": self._auto_login_no_2fa,
                    "unlock_282_api_key": self._unlock_282_api_key,
                    "unlock_282_ua_url": self._unlock_282_ua_url or DEFAULT_UNLOCK_282_UA_URL,
                    "unlock_282_timeout": int(self._unlock_282_timeout or 120),
                    "unlock_282_retries": int(self._unlock_282_retries or 3),
                    "unlock_282_upload_image": self._unlock_282_upload_image,
                    "unlock_282_random_image": bool(self._unlock_282_random_image),
                    "unlock_282_delete_used": bool(self._unlock_282_delete_used),
                    "batch_run_config": dict(self._batch_run_config),
            })
            with open(CONFIG_FILE, "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=2)
        except Exception:
            pass

    @staticmethod
    def _normalize_account(entry):
        if not isinstance(entry, dict):
            return entry
        if not entry.get("Gender") and entry.get("gender"):
            entry["Gender"] = str(entry.get("gender") or "")
        fc = entry.get("Friend Count")
        if fc in (None, ""):
            fc = entry.get("Friend")
        if fc in (None, ""):
            fc = entry.get("friend_count")
        if fc is not None and str(fc) != "":
            entry["Friend Count"] = str(fc)
        entry.pop("friend_count", None)
        for key in TABLE_KEYS:
            entry.setdefault(key, "")
        if not str(entry.get("Status") or "").strip():
            entry["Status"] = str(entry.get("status") or "")
        entry.setdefault("status", "")
        entry["Friend"] = str(entry.get("Friend Count", "") or "")
        return entry

    def _normalize_category_data(self, cat_data):
        if not isinstance(cat_data, dict):
            return {"no": 1, "accounts": [], "pages": [], "page_no": 1}
        if not isinstance(cat_data.get("accounts"), list):
            cat_data["accounts"] = []
        cat_data.setdefault("no", len(cat_data["accounts"]) + 1)
        for entry in cat_data["accounts"]:
            self._normalize_account(entry)
        return cat_data

    def load_data(self):
        self.categories = {}
        if not os.path.exists(DATA_DIR):
            os.makedirs(DATA_DIR, exist_ok=True)
        for fname in os.listdir(DATA_DIR):
            if fname.endswith(".json"):
                cat_name = fname[:-5]
                try:
                    with open(os.path.join(DATA_DIR, fname), "r", encoding="utf-8") as f:
                        self.categories[cat_name] = self._normalize_category_data(json.load(f))
                except Exception:
                    pass
        if not self.categories:
            self.categories["Default"] = {"no": 1, "accounts": [], "pages": [], "page_no": 1}
            self.save_category("Default")
        for cat in self.categories:
            self.cat_combo.addItem(cat)
        self.cat_combo.setCurrentText("Default")
        self._recalc_table_layout()

    def save_category(self, name):
        try:
            os.makedirs(DATA_DIR, exist_ok=True)
            if name in self.categories:
                self._normalize_category_data(self.categories[name])
            with open(self.cat_path(name), "w", encoding="utf-8") as f:
                json.dump(self.categories[name], f, indent=2, ensure_ascii=False)
        except Exception as e:
            QMessageBox.critical(self, "Error", f"Failed to save '{name}': {e}")

    def save_data(self):
        for cat in self.categories:
            self.save_category(cat)

    def on_category_changed(self, cat):
        if not cat:
            return
        self.current_cat = cat
        self.refresh_table()
        self.refresh_page_table()

    def _current_table(self):
        if getattr(self, "_view_mode", "accounts") == "pages":
            return self.page_table
        return self.table

    def _on_function_toggled(self, checked):
        """Handle Facebook/Page button toggling"""
        if self.facebook_btn.isChecked():
            self._switch_view("accounts")
        elif self.page_btn.isChecked():
            self._switch_view("pages")

    def _switch_view(self, mode):
        self._view_mode = mode
        # Batch Run works on the accounts (Facebook) table only.
        self.batch_btn.setEnabled(mode != "pages")
        if mode == "pages":
            self._stacked_widget.setCurrentIndex(1)
            self.facebook_btn.setChecked(False)
            self.page_btn.setChecked(True)
            self.search_input.setPlaceholderText("\U0001F50D Filter PID / Page / Admin...")
            self.refresh_page_table()
        else:
            self._stacked_widget.setCurrentIndex(0)
            self.facebook_btn.setChecked(True)
            self.page_btn.setChecked(False)
            self.search_input.setPlaceholderText("\U0001F50D Filter UID...")
            self.refresh_table()
        self.on_search(self.search_input.text())
        self.update_footer()
        self._update_start_enabled()
        self._update_tab_indicator()

    def _update_tab_indicator(self):
        """Slide the tab-bar highlight to the active tab (batch popup/run > view tab)."""
        anim = getattr(self, "tab_anim", None)
        if anim is None:
            return
        if getattr(self, "_batch_popup_open", False) or (
            self._active_batches and self._batch_worker is not None
        ):
            anim.set_active(self.batch_btn)
        elif getattr(self, "_view_mode", "accounts") == "pages":
            anim.set_active(self.page_btn)
        else:
            anim.set_active(self.facebook_btn)

    def on_new_category(self):
        name, ok = QInputDialog.getText(self, "New Category", "Category name:")
        if ok and name.strip():
            name = name.strip()
            if name in self.categories:
                QMessageBox.warning(self, "Warning", "Category already exists.")
                return
            self.categories[name] = {"no": 1, "accounts": [], "pages": [], "page_no": 1}
            self.cat_combo.addItem(name)
            self.cat_combo.setCurrentText(name)
            self.save_category(name)

    def on_delete_category(self):
        cat = self.cat_combo.currentText()
        if not cat or cat == "Default":
            QMessageBox.warning(self, "Warning", "Cannot delete Default category.")
            return
        confirm = QMessageBox.question(
            self, "Confirm", f"Delete category '{cat}' and all its accounts?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        if confirm == QMessageBox.StandardButton.Yes:
            path = self.cat_path(cat)
            if os.path.exists(path):
                os.remove(path)
            del self.categories[cat]
            idx = self.cat_combo.findText(cat)
            if idx >= 0:
                self.cat_combo.removeItem(idx)

    def on_facebook(self):
        """Switch to Facebook accounts view"""
        self._switch_view("accounts")

    def on_page(self):
        """Switch to Page view"""
        self._switch_view("pages")

    def _pages_for_current(self):
        if self.current_cat not in self.categories:
            return []
        data = self.categories[self.current_cat]
        data.setdefault("pages", [])
        data.setdefault("page_no", 1)
        return data["pages"]

    def _status_color(self, status):
        if self._theme == "light":
            return QColor("#1a1a1a") if status == "Live" else QColor("#cc0000")
        return QColor("#f5d061") if status == "Live" else QColor(Qt.GlobalColor.red)

    def _waiting_color(self):
        if self._theme == "light":
            return QColor("#b8860b")
        return QColor(Qt.GlobalColor.yellow)

    def _chrome_config(self):
        return {
            "grid_columns": int(self._chrome_options.get("grid_columns", 4)),
            "scale_factor": str(self._chrome_options.get("scale_factor", "0.7")),
            "fit_mode": str(self._chrome_options.get("fit_mode", "grid")),
            "min_window_width": int(self._chrome_options.get("min_window_width", 500)),
        }

    def _chrome_monitor(self):
        return int(self._chrome_options.get("monitor_index", self._selected_monitor))

    def _show_chrome_manager(self):
        """Popup monitor of the app's Chrome windows (Settings: Chrome Manager)."""
        if not getattr(self, "_chrome_manager", False):
            return None
        try:
            dlg = getattr(self, "_chrome_manager_dialog", None)
            if dlg is None:
                # Independent top-level window (no Qt parent/owner): own taskbar
                # button, normal Z-order - main can cover it, clicking it raises
                # it over main.
                dlg = ChromeManagerDialog(
                    None, on_geometry_changed=self._on_chrome_manager_geometry_changed,
                    slot_percent=(getattr(self, "_chrome_manager_slot_w_pct", 20),
                                  getattr(self, "_chrome_manager_slot_h_pct", 20)),
                )
                self._chrome_manager_dialog = dlg
                if isinstance(getattr(self, "_chrome_manager_geometry", None), dict):
                    try:
                        dlg.restore_geometry(self._chrome_manager_geometry)
                    except Exception:
                        pass
            try:
                cols = int(self._chrome_options.get("grid_columns", 0) or 0)
                if cols > 0:
                    dlg.set_columns(cols)
            except Exception:
                pass
            try:
                dlg.set_slot_percent(
                    int(getattr(self, "_chrome_manager_slot_w_pct", 20) or 20),
                    int(getattr(self, "_chrome_manager_slot_h_pct", 20) or 20),
                )
            except Exception:
                pass
            dlg.show()
            dlg.raise_()
            dlg.activateWindow()
            try:
                dlg.refresh()
            except Exception:
                pass
            return dlg
        except Exception:
            return None

    def _on_chrome_manager_geometry_changed(self, state):
        """Chrome Manager moved/resized/closed: remember (and persist) its geometry."""
        if isinstance(state, dict):
            self._chrome_manager_geometry = dict(state)
        else:
            return
        try:
            self._save_config()
        except Exception:
            pass

    # -- window geometry persistence (main + Chrome Manager) ----------------
    def _main_geometry_state(self):
        maximized = bool(self.isMaximized() or self.isFullScreen())
        geo = self.normalGeometry() if maximized else self.geometry()
        return {
            "x": int(geo.x()), "y": int(geo.y()),
            "w": int(geo.width()), "h": int(geo.height()),
            "maximized": maximized,
        }

    @staticmethod
    def _clamp_geometry_to_screens(geo):
        screens = []
        try:
            screens = QApplication.screens() or []
        except Exception:
            screens = []
        for scr in screens:
            area = scr.availableGeometry()
            inter = area.intersected(geo)
            if inter.width() >= 120 and inter.height() >= 60:
                x = min(max(geo.x(), area.x() - geo.width() + 160), area.right() - 160)
                y = min(max(geo.y(), area.y()), area.bottom() - 60)
                return QRect(int(x), int(y), int(geo.width()), int(geo.height()))
        primary = None
        try:
            primary = QApplication.primaryScreen()
        except Exception:
            primary = None
        if primary is None:
            return geo
        area = primary.availableGeometry()
        return QRect(area.x() + 40, area.y() + 30, max(600, area.width() - 80), max(400, area.height() - 60))

    def _restore_main_geometry(self):
        state = getattr(self, "_main_geometry", None)
        if not isinstance(state, dict):
            return False
        try:
            w = max(self.minimumWidth(), int(state.get("w", 1400)))
            h = max(self.minimumHeight(), int(state.get("h", 800)))
            x = int(state.get("x", 80))
            y = int(state.get("y", 60))
        except (TypeError, ValueError):
            return False
        geo = self._clamp_geometry_to_screens(QRect(x, y, w, h))
        try:
            self.setGeometry(geo)
            if state.get("maximized"):
                self.showMaximized()
            return True
        except Exception:
            return False

    def _save_window_state(self):
        """Store main + Chrome Manager geometry into the config (on app exit)."""
        try:
            self._main_geometry = self._main_geometry_state()
        except Exception:
            pass
        dlg = getattr(self, "_chrome_manager_dialog", None)
        if dlg is not None:
            try:
                self._chrome_manager_geometry = dlg.geometry_state()
            except Exception:
                pass
        self._save_config()

    def closeEvent(self, event):
        try:
            self._save_window_state()
        except Exception:
            pass
        dlg = getattr(self, "_chrome_manager_dialog", None)
        if dlg is not None:
            try:
                # Release embedded Chromes back to the desktop, then close the
                # manager window (it must never hide/freeze the main window).
                dlg.close()
            except Exception:
                pass
        try:
            super().closeEvent(event)
        except Exception:
            event.accept()

    def _attach_chrome_slot(self, owner, driver, title="", status="", attempts=8):
        """Embed the Chrome window of a Selenium driver into the manager grid."""
        if not getattr(self, "_chrome_manager", False):
            return None
        dlg = self._show_chrome_manager()
        if dlg is None:
            return None
        try:
            hwnd = find_driver_hwnd(driver, timeout=0.25)
        except Exception:
            hwnd = None
        if hwnd:
            try:
                return dlg.add_slot(owner, hwnd=hwnd, driver=driver, title=title, status=status)
            except Exception:
                return None
        if attempts > 0:
            QTimer.singleShot(
                400, lambda: self._attach_chrome_slot(owner, driver, title, status, attempts - 1)
            )
        return None

    def _on_worker_driver_ready(self, driver):
        """Queued slot: a worker created its Chrome driver (embed it if enabled)."""
        if not getattr(self, "_chrome_manager", False):
            return
        worker = None
        try:
            worker = self.sender()
        except Exception:
            worker = None
        owner = str(getattr(worker, "_chrome_owner", "") or "")
        title = str(getattr(worker, "_chrome_title", "") or "")
        status = str(getattr(worker, "_chrome_status", "") or "")
        if not owner:
            return
        if isinstance(worker, BatchRunWorker):
            entry = getattr(worker, "entry", None) or {}
            uid = str(entry.get("UID", "") or "").strip() if isinstance(entry, dict) else ""
            name = str(entry.get("Name", "") or "").strip() if isinstance(entry, dict) else ""
            title = name or uid or "Account"
            status = status or "BATCH RUN"
            owner = f"{owner}:{uid or name or 'acct'}"
            try:
                worker._chrome_owner_current = owner
            except Exception:
                pass
        self._attach_chrome_slot(owner, driver, title or "Account", status)

    def _update_chrome_slot(self, owner, status="", title=""):
        dlg = getattr(self, "_chrome_manager_dialog", None)
        if dlg is None or not owner:
            return
        try:
            if status:
                dlg.update_status(owner, status)
            if title:
                dlg.set_title(owner, title)
        except Exception:
            pass

    def _remove_chrome_slot(self, owner, restore=True, close_chrome=False):
        dlg = getattr(self, "_chrome_manager_dialog", None)
        if dlg is None or not owner:
            return 0
        try:
            return dlg.remove_owner(owner, restore=restore, close_chrome=close_chrome)
        except Exception:
            return 0

    def _kill_embedded_chrome(self):
        dlg = getattr(self, "_chrome_manager_dialog", None)
        if dlg is None:
            return 0
        try:
            return dlg.kill_all()
        except Exception:
            return 0

    def _wire_chrome_manager(self, worker, owner, title="", status="", remove_on_finish=True):
        """Let any task worker embed its Chrome in the Chrome Manager (if enabled).

        Sets the slot context on the worker, connects its ``driver_ready`` signal
        (Chrome Manager embeds the window when it opens), mirrors ``progress``
        into the slot header status and (for tasks that quit Chrome when done)
        drops the slot when the worker finishes.
        """
        try:
            worker._chrome_owner = str(owner or "")
            worker._chrome_title = str(title or "") or "Account"
            worker._chrome_status = str(status or "")
        except Exception:
            pass
        try:
            worker.driver_ready.connect(self._on_worker_driver_ready, Qt.ConnectionType.QueuedConnection)
        except Exception:
            pass
        try:
            worker.progress.connect(self._on_chrome_worker_progress, Qt.ConnectionType.QueuedConnection)
        except Exception:
            pass
        if remove_on_finish:
            try:
                worker.finished.connect(self._on_chrome_worker_finished, Qt.ConnectionType.QueuedConnection)
            except Exception:
                pass
        return worker

    def _on_chrome_worker_progress(self, *args):
        """Queued slot: mirror a task worker's progress text in its Chrome Manager slot."""
        if not getattr(self, "_chrome_manager", False):
            return
        dlg = getattr(self, "_chrome_manager_dialog", None)
        if dlg is None:
            return
        try:
            worker = self.sender()
        except Exception:
            worker = None
        owner = str(getattr(worker, "_chrome_owner", "") or "")
        if not owner:
            return
        msg = ""
        for arg in args:
            if isinstance(arg, str) and arg.strip():
                msg = arg.strip()
                break
        if not msg:
            return
        try:
            msg = self._strip_worker_status_tag(msg) or msg
        except Exception:
            pass
        self._update_chrome_slot(owner, msg)

    def _on_chrome_worker_finished(self, *args):
        """Queued slot: task worker finished (it quits its Chrome) - drop the slot."""
        try:
            worker = self.sender()
        except Exception:
            worker = None
        owner = str(getattr(worker, "_chrome_owner", "") or "")
        if owner:
            self._remove_chrome_slot(owner, restore=False)

    def _recalc_table_layout(self):
        row_h = getattr(self, "_row_height", 34)
        header = self.table.horizontalHeader()
        vheader = self.table.verticalHeader()
        header.setStretchLastSection(True)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(STATUS_COL, QHeaderView.ResizeMode.Stretch)
        self._apply_visible_columns()
        vheader.setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        vheader.setDefaultSectionSize(row_h)
        vheader.setMinimumSectionSize(row_h)
        vheader.setMaximumSectionSize(row_h)
        for row in range(self.table.rowCount()):
            self.table.setRowHeight(row, row_h)
        header.updateGeometry()
        vheader.updateGeometry()
        self.table.updateGeometry()
        self.table.viewport().update()

    def _apply_visible_columns(self):
        """Hide/show table columns (visibility only - never touches data).

        Only ``setColumnHidden`` is used: every cell item and every value in
        ``self.categories[...]["accounts"]`` / ``["pages"]`` stays intact, so
        saving/exporting, copying, searching, sorting and workers still read
        all FB_COLUMNS / TABLE_KEYS_PAGE fields.
        """
        listed = FB_COLUMNS if self._visible_columns is None else self._visible_columns
        visible = set(listed)
        # Save/restore the previous block state: this runs inside refresh_table()
        # which already blocked signals, and force-unblocking here would make
        # every setItem() fire cellChanged -> on_cell_changed -> save_category.
        was_blocked = self.table.blockSignals(True)
        try:
            for col, key in enumerate(FB_COLUMNS):
                self.table.setColumnHidden(col, key not in visible)
        finally:
            self.table.blockSignals(was_blocked)

        page_table = getattr(self, "page_table", None)
        if page_table is None:
            return
        listed_pages = (
            TABLE_KEYS_PAGE if self._visible_page_columns is None else self._visible_page_columns
        )
        visible_pages = set(listed_pages)
        was_blocked_pages = page_table.blockSignals(True)
        try:
            for col, key in enumerate(TABLE_KEYS_PAGE):
                page_table.setColumnHidden(col, key not in visible_pages)
        finally:
            page_table.blockSignals(was_blocked_pages)

    def on_display_columns(self):
        """Display Columns popup (triggered by the menu button)."""
        dialog = ColumnSettingsDialog(self, self._visible_columns, self._visible_page_columns)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        chosen = set(dialog.visible_columns)
        self._visible_columns = [c for c in FB_COLUMNS if c in chosen]
        chosen_pages = set(dialog.visible_page_columns)
        self._visible_page_columns = [c for c in TABLE_KEYS_PAGE if c in chosen_pages]
        self._apply_visible_columns()
        self._save_config()
        self.update_footer()

    def _row_status_color(self, status):
        status = str(status or "")
        if not status:
            return None
        if status in ("Live", "Login Done") or status == "Completed":
            return self._status_color("Live")
        if status in ("Die", "Failed", "Verify Fail", "Login Fail") or status.startswith("Error"):
            return self._status_color("Die")
        if "Draft" in status or "Registering" in status or status.startswith("Loop") or status in ("Waiting...", "Starting..."):
            return self._waiting_color()
        return self._waiting_color()

    def _apply_status_display(self, item, status, reason=""):
        status = str(status or "")
        reason = str(reason or "")
        if not status:
            return
        tip = f"{status} - {reason}" if reason else status
        text = item.text() or ""
        item.setToolTip(f"{text}\n{tip}" if text else tip)
        item.setStatusTip(tip)
        color = self._row_status_color(status)
        if color is not None:
            item.setForeground(color)

    def _set_row_status(self, row, status, color=None):
        if not (0 <= row < self.table.rowCount()):
            return
        status = str(status or "")
        if color is None:
            color = self._row_status_color(status)
        self.table.blockSignals(True)
        item = self.table.item(row, STATUS_COL)
        if item is None and STATUS_COL < self.table.columnCount():
            item = QTableWidgetItem(status)
            self.table.setItem(row, STATUS_COL, item)
        if item is not None:
            item.setText(status)
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            item.setToolTip(status)
            item.setStatusTip(status)
            if color is not None:
                item.setForeground(color)
        self.table.blockSignals(False)

    @staticmethod
    def _strip_worker_status_tag(message):
        text = str(message or "").strip()
        for tag in ALL_WORKER_STATUS_TAGS:
            if text.startswith(tag + " "):
                return text[len(tag) + 1:].strip()
        return text

    @classmethod
    def _format_worker_status(cls, tag, message):
        text = cls._strip_worker_status_tag(message)
        if not text:
            return ""
        return f"{tag} {text}" if tag else text

    def _find_row_by_uid(self, uid):
        uid = str(uid or "").strip()
        if not uid:
            return -1
        for r in range(self.table.rowCount()):
            item = self.table.item(r, COL_UID)
            if item is not None and str(item.text() or "").strip() == uid:
                return r
        return -1

    def _set_worker_status(self, tag, message, uid="", draft_id="", color=None,
                           reason="", fallback_row=None):
        text = self._format_worker_status(tag, message)
        if not text:
            return -1
        row = self._find_draft_row(draft_id) if draft_id else -1
        if row < 0:
            row = self._find_row_by_uid(uid)
        if row < 0 and fallback_row is not None and 0 <= fallback_row < self.table.rowCount():
            c0 = self.table.item(fallback_row, COL_NUM)
            role = c0.data(Qt.ItemDataRole.UserRole) if c0 else None
            if not isinstance(role, str):
                row = fallback_row
        if row < 0:
            return -1
        if color is None:
            canonical = self._strip_worker_status_tag(text)
            if canonical in ("Live", "Login Done", "Completed", "Done"):
                color = self._status_color("Live")
            elif canonical in ("Die", "Failed", "Verify Fail", "Login Fail") or canonical.startswith("Error"):
                color = self._status_color("Die")
            else:
                color = self._waiting_color()
        self._set_row_status(row, text, color)
        item = self.table.item(row, STATUS_COL)
        if item is not None:
            tip = f"{text} - {reason}" if reason else text
            self.table.blockSignals(True)
            item.setToolTip(tip)
            item.setStatusTip(tip)
            self.table.blockSignals(False)
        if draft_id and draft_id in self._draft_rows:
            self._draft_rows[draft_id]["data"]["status"] = text
        return row

    def _attach_run_log(self, worker, tag):
        """Append every progress/error line of ``worker`` to the persistent log.txt.

        The log file is opened in append mode only - history is kept forever.
        """
        try:
            worker.progress.connect(lambda msg, *rest, _t=tag: append_run_log(_t, msg))
        except Exception:
            pass
        try:
            worker.error.connect(lambda msg, _t=tag: append_run_log(_t, msg))
        except Exception:
            pass
        try:
            worker.page_failed.connect(lambda msg, _t=tag: append_run_log(_t, msg))
        except Exception:
            pass
        return worker

    def _set_cell_by_key(self, row, key, value):
        if key not in FB_COLUMNS or not (0 <= row < self.table.rowCount()):
            return
        col = FB_COLUMNS.index(key)
        text = str(value or "")
        self.table.blockSignals(True)
        item = self.table.item(row, col)
        if item is None:
            item = QTableWidgetItem(text)
            self.table.setItem(row, col, item)
        else:
            item.setText(text)
            item.setToolTip(text)
        self.table.blockSignals(False)

    def _set_account_row(self, row, entry, role_value):
        self._normalize_account(entry)
        status = str(entry.get("Status", entry.get("status", "")) or "")
        reason = str(entry.get("Reason", "") or "")
        for col, key in enumerate(FB_COLUMNS):
            text = str(entry.get(key, "") or "")
            item = QTableWidgetItem(text)
            item.setTextAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
            item.setToolTip(text)
            if col == 0:
                item.setData(Qt.ItemDataRole.UserRole, role_value)
            if key == "Status":
                status_text = status
                item.setText(status_text)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                item.setToolTip(f"{status_text} - {reason}" if reason else status_text)
                item.setStatusTip(f"{status_text} - {reason}" if reason else status_text)
                color = self._row_status_color(status_text)
                if color is not None:
                    item.setForeground(color)
            self.table.setItem(row, col, item)
        self.table.setRowHeight(row, getattr(self, "_row_height", 34))

    def _draft_entry(self, data, number=""):
        data = data or {}
        return {
            "#": number,
            "Name": data.get("name") or data.get("Name") or "",
            "UID": data.get("uid") or data.get("UID") or "",
            "Password": data.get("password") or data.get("Password") or "",
            "2FA": data.get("2fa") or data.get("2FA") or "",
            "Page": data.get("page") or data.get("Page") or "",
            "Friend Count": data.get("Friend Count") or data.get("friend_count") or data.get("Friend") or "",
            "IP address": data.get("ip_address") or data.get("IP address") or "",
            "Location": data.get("location") or data.get("Location") or "",
            "Gender": data.get("gender") or data.get("Gender") or "",
            "Date of birth": data.get("date_of_birth") or data.get("Date of birth") or "",
            "date create": data.get("date_create") or data.get("date create") or "",
            "Mail": data.get("email") or data.get("Mail") or "",
            "Passwordmail": data.get("Passwordmail") or "",
            "Phone": data.get("phone") or data.get("Phone") or "",
            "Cookie": data.get("cookie") or data.get("Cookie") or "",
            "User-Agents": data.get("User-Agents") or "",
            "Status": data.get("Status") or data.get("status") or "",
            "Reason": data.get("reason") or data.get("Reason", ""),
        }

    @staticmethod
    def _merge_draft_data(target, data):
        for k, v in (data or {}).items():
            if v is None:
                continue
            if isinstance(v, str) and not v.strip():
                existing = target.get(k)
                if existing is not None and str(existing).strip():
                    continue
            target[k] = v
        if target.get("Gender") and not target.get("gender"):
            target["gender"] = target["Gender"]
        if target.get("Friend") and not target.get("Friend Count"):
            target["Friend Count"] = target["Friend"]
        if target.get("Friend Count") and not target.get("Friend"):
            target["Friend"] = target["Friend Count"]
        if target.get("Friend") and not target.get("friend_count"):
            target["friend_count"] = target["Friend"]
        if target.get("friend_count") and not target.get("Friend"):
            target["Friend"] = target["friend_count"]

    def _find_draft_row(self, draft_id):
        for r in range(self.table.rowCount()):
            item = self.table.item(r, COL_NUM)
            if item is not None and item.data(Qt.ItemDataRole.UserRole) == draft_id:
                return r
        return -1

    def _append_draft_rows(self):
        if self.current_cat not in self.categories:
            return
        base = len(self.categories[self.current_cat]["accounts"])
        offset = 0
        for draft_id, info in self._draft_rows.items():
            if info.get("cat") != self.current_cat:
                continue
            row = self.table.rowCount()
            self.table.setRowCount(row + 1)
            self._set_account_row(row, self._draft_entry(info.get("data", {}), str(base + offset + 1)), draft_id)
            info["row"] = row
            offset += 1

    def _remove_draft_row(self, draft_id):
        row = self._find_draft_row(draft_id)
        if row >= 0:
            self.table.blockSignals(True)
            self.table.removeRow(row)
            self.table.blockSignals(False)

    def _remove_draft_rows(self):
        for r in range(self.table.rowCount() - 1, -1, -1):
            item = self.table.item(r, COL_NUM)
            role = item.data(Qt.ItemDataRole.UserRole) if item else None
            if isinstance(role, str):
                self.table.removeRow(r)

    def _render_draft_rows(self):
        self.table.setSortingEnabled(False)
        self.table.blockSignals(True)
        self._remove_draft_rows()
        self._append_draft_rows()
        self._recalc_table_layout()
        self.table.blockSignals(False)
        self.table.setSortingEnabled(True)
        self.update_footer()

    def _upsert_draft_row(self, draft_id, data):
        if self.current_cat not in self.categories:
            return
        info = self._draft_rows.get(draft_id)
        if info is None:
            info = {"cat": self.current_cat, "row": -1, "data": {}}
            self._draft_rows[draft_id] = info
        if info.get("cat") not in self.categories:
            info["cat"] = self.current_cat
        self._merge_draft_data(info["data"], data)
        if info["cat"] != self.current_cat:
            info["row"] = -1
            return

        sorting = self.table.isSortingEnabled()
        self.table.setSortingEnabled(False)
        self.table.blockSignals(True)
        try:
            row = self._find_draft_row(draft_id)
            if row >= 0:
                num_item = self.table.item(row, COL_NUM)
                num_text = num_item.text() if num_item else ""
                self._set_account_row(row, self._draft_entry(info["data"], num_text), draft_id)
            else:
                base = len(self.categories[self.current_cat]["accounts"])
                draft_count = sum(1 for d in self._draft_rows.values() if d.get("cat") == self.current_cat)
                row = self.table.rowCount()
                self.table.setRowCount(row + 1)
                self._set_account_row(row, self._draft_entry(info["data"], str(base + draft_count)), draft_id)
                self.table.setRowHeight(row, getattr(self, "_row_height", 34))
            info["row"] = row
        finally:
            self.table.blockSignals(False)
            if sorting:
                self.table.setSortingEnabled(True)

    def refresh_table(self):
        self.table.setSortingEnabled(False)
        self.table.blockSignals(True)
        self.table.horizontalHeader().setSortIndicator(-1, Qt.SortOrder.AscendingOrder)
        if self.current_cat not in self.categories:
            self.table.setRowCount(0)
            self.table.blockSignals(False)
            self.update_footer()
            return
        data = self._normalize_category_data(self.categories[self.current_cat])
        self.categories[self.current_cat] = data
        self.no = data["no"]
        accounts = data["accounts"]
        total = len(accounts)
        self.table.setRowCount(total)
        self._recalc_table_layout()
        for i, entry in enumerate(accounts):
            self._set_account_row(i, entry, i)
        self._append_draft_rows()
        self.table.blockSignals(False)
        self.table.setSortingEnabled(True)
        self.update_footer()

    def refresh_page_table(self):
        self.page_table.setSortingEnabled(False)
        self.page_table.blockSignals(True)
        self.page_table.horizontalHeader().setSortIndicator(-1, Qt.SortOrder.AscendingOrder)
        if self.current_cat not in self.categories:
            self.page_table.setRowCount(0)
            self.page_table.blockSignals(False)
            if getattr(self, "_view_mode", "accounts") == "pages":
                self.update_footer()
            return
        data = self.categories[self.current_cat]
        pages = data.setdefault("pages", [])
        data.setdefault("page_no", 1)
        self.page_table.setRowCount(len(pages))
        header = self.page_table.horizontalHeader()
        header.setStretchLastSection(True)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self.page_table.setColumnWidth(0, 60)
        for row, entry in enumerate(pages):
            for col, key in enumerate(TABLE_KEYS_PAGE):
                if col == 0:
                    text = str(entry.get("#", "") or "")
                else:
                    text = page_field_value(entry, key)
                item = QTableWidgetItem(text)
                item.setTextAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
                item.setToolTip(text)
                if col == 0:
                    item.setData(Qt.ItemDataRole.UserRole, row)
                self.page_table.setItem(row, col, item)
            self.page_table.setRowHeight(row, getattr(self, "_row_height", 34))
        self._apply_visible_columns()
        self.page_table.blockSignals(False)
        self.page_table.setSortingEnabled(True)
        if getattr(self, "_view_mode", "accounts") == "pages":
            self.update_footer()

    def update_footer(self):
        if getattr(self, "_view_mode", "accounts") == "pages":
            pages = self._pages_for_current()
            visible = sum(1 for r in range(self.page_table.rowCount()) if not self.page_table.isRowHidden(r))
            selected = len({idx.row() for idx in self.page_table.selectedIndexes() if not self.page_table.isRowHidden(idx.row())})
            text = f"\U0001F4C4 Pages: {len(pages)}  |  Showing: {visible}"
            if selected:
                text += f"  |  \U0001F4CB Selected: {selected}"
            self.footer_label.setText(text)
            return
        total = 0
        live = 0
        die = 0
        if self.current_cat and self.current_cat in self.categories:
            accounts = self.categories[self.current_cat]["accounts"]
            total = len(accounts)
            for a in accounts:
                if a.get("Status", "") == "Live":
                    live += 1
                else:
                    die += 1
        selected = len({idx.row() for idx in self.table.selectedIndexes() if not self.table.isRowHidden(idx.row())})
        text = f"\U0001F4CA Total: {total}  |  \u2705 Live: {live}  |  \u274C Die: {die}"
        if selected:
            text += f"  |  \U0001F4CB Selected: {selected}"
        self.footer_label.setText(text)

    def _update_system_monitor(self):
        try:
            cpu = psutil.cpu_percent(interval=None)
            ram = psutil.virtual_memory().percent
            self.cpu_label.setText(f"\U0001F4BB CPU: {cpu:.1f}%")
            self.ram_label.setText(f"\U0001F5A5 RAM: {ram:.1f}%")
        except Exception:
            pass
        self._ping_host()

    def _ping_host(self):
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(3)
            start = time.time()
            sock.connect(("8.8.8.8", 53))
            ms = (time.time() - start) * 1000
            sock.close()
            self.net_label.setText(f"\U0001F310 NET: {ms:.0f} ms")
        except Exception:
            self.net_label.setText("\U0001F310 NET: -- ms")

    def on_selection_changed(self):
        self.update_footer()

    def on_cell_changed(self, row, col):
        if self.current_cat not in self.categories:
            return
        if col < 0 or col >= len(FB_COLUMNS):
            return
        key = FB_COLUMNS[col]
        item = self.table.item(row, col)
        val = item.text() if item else ""
        idx_item = self.table.item(row, 0)
        data_idx = idx_item.data(Qt.ItemDataRole.UserRole) if idx_item else row
        accounts = self.categories[self.current_cat]["accounts"]
        if isinstance(data_idx, int) and 0 <= data_idx < len(accounts):
            self.table.blockSignals(True)
            accounts[data_idx][key] = val
            self.save_category(self.current_cat)
            self.update_footer()
            self.table.blockSignals(False)

    def on_page_cell_changed(self, row, col):
        if self.current_cat not in self.categories:
            return
        if col == 0:
            return
        item = self.page_table.item(row, col)
        val = item.text() if item else ""
        idx_item = self.page_table.item(row, 0)
        data_idx = idx_item.data(Qt.ItemDataRole.UserRole) if idx_item else row
        pages = self._pages_for_current()
        if isinstance(data_idx, int) and 0 <= data_idx < len(pages):
            key = TABLE_KEYS_PAGE[col] if col < len(TABLE_KEYS_PAGE) else None
            if key:
                self.page_table.blockSignals(True)
                store_key = page_store_key(key)
                pages[data_idx][store_key] = val
                if store_key != key and key in pages[data_idx]:
                    pages[data_idx][key] = val  # keep legacy duplicate in sync
                if key == "Page Name":
                    pages[data_idx]["page_name"] = val
                elif key == "PID":
                    pages[data_idx]["page_id"] = val
                self.save_category(self.current_cat)
                self.page_table.blockSignals(False)

    def on_search(self, text):
        needle = (text or "").lower()
        if getattr(self, "_view_mode", "accounts") == "pages":
            for row in range(self.page_table.rowCount()):
                match = False
                for col in PAGE_SEARCH_COLS:
                    item = self.page_table.item(row, col)
                    if item and needle in item.text().lower():
                        match = True
                        break
                self.page_table.setRowHidden(row, not match)
            self.update_footer()
            return
        for row in range(self.table.rowCount()):
            item = self.table.item(row, UID_COL)
            match = needle in item.text().lower() if item else False
            self.table.setRowHidden(row, not match)
        self.update_footer()

    def on_table_context_menu(self, pos):
        row = self.table.rowAt(pos.y())
        if row < 0:
            return
        menu = QMenu(self)
        selected = self.table.selectedIndexes()
        rows = set(idx.row() for idx in selected)
        if len(rows) > 1:
            open_all = menu.addAction(f"\U0001F310 Open Selected ({len(rows)})")
        open_one = menu.addAction("\U0001F310 Open Account")
        menu.addSeparator()
        check_live = menu.addAction("✅ Check Live")
        check_primary_location = menu.addAction("\U0001F4CD Check Primary Location")
        menu.addSeparator()
        copy_action = menu.addAction("\U0001F4CB Copy Account info")
        menu.addSeparator()
        get_yandex_code = menu.addAction("\U0001F4E7 Get Yandex Code")
        get_2fa_code = menu.addAction("\U0001F511 Get 2FA Code")
        get_page = menu.addAction("\U0001F4C4 Get Page")
        menu.addSeparator()
        move_menu = menu.addMenu("\U0001F4C2 Move to Category")
        for cat_name in sorted(self.categories):
            if cat_name != self.current_cat:
                move_menu.addAction(cat_name)
        refresh_action = menu.addAction("\U0001F504 Refresh Table")
        delete_action = menu.addAction("\u2796 Delete Account")
        action = menu.exec(self.table.viewport().mapToGlobal(pos))
        if action is None:
            return
        if len(rows) > 1 and action == open_all:
            for r in sorted(rows):
                self.open_account(r)
        elif action == open_one:
            self.open_account(row)
        elif action == check_live:
            self._check_live_selected(rows)
        elif action == check_primary_location:
            self._check_primary_location_selected(rows or {row})
        elif action == copy_action:
            self._copy_selected(rows)
        elif action == get_yandex_code:
            self._get_yandex_code(row)
        elif action == get_2fa_code:
            self._get_2fa_code(row)
        elif action == get_page:
            self._get_page_selected(rows)
        elif action.text() in self.categories:
            self._move_selected(rows, action.text())
        elif action == refresh_action:
            self.reload_from_disk()
        elif action == delete_action:
            self._delete_accounts(rows)

    def on_page_table_context_menu(self, pos):
        row = self.page_table.rowAt(pos.y())
        rows = sorted({idx.row() for idx in self.page_table.selectedIndexes()} or ({row} if row >= 0 else set()))
        if self.current_cat not in self.categories:
            return
        pages = self.categories[self.current_cat].get("pages", [])
        data_idxs = self._page_data_indices(rows)

        menu = QMenu(self)
        open_label = f"\U0001F310 Open Selected ({len(rows)})" if len(rows) > 1 else "\U0001F310 Open Select Page"
        open_action = menu.addAction(open_label)
        open_action.setEnabled(bool(data_idxs))
        menu.addSeparator()

        check_mon_action = menu.addAction("Check Monetization")
        check_reach_action = menu.addAction("Check Reach / Follower")
        check_mon_action.setEnabled(bool(data_idxs))
        check_reach_action.setEnabled(bool(data_idxs))
        menu.addSeparator()
        add_action = menu.addAction("\u2795 Add Page")
        delete_action = menu.addAction("\u2796 Delete Page")
        delete_action.setEnabled(bool(data_idxs))
        menu.addSeparator()
        refresh_action = menu.addAction("\U0001F504 Refresh Table")
        action = menu.exec(self.page_table.viewport().mapToGlobal(pos))
        if action is None:
            return
        if action == open_action:
            self._open_selected_pages(rows)
        elif action == check_mon_action and data_idxs:
            self._start_check_page(data_idxs, "check_monetization")
        elif action == check_reach_action and data_idxs:
            self._start_check_page(data_idxs, "check_reach")
        elif action == add_action:
            self._add_page_row()
        elif action == delete_action and data_idxs:
            self._delete_page_rows(rows)
        elif action == refresh_action:
            self.reload_from_disk()

    def _page_data_indices(self, rows):
        result = []
        for r in sorted(rows):
            item = self.page_table.item(r, 0)
            idx = item.data(Qt.ItemDataRole.UserRole) if item else r
            if isinstance(idx, int):
                result.append(idx)
        return result

    def _save_page_changes(self):
        if self.current_cat in self.categories:
            self.save_category(self.current_cat)
            self.refresh_page_table()

    def _set_page_flag(self, data_idxs, key, checked):
        if self.current_cat not in self.categories:
            return
        pages = self.categories[self.current_cat].get("pages", [])
        for d in data_idxs:
            if 0 <= d < len(pages):
                pages[d][key] = "1" if checked else ""
        self._save_page_changes()

    def _target_page_data_indices(self):
        if self.current_cat not in self.categories:
            return []
        pages = self.categories[self.current_cat].get("pages", [])
        rows = sorted({idx.row() for idx in self.page_table.selectedIndexes()})
        data_idxs = [d for d in self._page_data_indices(rows) if 0 <= d < len(pages)]
        if not data_idxs and pages:
            data_idxs = list(range(len(pages)))
        return data_idxs

    def _update_page_activity(self, data_idx, description, cat_name=None, extra=None):
        cat_name = cat_name or self.current_cat
        if cat_name not in self.categories:
            return
        pages = self.categories[cat_name].get("pages", [])
        if not (0 <= int(data_idx) < len(pages)):
            return
        page = pages[int(data_idx)]
        page["last avtivity"] = time.strftime("%Y-%m-%d %H:%M")
        page["description"] = description
        updates = {"last avtivity": page["last avtivity"], "description": description}
        if extra:
            for k, v in extra.items():
                page[k] = v
                updates[k] = v
        if cat_name == self.current_cat:
            self.page_table.blockSignals(True)
            for r in range(self.page_table.rowCount()):
                item = self.page_table.item(r, 0)
                if not item or item.data(Qt.ItemDataRole.UserRole) != int(data_idx):
                    continue
                for col, key in enumerate(TABLE_KEYS_PAGE):
                    store = page_store_key(key)
                    if store in updates or key in updates:
                        value = updates.get(store, updates.get(key, ""))
                        cell = self.page_table.item(r, col)
                        if cell is None:
                            cell = QTableWidgetItem()
                            self.page_table.setItem(r, col, cell)
                        cell.setText(str(value))
            self.page_table.blockSignals(False)
        self.save_category(cat_name)

    def _start_check_page(self, data_idxs, action):
        if self.current_cat not in self.categories:
            return
        accounts = self.categories[self.current_cat].get("accounts", [])
        pages = self.categories[self.current_cat].get("pages", [])
        if not pages:
            return
        added = 0
        for d in data_idxs:
            if not (0 <= d < len(pages)):
                continue
            page = dict(pages[d])
            admin_idx = self._admin_row_for_page(page.get("facebook (admin)", ""))
            if admin_idx < 0 or admin_idx >= len(accounts) or not str(accounts[admin_idx].get("Cookie", "") or "").strip():
                self._update_page_activity(
                    d, "No admin cookie", self.current_cat,
                    {"monetization": "Unknown"} if action == "check_monetization" else None,
                )
                continue
            self._check_page_queue.append((dict(accounts[admin_idx]), page, d, action, self.current_cat))
            added += 1
        if not added:
            return
        self.start_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self._start_working_timer()
        self._process_check_page_queue()

    def _process_check_page_queue(self):
        while self._check_page_queue and self._active_check_pages < max(1, self._thread_count):
            entry, page, data_idx, action, cat_name = self._check_page_queue.pop(0)
            self._run_check_page(entry, page, data_idx, action, cat_name)

    def _run_check_page(self, entry, page, data_idx, action, cat_name):
        self._active_check_pages += 1
        grid_index = getattr(self, "_check_page_counter", 0)
        self._check_page_counter = grid_index + 1
        worker = CheckPageWorker(
            entry, page, data_idx, action, cat_name, 0,
            chrome_config=self._chrome_config(),
            monitor_index=self._chrome_monitor(),
            grid_index=grid_index,
        )
        self._attach_run_log(worker, "[CHECK PAGE]")
        page_title = str(
            (page or {}).get("Page Name") or (page or {}).get("Name")
            or entry.get("Name") or entry.get("UID") or "Page"
        ).strip()
        self._wire_chrome_manager(
            worker, f"checkpage:{cat_name}:{data_idx}:{grid_index}",
            page_title, "CHECK PAGE",
        )
        thread = QThread()
        worker.moveToThread(thread)
        self._workers.append((worker, thread))
        worker.progress.connect(self._on_check_page_progress)
        worker.result.connect(self._on_check_page_result)
        worker.failed.connect(self._on_check_page_error)
        worker.finished.connect(thread.quit)
        thread.started.connect(worker.run)
        thread.finished.connect(
            lambda w=worker, t=thread: self._cleanup_check_page_thread(w, t)
        )
        thread.start()

    def _on_check_page_progress(self, msg, data_idx):
        pass

    def _on_check_page_result(self, data_idx, description, extra, cat_name=""):
        self._update_page_activity(data_idx, description, cat_name, extra)

    def _on_check_page_error(self, data_idx, msg, cat_name=""):
        label = msg.splitlines()[0][:60] if msg else "Check failed"
        self._update_page_activity(data_idx, label, cat_name)

    def _on_stop_check_page(self):
        self._check_page_queue.clear()
        for w, _t in list(self._workers):
            if isinstance(w, CheckPageWorker):
                w.stop()
        if self._active_check_pages == 0 and not (
            self._post_reel_queue or self._active_post_reels
            or self._post_image_queue or self._active_post_images
        ):
            self._stop_working_timer()
            self.stop_btn.setEnabled(False)
            self._update_start_enabled()

    def _cleanup_check_page_thread(self, worker, thread):
        self._active_check_pages = max(0, self._active_check_pages - 1)
        thread.deleteLater()
        worker.deleteLater()
        self._workers[:] = [(w, t) for w, t in self._workers if w is not worker]
        if self._check_page_queue:
            self._process_check_page_queue()
        elif (self._active_check_pages == 0 and not (
            self._post_reel_queue or self._active_post_reels
            or self._post_image_queue or self._active_post_images
        )):
            self._stop_working_timer()
            self.stop_btn.setEnabled(False)
            self._update_start_enabled()

    def _open_post_reel_dialog(self, data_idxs=None):
        if self.current_cat not in self.categories:
            return False
        pages = self.categories[self.current_cat].get("pages", [])
        valid = [d for d in (data_idxs if data_idxs is not None else self._target_page_data_indices()) if 0 <= d < len(pages)]
        if not valid:
            return False
        current = pages[valid[0]]
        cfg = dict((self._post_reel_configs.get(self.current_cat) or self._post_reel_configs.get("_default") or {}))
        dialog = PostReelDialog(
            self,
            post_reel=any(str(pages[d].get("reel", "") or "").strip().lower() in ("1", "true", "yes", "on") for d in valid),
            post_image=bool(cfg.get("post_image", False)) or any(str(pages[d].get("image_post", "") or "").strip().lower() in ("1", "true", "yes", "on") for d in valid),
            video_path=str(current.get("path video", "") or cfg.get("path_video", "")),
            image_path=str(current.get("path image", "") or cfg.get("path_image", "")),
            hashtag=str(current.get("hashtag", "") or cfg.get("hashtag", "")),
            note=str(current.get("note", "") or cfg.get("note", "")),
            post_reel_count=int(cfg.get("post_reel_count", 1) or 1),
            random_video=bool(cfg.get("random_video", False)),
            move_to_used=bool(cfg.get("move_to_used", False)),
            post_wait=int(cfg.get("post_wait", 1) or 1),
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return False
        for d in valid:
            pages[d]["reel"] = "1" if dialog.post_reel else ""
            pages[d]["image_post"] = "1" if dialog.post_image else ""
            pages[d]["path video"] = dialog.video_path
            pages[d]["path image"] = dialog.image_path
            pages[d]["hashtag"] = dialog.hashtag
            pages[d]["note"] = dialog.note
        self._post_reel_configs[self.current_cat] = dict(dialog.config)
        self._save_page_changes()
        self._save_config()
        return True

    def on_post_reel(self):
        if self._view_mode != "pages":
            if self.current_cat not in self.categories or not self.categories[self.current_cat].get("pages"):
                return
            self._switch_view("pages")

        self._open_post_reel_dialog()

    def _on_start_post_reel(self):
        if self.current_cat not in self.categories:
            return
        data = self.categories[self.current_cat]
        pages = data.get("pages", [])
        accounts = data.get("accounts", [])
        if not pages:
            QMessageBox.warning(self, "Post Reel", "No pages in this category.")
            return
        cfg = dict((self._post_reel_configs.get(self.current_cat) or self._post_reel_configs.get("_default") or {}))
        selected = self.page_table.selectedIndexes()
        sel_rows = sorted({idx.row() for idx in selected})
        if sel_rows:
            target_idxs = [d for d in self._page_data_indices(sel_rows) if 0 <= d < len(pages)]
        else:
            target_idxs = [d for d, p in enumerate(pages)
                           if str(p.get("reel", "") or "").strip().lower() in ("1", "true", "yes", "on")]
        if not target_idxs:
            target_idxs = list(range(len(pages)))
        post_image_enabled = bool(cfg.get("post_image", False))
        added = 0
        for d in target_idxs:
            page = pages[d]
            folder = str(page.get("path video", "") or cfg.get("path_video", "")).strip()
            image_folder = str(page.get("path image", "") or cfg.get("path_image", "")).strip()
            valid_video = bool(folder and os.path.isdir(folder))
            valid_image = bool(image_folder and os.path.isdir(image_folder))
            if post_image_enabled and not valid_video and not valid_image:
                QMessageBox.warning(self, "Post Reel", f"Set a valid image folder for {page.get('Page Name','') or page.get('PID','')}.")
                if not self._open_post_reel_dialog([d]):
                    return
                return self._on_start_post_reel()
            if not valid_video and not (post_image_enabled and valid_image):
                QMessageBox.warning(self, "Post Reel", f"Set a valid video folder for {page.get('Page Name','') or page.get('PID','')}.")
                if not self._open_post_reel_dialog([d]):
                    return
                return self._on_start_post_reel()
            if post_image_enabled and not valid_image:
                QMessageBox.warning(self, "Post Reel", f"Set a valid image folder for {page.get('Page Name','') or page.get('PID','')}.")
                if not self._open_post_reel_dialog([d]):
                    return
                return self._on_start_post_reel()
            admin_idx = self._admin_row_for_page(page.get("facebook (admin)", ""))
            if admin_idx < 0 or admin_idx >= len(accounts) or not str(accounts[admin_idx].get("Cookie", "") or "").strip():
                QMessageBox.warning(self, "Post Reel", f"No admin account with cookie for {page.get('Page Name','') or page.get('PID','')}.")
                continue
            if valid_video:
                self._post_reel_queue.append((dict(accounts[admin_idx]), dict(page), dict(cfg), d, self.current_cat))
            if post_image_enabled:
                self._post_image_queue.append((dict(accounts[admin_idx]), dict(page), dict(cfg), d, self.current_cat))
            added += 1
        if not added:
            return
        self.start_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self._start_working_timer()
        self._process_post_reel_queue()
        self._process_post_image_queue()

    def _process_post_reel_queue(self):
        while self._post_reel_queue and self._active_post_reels < max(1, self._thread_count):
            entry, page, cfg, data_idx, cat_name = self._post_reel_queue.pop(0)
            self._run_post_reel(entry, page, cfg, data_idx, cat_name)

    def _run_post_reel(self, entry, page, cfg, data_idx, cat_name):
        self._active_post_reels += 1
        grid_index = getattr(self, "_post_reel_counter", 0)
        self._post_reel_counter = grid_index + 1
        worker = PostReelWorker(
            entry, page, cfg, 0,
            chrome_config=self._chrome_config(),
            monitor_index=self._chrome_monitor(),
            grid_index=grid_index,
        )
        self._attach_run_log(worker, WORKER_STATUS_TAGS["post_reel"])
        page_title = str(
            (page or {}).get("Page Name") or (page or {}).get("Name")
            or entry.get("Name") or entry.get("UID") or "Page"
        ).strip()
        self._wire_chrome_manager(
            worker, f"reel:{cat_name}:{data_idx}:{grid_index}", page_title, "POST REEL",
        )
        thread = QThread()
        worker.moveToThread(thread)
        self._workers.append((worker, thread))
        worker.progress.connect(
            lambda msg, row, u=entry.get("UID", ""): self._on_post_reel_progress(msg, row, u),
            Qt.ConnectionType.QueuedConnection,
        )
        worker.posted.connect(
            lambda _path, name, d=data_idx, c=cat_name: self._update_page_activity(d, "Post Reel done", c)
        )
        worker.error.connect(
            lambda msg, d=data_idx, c=cat_name: self._on_post_reel_error(msg, d, c)
        )
        worker.finished.connect(thread.quit)
        thread.started.connect(worker.run)
        thread.finished.connect(
            lambda w=worker, t=thread: self._cleanup_post_reel_thread(w, t)
        )
        thread.start()

    def _on_post_reel_progress(self, msg, _visual_row, uid=""):
        self._set_worker_status(
            WORKER_STATUS_TAGS["post_reel"], msg,
            uid=uid, fallback_row=_visual_row,
        )

    def _on_post_reel_error(self, msg, data_idx=None, cat_name=""):
        if data_idx is not None:
            label = msg.splitlines()[0][:60] if msg else "Post Reel failed"
            self._update_page_activity(data_idx, label, cat_name)

    def _on_stop_post_reel(self):
        self._post_reel_queue.clear()
        self._post_image_queue.clear()
        for w, _t in list(self._workers):
            if isinstance(w, (PostReelWorker, PostImageWorker)):
                w.stop()

    def _cleanup_post_reel_thread(self, worker, thread):
        self._active_post_reels = max(0, self._active_post_reels - 1)
        thread.deleteLater()
        worker.deleteLater()
        self._workers[:] = [(w, t) for w, t in self._workers if w is not worker]
        if self._post_reel_queue:
            self._process_post_reel_queue()
        elif (self._active_post_reels == 0 and self._active_post_images == 0
              and not self._post_image_queue and self._active_check_pages == 0
              and not self._check_page_queue):
            self._stop_working_timer()
            self.stop_btn.setEnabled(False)
            self._update_start_enabled()

    def _process_post_image_queue(self):
        while self._post_image_queue and self._active_post_images < max(1, self._thread_count):
            entry, page, cfg, data_idx, cat_name = self._post_image_queue.pop(0)
            self._run_post_image(entry, page, cfg, data_idx, cat_name)

    def _run_post_image(self, entry, page, cfg, data_idx, cat_name):
        self._active_post_images += 1
        grid_index = getattr(self, "_post_image_counter", 0)
        self._post_image_counter = grid_index + 1
        worker = PostImageWorker(
            entry, page, cfg, 0,
            chrome_config=self._chrome_config(),
            monitor_index=self._chrome_monitor(),
            grid_index=grid_index,
        )
        self._attach_run_log(worker, WORKER_STATUS_TAGS["post_reel"])
        page_title = str(
            (page or {}).get("Page Name") or (page or {}).get("Name")
            or entry.get("Name") or entry.get("UID") or "Page"
        ).strip()
        self._wire_chrome_manager(
            worker, f"image:{cat_name}:{data_idx}:{grid_index}", page_title, "POST IMAGE",
        )
        thread = QThread()
        worker.moveToThread(thread)
        self._workers.append((worker, thread))
        worker.progress.connect(self._on_post_image_progress)
        worker.posted.connect(
            lambda _path, name, d=data_idx, c=cat_name: self._update_page_activity(d, "Post Image done", c)
        )
        worker.error.connect(
            lambda msg, d=data_idx, c=cat_name: self._on_post_image_error(msg, d, c)
        )
        worker.finished.connect(thread.quit)
        thread.started.connect(worker.run)
        thread.finished.connect(
            lambda w=worker, t=thread: self._cleanup_post_image_thread(w, t)
        )
        thread.start()

    def _on_post_image_progress(self, msg, _visual_row):
        pass

    def _on_post_image_error(self, msg, data_idx=None, cat_name=""):
        if data_idx is not None:
            label = msg.splitlines()[0][:60] if msg else "Post Image failed"
            self._update_page_activity(data_idx, label, cat_name)

    def _cleanup_post_image_thread(self, worker, thread):
        self._active_post_images = max(0, self._active_post_images - 1)
        thread.deleteLater()
        worker.deleteLater()
        self._workers[:] = [(w, t) for w, t in self._workers if w is not worker]
        if self._post_image_queue:
            self._process_post_image_queue()
        elif (self._active_post_images == 0 and self._active_post_reels == 0
              and not self._post_reel_queue and self._active_check_pages == 0
              and not self._check_page_queue):
            self._stop_working_timer()
            self.stop_btn.setEnabled(False)
            self._update_start_enabled()

    def _admin_row_for_page(self, admin_text):
        if self.current_cat not in self.categories:
            return -1
        accounts = self.categories[self.current_cat].get("accounts", [])
        admin_text = str(admin_text or "")
        m = re.search(r"\((\d{5,})\)", admin_text)
        uid = m.group(1) if m else ""
        name = re.sub(r"\s*\(\d{5,}\)\s*$", "", admin_text).strip()
        for i, acc in enumerate(accounts):
            if uid and str(acc.get("UID", "") or "").strip() == uid:
                return i
        for i, acc in enumerate(accounts):
            if name and str(acc.get("Name", "") or "").strip().casefold() == name.casefold():
                return i
        return -1

    def _open_selected_pages(self, rows):
        if self.current_cat not in self.categories:
            return
        pages = self.categories[self.current_cat].get("pages", [])
        accounts = self.categories[self.current_cat].get("accounts", [])
        for d in self._page_data_indices(rows):
            if not 0 <= d < len(pages):
                continue
            page = pages[d]
            pid = str(page.get("PID", "") or "").strip()
            page_name = str(page.get("Page Name", "") or "").strip()
            target_url = ""
            if pid.isdigit():
                target_url = f"https://web.facebook.com/{pid}/"
            elif page_name:
                target_url = f"https://web.facebook.com/search/top?q={quote(page_name)}"
            admin_row = self._admin_row_for_page(page.get("facebook (admin)", ""))
            if admin_row < 0:
                continue
            if not str(accounts[admin_row].get("Cookie", "") or "").strip():
                continue
            visual_admin = next(
                (r for r in range(self.table.rowCount())
                 if self.table.item(r, 0)
                 and self.table.item(r, 0).data(Qt.ItemDataRole.UserRole) == admin_row),
                admin_row,
            )
            self.open_account(visual_admin, target_url=target_url, pid=pid, page_name=page_name)

    def _add_page_row(self):
        if self.current_cat not in self.categories:
            return
        data = self.categories[self.current_cat]
        pages = data.setdefault("pages", [])
        data.setdefault("page_no", 1)
        # default admin from selected account if any
        admin = ""
        sel = self.table.selectedIndexes()
        if sel:
            r = sel[0].row()
            uid_item = self.table.item(r, UID_COL)
            name_item = self.table.item(r, COL_NAME)
            uid = uid_item.text().strip() if uid_item else ""
            name = name_item.text().strip() if name_item else ""
            admin = f"{name} ({uid})".strip() if (name or uid) else ""
        row = {page_store_key(k): "" for k in TABLE_KEYS_PAGE}
        row["#"] = str(data.get("page_no", len(pages) + 1))
        row["facebook (admin)"] = admin
        pages.append(row)
        data["page_no"] = int(data.get("page_no", len(pages))) + 1
        self.save_category(self.current_cat)
        self.refresh_page_table()

    def _delete_page_rows(self, rows):
        if self.current_cat not in self.categories:
            return
        data = self.categories[self.current_cat]
        pages = data.setdefault("pages", [])
        for r in sorted({int(x) for x in rows}, reverse=True):
            idx_item = self.page_table.item(r, 0)
            data_idx = idx_item.data(Qt.ItemDataRole.UserRole) if idx_item else r
            if isinstance(data_idx, int) and 0 <= data_idx < len(pages):
                pages.pop(data_idx)
        # re-number
        for i, p in enumerate(pages, 1):
            p["#"] = str(i)
        data["page_no"] = len(pages) + 1
        self.save_category(self.current_cat)
        self.refresh_page_table()

    def _copy_selected(self, rows):
        cols = getattr(self, '_copy_columns', list(range(len(COPY_KEYS))))
        keys = COPY_KEYS
        accounts = self.categories[self.current_cat]["accounts"] if self.current_cat in self.categories else []
        lines = []
        for r in sorted(rows):
            idx_item = self.table.item(r, COL_NUM)
            role = idx_item.data(Qt.ItemDataRole.UserRole) if idx_item else r
            if isinstance(role, int) and 0 <= role < len(accounts):
                entry = accounts[role]
            elif isinstance(role, str):
                entry = self._draft_entry(self._draft_rows.get(role, {}).get("data", {}))
            else:
                continue
            parts = []
            for c in cols:
                if 0 <= c < len(keys):
                    val = entry.get(keys[c], "")
                    parts.append("" if val is None else str(val))
            lines.append("|".join(parts))
        text = "\n".join(lines)
        if text:
            QApplication.clipboard().setText(text)

    # ---------------------------------------------------------- primary location
    def _check_primary_location_selected(self, rows=None):
        """Context menu: read 'Your primary location' for the selected account(s)."""
        if self.current_cat not in self.categories:
            return
        accounts = self.categories[self.current_cat]["accounts"]
        added = 0
        seen = set()
        for visual_row in sorted(rows or set()):
            try:
                visual_row = int(visual_row)
            except (TypeError, ValueError):
                continue
            idx_item = self.table.item(visual_row, 0)
            data_idx = idx_item.data(Qt.ItemDataRole.UserRole) if idx_item else visual_row
            if isinstance(data_idx, bool) or not isinstance(data_idx, int):
                continue
            if not (0 <= data_idx < len(accounts)) or data_idx in seen:
                continue
            if not str(accounts[data_idx].get("Cookie", "") or "").strip():
                continue
            seen.add(data_idx)
            self._primary_loc_queue.append((accounts[data_idx], data_idx, visual_row))
            added += 1
        if not added:
            QMessageBox.warning(
                self, "Check Primary Location",
                "Select account(s) with cookie data first.",
            )
            return
        self.start_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self._start_working_timer()
        self._process_primary_loc_queue()

    def _process_primary_loc_queue(self):
        limit = max(1, int(self._thread_count or 1))
        while self._primary_loc_queue and self._active_primary_locs < limit:
            entry, data_idx, visual_row = self._primary_loc_queue.pop(0)
            self._run_primary_location(entry, data_idx, visual_row)

    def _run_primary_location(self, entry, data_idx, visual_row):
        self._active_primary_locs += 1
        grid_index = self._primary_loc_counter
        self._primary_loc_counter = grid_index + 1
        worker = PrimaryLocationWorker(
            entry, data_idx=data_idx, visual_row=visual_row,
            monitor_index=self._chrome_monitor(), chrome_config=self._chrome_config(),
            grid_index=grid_index,
        )
        self._attach_run_log(worker, WORKER_STATUS_TAGS["location"])
        thread = QThread()
        worker.moveToThread(thread)
        self._workers.append((worker, thread))
        uid = str(entry.get("UID", "") or "").strip()
        self._wire_chrome_manager(
            worker, f"location:{uid or data_idx}:{grid_index}",
            str(entry.get("Name", "") or "").strip() or uid or "Account",
            "PRIMARY LOCATION",
        )
        worker.finished.connect(thread.quit)
        worker.progress.connect(
            lambda msg, vrow, u=uid: self._on_primary_location_progress(msg, vrow, u),
            Qt.ConnectionType.QueuedConnection,
        )
        worker.error.connect(
            lambda msg: print(f"[Primary Location] {str(msg or '')[:300]}"),
            Qt.ConnectionType.QueuedConnection,
        )
        worker.result.connect(self._on_primary_location_result, Qt.ConnectionType.QueuedConnection)
        thread.started.connect(worker.run)
        thread.finished.connect(
            lambda w=worker, t=thread: self._cleanup_primary_location_thread(w, t),
            Qt.ConnectionType.QueuedConnection,
        )
        thread.start()

    def _on_primary_location_progress(self, msg, visual_row, uid=""):
        try:
            row = int(visual_row)
        except (TypeError, ValueError):
            row = None
        self._set_worker_status(
            WORKER_STATUS_TAGS["location"], msg, uid=uid, fallback_row=row,
        )

    def _on_primary_location_result(self, payload):
        if not isinstance(payload, dict) or self.current_cat not in self.categories:
            return
        accounts = self.categories[self.current_cat]["accounts"]
        data_idx = payload.get("data_idx")
        if isinstance(data_idx, bool) or not isinstance(data_idx, int):
            return
        if not (0 <= data_idx < len(accounts)) or not isinstance(accounts[data_idx], dict):
            return
        value = str(payload.get("location") or "").strip()
        if not value:
            return
        accounts[data_idx]["Primary location"] = value
        self.save_category(self.current_cat)
        row = self._visual_row_for_account_index(data_idx, -1)
        if row >= 0:
            self._set_cell_by_key(row, "Primary location", value)
            self._set_worker_status(
                WORKER_STATUS_TAGS["location"], f"Primary location: {value}",
                uid=str(accounts[data_idx].get("UID", "") or "").strip(),
                fallback_row=row,
            )
        self.update_footer()

    def _on_stop_primary_location(self):
        self._primary_loc_queue.clear()
        for w, _t in list(self._workers):
            if isinstance(w, PrimaryLocationWorker):
                try:
                    w.stop()
                except Exception:
                    pass

    def _cleanup_primary_location_thread(self, worker, thread):
        self._active_primary_locs = max(0, self._active_primary_locs - 1)
        thread.deleteLater()
        worker.deleteLater()
        self._workers[:] = [(w, t) for w, t in self._workers if w is not worker]
        if self.current_cat in self.categories:
            self.save_category(self.current_cat)
            self.refresh_table()
        if self._primary_loc_queue:
            self._process_primary_loc_queue()
        elif self._active_primary_locs == 0:
            self._stop_working_timer()
            self.stop_btn.setEnabled(False)
            self._update_start_enabled()

    def _get_page_selected(self, rows):
        if self.current_cat not in self.categories:
            return
        accounts = self.categories[self.current_cat]["accounts"]
        added = 0
        for visual_row in sorted(rows):
            idx_item = self.table.item(visual_row, 0)
            data_idx = idx_item.data(Qt.ItemDataRole.UserRole) if idx_item else visual_row
            if not isinstance(data_idx, int) or not 0 <= data_idx < len(accounts):
                continue
            self._get_page_queue.append((accounts[data_idx], data_idx, visual_row))
            added += 1
        if added:
            self._start_working_timer()
            self._process_get_page_queue()

    def _process_get_page_queue(self):
        while self._get_page_queue and self._active_get_pages < max(1, self._thread_count):
            entry, data_idx, visual_row = self._get_page_queue.pop(0)
            self._run_get_page(entry, data_idx, visual_row)

    def _run_get_page(self, entry, data_idx, visual_row):
        self._active_get_pages += 1
        worker = GetPageWorker(
            entry, data_idx, visual_row,
            chrome_config=self._chrome_config(),
            monitor_index=self._chrome_monitor(),
            grid_index=visual_row,
        )
        self._attach_run_log(worker, "[GET PAGE]")
        get_title = str(entry.get("Name", "") or "").strip() or str(entry.get("UID", "") or "").strip() or "Account"
        self._wire_chrome_manager(
            worker, f"getpage:{data_idx}:{id(worker)}", get_title, "GET PAGE",
        )
        thread = QThread()
        worker.moveToThread(thread)
        self._workers.append((worker, thread))
        worker.progress.connect(self._on_get_page_progress)
        worker.error.connect(self._on_get_page_error)
        worker.pages_found.connect(self._on_get_page_results)
        worker.finished.connect(thread.quit)
        thread.started.connect(worker.run)
        thread.finished.connect(
            lambda w=worker, t=thread: self._cleanup_get_page_thread(w, t)
        )
        thread.start()

    def _cleanup_get_page_thread(self, worker, thread):
        self._active_get_pages = max(0, self._active_get_pages - 1)
        thread.deleteLater()
        worker.deleteLater()
        self._workers[:] = [(w, t) for w, t in self._workers if w is not worker]
        if not self._get_page_queue and not self._active_get_pages:
            self._stop_working_timer()
            self.update_footer()
        else:
            self._process_get_page_queue()

    def _on_get_page_progress(self, msg, visual_row):
        pass

    def _on_get_page_error(self, msg):
        pass

    def _on_get_page_results(self, data_idx, pages):
        append_run_log("[GET PAGE]", f"data_idx={data_idx}: pages found={len(pages or [])}")
        if self.current_cat not in self.categories:
            return
        data = self.categories[self.current_cat]
        accounts = data.get("accounts", [])
        if not isinstance(data_idx, int) or not 0 <= data_idx < len(accounts):
            return
        entry = accounts[data_idx]
        entry["Page"] = str(len(pages))
        category_pages = data.setdefault("pages", [])
        data.setdefault("page_no", len(category_pages) + 1)
        name = str(entry.get("Name", "") or "").strip()
        uid = str(entry.get("UID", "") or "").strip()
        admin = f"{name} ({uid})".strip()
        admin_norm = admin.casefold()
        uid_norm = uid.casefold()
        added = 0
        for page in pages:
            page_name = str(page.get("Page Name", "") or "").strip()
            if not page_name:
                continue
            pid = str(page.get("PID", "") or "").strip()
            page_norm = page_name.casefold()
            existing = None
            for row in category_pages:
                row_admin = str(row.get("facebook (admin)", "") or "").strip().casefold()
                row_name = str(row.get("Page Name", "") or "").strip().casefold()
                if row_name == page_norm and (
                    (admin_norm and admin_norm in row_admin)
                    or (uid_norm and uid_norm in row_admin)
                    or (not row_admin and not admin_norm and not uid_norm)
                ):
                    existing = row
                    break
            if existing is not None:
                if pid and not str(existing.get("PID", "") or "").strip():
                    existing["PID"] = pid
                continue
            row = {page_store_key(k): "" for k in TABLE_KEYS_PAGE}
            row["#"] = str(data.get("page_no", len(category_pages) + 1))
            row["facebook (admin)"] = admin
            row["PID"] = pid
            row["Page Name"] = page_name
            category_pages.append(row)
            data["page_no"] = int(data.get("page_no", len(category_pages))) + 1
            added += 1
        self.save_category(self.current_cat)
        if self._view_mode == "accounts":
            self.refresh_table()
        else:
            self.refresh_page_table()

    def _show_code_dialog(self, title, code):
        dialog = QDialog(self)
        dialog.setWindowTitle(title)
        dialog.setMinimumWidth(340)
        layout = QVBoxLayout(dialog)
        layout.setSpacing(12)
        code_label = QLabel(code)
        code_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        code_label.setStyleSheet("font-size: 22px; font-weight: bold; font-family: monospace;")
        layout.addWidget(code_label)
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        copy_btn = QPushButton(" Copy Code")
        copy_btn.clicked.connect(lambda: (QApplication.clipboard().setText(code), dialog.accept()))
        btn_row.addWidget(copy_btn)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(dialog.reject)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)
        dialog.exec()

    def _get_yandex_code(self, visual_row):
        if self.current_cat not in self.categories:
            return
        accounts = self.categories[self.current_cat]["accounts"]
        idx_item = self.table.item(visual_row, 0)
        data_idx = idx_item.data(Qt.ItemDataRole.UserRole) if idx_item else visual_row
        if not isinstance(data_idx, int) or data_idx >= len(accounts):
            return
        entry = accounts[data_idx]
        target_email = entry.get("Mail", "").strip()
        if not target_email:
            QMessageBox.warning(self, "Warning", "No email address for this account.")
            return
        if not self._yandex_username or not self._yandex_password:
            QMessageBox.warning(self, "Warning", "Yandex credentials not configured. Go to Settings first.")
            return
        code = yandex_mail.get_code(self._yandex_username, self._yandex_password, target_email)
        if code:
            self._show_code_dialog("Yandex Code", str(code))
        else:
            QMessageBox.information(self, "Yandex Code", "No code found.")

    def _get_2fa_code(self, visual_row):
        if self.current_cat not in self.categories:
            return
        accounts = self.categories[self.current_cat]["accounts"]
        idx_item = self.table.item(visual_row, 0)
        data_idx = idx_item.data(Qt.ItemDataRole.UserRole) if idx_item else visual_row
        if not isinstance(data_idx, int) or data_idx >= len(accounts):
            return
        entry = accounts[data_idx]
        secret = normalize_2fa_secret(entry.get("2FA", ""))
        if not secret:
            QMessageBox.warning(self, "Warning", "No 2FA secret for this account.")
            return
        try:
            totp = pyotp.TOTP(secret)
            code = totp.now()
            self._show_code_dialog("2FA Code", code)
        except Exception as e:
            QMessageBox.critical(self, "Error", f"Failed to generate 2FA code:\n{e}")

    def _move_selected(self, rows, target_cat):
        if self.current_cat not in self.categories or target_cat not in self.categories:
            return
        src = self.categories[self.current_cat]["accounts"]
        dst = self.categories[target_cat]["accounts"]
        data_rows = []
        for r in sorted(rows, reverse=True):
            idx_item = self.table.item(r, 0)
            data_idx = idx_item.data(Qt.ItemDataRole.UserRole) if idx_item else r
            if isinstance(data_idx, int) and data_idx < len(src):
                data_rows.append(data_idx)
        for r in sorted(data_rows, reverse=True):
            entry = src.pop(r)
            entry["#"] = str(len(dst) + 1)
            dst.append(entry)
        for i, entry in enumerate(src):
            entry["#"] = str(i + 1)
        self.categories[self.current_cat]["no"] = len(src) + 1
        self.categories[target_cat]["no"] = len(dst) + 1
        self.save_category(self.current_cat)
        self.save_category(target_cat)
        self.refresh_table()

    def reload_from_disk(self):
        cat = self.current_cat
        if cat and cat in self.categories:
            path = self.cat_path(cat)
            if os.path.exists(path):
                try:
                    with open(path, "r", encoding="utf-8") as f:
                        self.categories[cat] = self._normalize_category_data(json.load(f))
                except Exception:
                    pass
        self.refresh_table()
        self.refresh_page_table()

    def _check_live_selected(self, rows):
        if self.current_cat not in self.categories:
            return
        accounts = self.categories[self.current_cat]["accounts"]
        uid_list = []
        self._check_rows = []
        self._check_visual_rows = []
        for r in sorted(rows):
            idx_item = self.table.item(r, 0)
            data_idx = idx_item.data(Qt.ItemDataRole.UserRole) if idx_item else r
            if isinstance(data_idx, int) and data_idx < len(accounts):
                uid = accounts[data_idx].get("UID", "").strip()
                uid_list.append(uid)
                self._check_rows.append(data_idx)
                self._check_visual_rows.append(r)
        if not uid_list:
            return
        self._run_check(uid_list)

    def _on_check_progress(self, uid, result, live, die, total):
        if hasattr(self, '_loading') and self._loading:
            self._loading.setLabelText(
                f"\U0001F504 Checking...  \u2705 Live: {live}  \u274C Die: {die}  / {total}"
            )
        QApplication.processEvents()

    def _run_check(self, uid_list):
        self._loading = QProgressDialog("\U0001F504 Checking UIDs...", None, 0, 0, self)
        self._loading.setWindowTitle("\U0001F504 Check Live")
        self._loading.setFixedWidth(320)
        self._loading.setModal(True)
        self._loading.show()

        worker = CheckWorker(uid_list)
        thread = QThread()
        worker.moveToThread(thread)
        self._workers.append((worker, thread))
        thread.started.connect(worker.run)
        worker.checked.connect(self._on_check_progress)
        worker.finished.connect(self._on_check_done)
        worker.finished.connect(thread.quit)
        thread.finished.connect(lambda: self._cleanup_worker(worker, thread))
        thread.start()

    def _on_check_done(self, results):
        if hasattr(self, '_loading') and self._loading:
            self._loading.close()
            self._loading = None
        if self.current_cat not in self.categories:
            return
        accounts = self.categories[self.current_cat]["accounts"]
        live = die = unknown = 0
        for uid, result in results:
            if result == "Live":
                live += 1
            elif result == "Unknown":
                unknown += 1
            else:
                die += 1
            for r in self._check_rows:
                if r < len(accounts) and accounts[r].get("UID", "").strip() == uid:
                    # "Unknown" (no profile photo / Graph unreachable) must not clobber
                    # a working account's status.
                    if result != "Unknown":
                        accounts[r]["Status"] = result
                    break
        self.save_category(self.current_cat)
        for (uid, result), vr in zip(results, self._check_visual_rows):
            if result == "Unknown":
                self._set_row_status(vr, "Unknown", self._waiting_color())
            else:
                self._set_row_status(vr, result, self._status_color(result))
        self.update_footer()
        append_run_log(
            "[CHECK LIVE]",
            f"Live={live} Die={die} Unknown={unknown} Total={len(results)}",
        )
        QMessageBox.information(
            self, "\U0001F504 Check Live Complete",
            f"\u2705 Live: {live}\n\u274C Die: {die}\n\u2753 Unknown: {unknown}\n"
            f"\U0001F4CA Total: {len(results)}"
        )

    def _delete_accounts(self, rows):
        if self.current_cat not in self.categories:
            return
        confirm = QMessageBox.question(
            self, "Confirm Delete",
            f"Delete {len(rows)} selected account(s)?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return
        accounts = self.categories[self.current_cat]["accounts"]
        data_rows = []
        for r in sorted(rows, reverse=True):
            idx_item = self.table.item(r, 0)
            data_idx = idx_item.data(Qt.ItemDataRole.UserRole) if idx_item else r
            if isinstance(data_idx, int) and data_idx < len(accounts):
                data_rows.append(data_idx)
        for r in sorted(data_rows, reverse=True):
            accounts.pop(r)
        for i, entry in enumerate(accounts):
            entry["#"] = str(i + 1)
        self.categories[self.current_cat]["no"] = len(accounts) + 1
        self.save_category(self.current_cat)
        self.refresh_table()

    def open_account(self, visual_row, target_url="", pid="", page_name=""):
        if self.current_cat not in self.categories:
            return
        idx_item = self.table.item(visual_row, 0)
        data_idx = idx_item.data(Qt.ItemDataRole.UserRole) if idx_item else visual_row
        if not isinstance(data_idx, int):
            return
        accounts = self.categories[self.current_cat]["accounts"]
        if data_idx >= len(accounts):
            return
        entry = accounts[data_idx]
        cat_name = self.current_cat
        self._browser_queue.append((entry, cat_name, data_idx, target_url or "", pid or "", page_name or ""))
        self._process_browser_queue()

    def _stamp_ip_geo(self, entry):
        try:
            geo = get_ip_geo()
        except Exception:
            geo = None
        if geo:
            ip = geo.get("ip", "")
            loc = ", ".join([x for x in [geo.get("city", ""), geo.get("country", "")] if x])
            if ip:
                entry["IP address"] = ip
            if loc:
                entry["Location"] = loc
        return bool(geo)

    def _process_browser_queue(self):
        while self._browser_queue and self._active_browsers < self._thread_count:
            item = self._browser_queue.pop(0)
            entry, cat_name, row = item[:3]
            target_url = item[3] if len(item) > 3 else ""
            pid = item[4] if len(item) > 4 else ""
            page_name = item[5] if len(item) > 5 else ""
            self._run_browser(entry, cat_name, row, target_url, pid, page_name)

    def _run_browser(self, entry, cat_name, row, target_url="", pid="", page_name=""):
        self._active_browsers += 1
        self._show_chrome_manager()
        grid_index = getattr(self, "_browser_counter", 0)
        self._browser_counter = grid_index + 1
        worker = BrowserWorker(
            entry, cat_name, row,
            self._chrome_monitor(),
            self._chrome_config(),
            target_url=target_url,
            pid=pid,
            page_name=page_name,
            grid_index=grid_index,
        )
        try:
            slot_title = str(entry.get("Name", "") or "").strip() or str(entry.get("UID", "") or "").strip() or "Account"
            if page_name:
                slot_title = f"{slot_title} - {page_name}"
            worker._chrome_owner = f"open:{cat_name}:{row}:{id(entry)}"
            worker._chrome_title = slot_title
            worker._chrome_status = "OPEN PAGE" if (page_name or pid) else "OPEN ACCOUNT"
        except Exception:
            pass
        worker.driver_ready.connect(self._on_worker_driver_ready, Qt.ConnectionType.QueuedConnection)
        self._attach_run_log(worker, "[OPEN]")
        thread = QThread()
        worker.moveToThread(thread)
        self._workers.append((worker, thread))
        thread.started.connect(worker.run)
        worker.finished.connect(self._on_browser_done)
        worker.finished.connect(thread.quit)
        worker.page_failed.connect(self._on_page_open_failed)
        thread.finished.connect(lambda: self._cleanup_worker(worker, thread))
        thread.start()

    def _on_page_open_failed(self, msg):
        pass

    def _cleanup_worker(self, worker, thread):
        self._active_browsers -= 1
        thread.deleteLater()
        worker.deleteLater()
        self._workers[:] = [(w, t) for w, t in self._workers if w is not worker]
        if self._active_browsers <= 0 and not self._browser_queue:
            self._active_browsers = 0
            self._browser_counter = 0
        self._process_browser_queue()

    def _on_browser_done(self, used_ua, cat_name, row, name=""):
        if cat_name in self.categories:
            accounts = self.categories[cat_name]["accounts"]
            if row < len(accounts):
                entry = accounts[row]
                try:
                    append_run_log(
                        "[OPEN]",
                        f"Account opened: UID={entry.get('UID', '')} Name={name or entry.get('Name', '')} "
                        f"cat={cat_name} row={row}",
                    )
                except Exception:
                    pass
                changed = False
                if name and is_placeholder_facebook_name(entry.get("Name", "")):
                    entry["Name"] = name
                    changed = True
                if name:
                    self._update_chrome_slot(f"open:{cat_name}:{row}:{id(entry)}", title=name)
                if used_ua and used_ua != entry.get("User-Agents", ""):
                    entry["User-Agents"] = used_ua
                    changed = True
                # IP/Location may have been set on entry by worker
                if entry.get("IP address") or entry.get("Location"):
                    changed = True
                if changed:
                    self.save_category(cat_name)
                    if self.current_cat == cat_name:
                        self.refresh_table()

    def on_import(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("\U0001F4E5 Import Accounts")
        dialog.setFixedSize(800, 600)
        layout = QVBoxLayout(dialog)

        layout.addWidget(QLabel("\U0001F4E5 Paste account data (pipe | separated):"))
        text = QTextEdit()
        text.setPlaceholderText(
            "Name|UID|Password|2FA|Mail|Passwordmail|Cookie\n"
            "John|123456|pass123|SECRET|j@m.com|mailpass|cookie_value"
        )
        layout.addWidget(text)

        check_group = QGroupBox("\u2699\uFE0F Select columns to import:")
        check_layout = QGridLayout(check_group)
        imp_cols = getattr(self, '_import_columns', list(DEFAULT_IMPORT_COLUMNS))
        imp_checkboxes = []
        check_names = IMPORT_KEYS
        for i, name in enumerate(check_names):
            cb = QCheckBox(name)
            cb.setChecked(i in imp_cols)
            imp_checkboxes.append(cb)
            check_layout.addWidget(cb, i // 5, i % 5)
        layout.addWidget(check_group)

        btn_layout = QHBoxLayout()
        ok_btn = QPushButton("\u2705 OK")
        cancel_btn = QPushButton("\u274C Cancel")
        btn_layout.addStretch()
        btn_layout.addWidget(cancel_btn)
        btn_layout.addWidget(ok_btn)
        layout.addLayout(btn_layout)

        ok_btn.clicked.connect(dialog.accept)
        cancel_btn.clicked.connect(dialog.reject)

        if dialog.exec() != QDialog.DialogCode.Accepted:
            return

        self._import_columns = [i for i, cb in enumerate(imp_checkboxes) if cb.isChecked()]
        self._save_config()

        col_map = self._import_columns

        if not col_map:
            QMessageBox.warning(self, "Warning", "Select at least one column.")
            return

        lines = text.toPlainText().strip().splitlines()
        count = 0
        keys = IMPORT_KEYS
        for line in lines:
            line = line.strip()
            if not line:
                continue
            parts = [p.strip() for p in line.split("|")]
            if len(parts) != len(col_map):
                continue
            entry = {key: "" for key in TABLE_KEYS}
            entry["#"] = str(self.no)
            entry["Status"] = "Die"
            for j, col_idx in enumerate(col_map):
                if 0 <= col_idx < len(keys):
                    entry[keys[col_idx]] = parts[j]
            self._normalize_account(entry)
            self.categories[self.current_cat]["accounts"].append(entry)
            self.no += 1
            count += 1

        self.categories[self.current_cat]["no"] = self.no
        self.save_category(self.current_cat)
        self.refresh_table()
        QMessageBox.information(self, "\u2705 Import Done", f"\U0001F4E5 Imported {count} entries.")

    def on_settings(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("\u2699\ufe0f Settings")
        dialog.setMinimumSize(800, 600)
        dialog.resize(900, 600)
        outer_layout = QVBoxLayout(dialog)
        outer_layout.setSpacing(10)
        scroll = QScrollArea(dialog)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setSpacing(10)
        scroll.setWidget(content)
        outer_layout.addWidget(scroll)

        grp = QGroupBox("Copy Account info")
        grp_layout = QGridLayout(grp)
        copy_cols = getattr(self, '_copy_columns', list(range(len(COPY_KEYS))))
        key_names = COPY_KEYS
        cb_list = []
        for i, name in enumerate(key_names):
            cb = QCheckBox(name)
            cb.setChecked(i in copy_cols)
            cb_list.append(cb)
            grp_layout.addWidget(cb, i // 5, i % 5)
        layout.addWidget(grp)

        yandex_grp = QGroupBox("Yandex Account")
        yandex_layout = QVBoxLayout(yandex_grp)
        yandex_layout.setSpacing(8)

        row = QHBoxLayout()
        row.setSpacing(12)

        user_box = QHBoxLayout()
        user_box.setSpacing(6)
        user_box.addWidget(QLabel("Username:"))
        self._yandex_username_input = QLineEdit()
        self._yandex_username_input.setText(self._yandex_username)
        self._yandex_username_input.setPlaceholderText("yandex email")
        self._yandex_username_input.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        user_box.addWidget(self._yandex_username_input, 1)
        row.addLayout(user_box, 1)

        pass_box = QHBoxLayout()
        pass_box.setSpacing(6)
        pass_box.addWidget(QLabel("Password:"))
        self._yandex_password_input = QLineEdit()
        self._yandex_password_input.setText(self._yandex_password)
        self._yandex_password_input.setEchoMode(QLineEdit.EchoMode.Password)
        self._yandex_password_input.setPlaceholderText("yandex password")
        self._yandex_password_input.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        pass_box.addWidget(self._yandex_password_input, 1)
        row.addLayout(pass_box, 1)

        yandex_layout.addLayout(row)

        layout.addWidget(yandex_grp)

        general_grp = QGroupBox("General")
        general_layout = QVBoxLayout(general_grp)
        general_layout.setSpacing(8)

        thread_row = QHBoxLayout()
        thread_row.addWidget(QLabel("Browser thread:"))
        self._thread_spin = QSpinBox()
        self._thread_spin.setMinimum(1)
        self._thread_spin.setMaximum(20)
        self._thread_spin.setValue(self._thread_count)
        self._thread_spin.setFixedWidth(80)
        thread_row.addWidget(self._thread_spin)
        thread_row.addSpacing(16)
        chrome_manager_cb = QCheckBox("Chrome Manager")
        chrome_manager_cb.setChecked(bool(getattr(self, "_chrome_manager", False)))
        chrome_manager_cb.setToolTip("Enable Chrome Manager mode")
        thread_row.addWidget(chrome_manager_cb)
        thread_row.addStretch()
        general_layout.addLayout(thread_row)

        slot_row = QHBoxLayout()
        slot_row.addWidget(QLabel("Chrome Manager slot size:"))
        self._cm_slot_w_spin = QSpinBox()
        self._cm_slot_w_spin.setRange(10, 49)
        self._cm_slot_w_spin.setSuffix(" %")
        self._cm_slot_w_spin.setValue(int(getattr(self, "_chrome_manager_slot_w_pct", 20) or 20))
        self._cm_slot_w_spin.setFixedWidth(90)
        self._cm_slot_w_spin.setToolTip(
            "Embedded Chrome slot width as % of the Chrome Manager window width (max 49% = under half)"
        )
        slot_row.addWidget(self._cm_slot_w_spin)
        slot_row.addWidget(QLabel("x"))
        self._cm_slot_h_spin = QSpinBox()
        self._cm_slot_h_spin.setRange(10, 49)
        self._cm_slot_h_spin.setSuffix(" %")
        self._cm_slot_h_spin.setValue(int(getattr(self, "_chrome_manager_slot_h_pct", 20) or 20))
        self._cm_slot_h_spin.setFixedWidth(90)
        self._cm_slot_h_spin.setToolTip(
            "Embedded Chrome slot height as % of the Chrome Manager window height (max 49% = under half)"
        )
        slot_row.addWidget(self._cm_slot_h_spin)
        slot_row.addStretch()
        general_layout.addLayout(slot_row)
        for _i in range(slot_row.count()):
            _item = slot_row.itemAt(_i)
            _w = _item.widget() if _item else None
            if _w is not None:
                _w.setVisible(False)

        update_grp = QGroupBox("App Update")
        update_layout = QVBoxLayout(update_grp)
        update_layout.setSpacing(8)
        auto_update_cb = QCheckBox("Enable Auto Update (GitHub Releases)")
        auto_update_cb.setChecked(bool(getattr(self, "_auto_update_enabled", True)))
        auto_update_cb.setToolTip("Check GitHub Releases for signed/checksummed updates.")
        update_layout.addWidget(auto_update_cb)
        startup_update_cb = QCheckBox("Check for updates on startup")
        startup_update_cb.setChecked(bool(getattr(self, "_update_check_on_startup", True)))
        update_layout.addWidget(startup_update_cb)
        repo_row = QHBoxLayout()
        repo_row.addWidget(QLabel("GitHub Owner:"))
        update_owner_input = QLineEdit(str(getattr(self, "_update_repo_owner", APP_UPDATE_OWNER) or ""))
        update_owner_input.setPlaceholderText("owner")
        repo_row.addWidget(update_owner_input, 1)
        repo_row.addSpacing(10)
        repo_row.addWidget(QLabel("Repo:"))
        update_repo_input = QLineEdit(str(getattr(self, "_update_repo_name", APP_UPDATE_REPO) or ""))
        update_repo_input.setPlaceholderText("repo")
        repo_row.addWidget(update_repo_input, 1)
        update_layout.addLayout(repo_row)
        update_note = QLabel("Updates use HTTPS + GitHub host pinning + SHA-256 verification. No private token is stored in the app.")
        update_note.setWordWrap(True)
        update_note.setStyleSheet("color: #9a9a9a;")
        update_layout.addWidget(update_note)
        layout.addWidget(update_grp)

        screen_items = [
            f"Monitor {i + 1}: {screen.name()} ({screen.geometry().width()}x{screen.geometry().height()})"
            for i, screen in enumerate(QApplication.screens())
        ]
        size_items = [f"{x / 10:.1f}" for x in range(1, 21)]
        cfg = self._chrome_config()
        row = QHBoxLayout()
        row.addWidget(QLabel("Monitor:"))
        mon_combo = QComboBox()
        mon_combo.addItems(screen_items)
        mon_idx = self._chrome_monitor()
        if 0 <= mon_idx < mon_combo.count():
            mon_combo.setCurrentIndex(mon_idx)
        mon_combo.setFixedWidth(300)
        mon_combo.setFixedHeight(26)
        row.addWidget(mon_combo)
        row.addSpacing(12)
        row.addWidget(QLabel("Grid Columns:"))
        grid_spin = QSpinBox()
        grid_spin.setRange(1, 20)
        grid_spin.setValue(cfg["grid_columns"])
        grid_spin.setFixedWidth(60)
        grid_spin.setFixedHeight(26)
        row.addWidget(grid_spin)
        row.addSpacing(12)
        row.addWidget(QLabel("Size:"))
        size_combo = QComboBox()
        size_combo.addItems(size_items)
        size_combo.setCurrentText(cfg["scale_factor"])
        size_combo.setFixedWidth(60)
        size_combo.setFixedHeight(26)
        row.addWidget(size_combo)
        row.addStretch()
        general_layout.addLayout(row)

        layout.addWidget(general_grp)

        chrome_grp = QGroupBox("Chromedriver Info")
        chrome_layout = QVBoxLayout(chrome_grp)
        chrome_layout.setSpacing(4)

        chromedriver_row = QHBoxLayout()
        chromedriver_row.addWidget(QLabel("ChromeDriver:"))
        self._chromedriver_label = QLabel("")
        chromedriver_row.addWidget(self._chromedriver_label)
        chromedriver_row.addStretch()
        update_cd_btn = QPushButton("Update ChromeDriver")
        update_cd_btn.clicked.connect(self._on_update_chromedriver)
        chromedriver_row.addWidget(update_cd_btn)
        chrome_layout.addLayout(chromedriver_row)
        layout.addWidget(chrome_grp)

        layout.addStretch()

        btn_layout = QHBoxLayout()
        btn_layout.addStretch()
        save_btn = QPushButton("\u2705 Save")
        save_btn.clicked.connect(dialog.accept)
        btn_layout.addWidget(save_btn)
        outer_layout.addLayout(btn_layout)

        version = get_version()
        if version:
            self._chromedriver_label.setText(version)
            self._chromedriver_label.setStyleSheet("color: #27ae60;")
        else:
            self._chromedriver_label.setText("Not found")
            self._chromedriver_label.setStyleSheet("color: red;")

        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._chrome_manager = chrome_manager_cb.isChecked()
            if not self._chrome_manager and getattr(self, "_chrome_manager_dialog", None) is not None:
                try:
                    self._chrome_manager_dialog.release_all(restore=True)
                    self._chrome_manager_dialog.hide()
                except Exception:
                    pass
            self._copy_columns = [i for i, cb in enumerate(cb_list) if cb.isChecked()]
            self._yandex_username = self._yandex_username_input.text().strip()
            self._yandex_password = self._yandex_password_input.text().strip()
            self._thread_count = self._thread_spin.value()
            self._chrome_manager_slot_w_pct = int(self._cm_slot_w_spin.value())
            self._chrome_manager_slot_h_pct = int(self._cm_slot_h_spin.value())
            self._auto_update_enabled = bool(auto_update_cb.isChecked())
            self._update_check_on_startup = bool(startup_update_cb.isChecked())
            self._update_repo_owner = update_owner_input.text().strip()
            self._update_repo_name = update_repo_input.text().strip()
            cm_dlg = getattr(self, "_chrome_manager_dialog", None)
            if cm_dlg is not None:
                try:
                    cm_dlg.set_slot_percent(self._chrome_manager_slot_w_pct, self._chrome_manager_slot_h_pct)
                except Exception:
                    pass
            self._chrome_options.update({
                "monitor_index": mon_combo.currentIndex(),
                "grid_columns": grid_spin.value(),
                "scale_factor": size_combo.currentText(),
            })
            self._selected_monitor = self._chrome_options["monitor_index"]
            self._active_account_config["grid_columns"] = self._chrome_options["grid_columns"]
            self._active_account_config["scale_factor"] = self._chrome_options["scale_factor"]
            self._save_config()

    def _on_update_chromedriver(self):
        self._chromedriver_label.setText("Downloading...")
        self._chromedriver_label.setStyleSheet("color: orange;")
        QApplication.processEvents()
        try:
            version = update()
            self._chromedriver_label.setText(version or "Updated")
            self._chromedriver_label.setStyleSheet("color: #27ae60;")
        except Exception as e:
            self._chromedriver_label.setText(f"Error: {e}")
            self._chromedriver_label.setStyleSheet("color: red;")

    def on_Update(self):
        self.check_for_updates(manual=True)

    def check_for_updates(self, manual=False):
        if not bool(getattr(self, "_auto_update_enabled", True)):
            if manual:
                QMessageBox.information(self, "Update", "Auto Update is disabled in Settings.")
            return
        if getattr(self, "_update_check_thread", None) is not None:
            if manual:
                QMessageBox.information(self, "Update", "Update check is already running.")
            return
        owner = str(getattr(self, "_update_repo_owner", APP_UPDATE_OWNER) or APP_UPDATE_OWNER).strip()
        repo = str(getattr(self, "_update_repo_name", APP_UPDATE_REPO) or APP_UPDATE_REPO).strip()
        if not owner or not repo:
            if manual:
                QMessageBox.warning(self, "Update", "Update repository is not configured.\nSet GitHub owner/repo in Settings or build with NEXUS_GITHUB_OWNER/REPO.")
            return
        try:
            append_run_log("[UPDATE]", f"Checking updates owner={owner} repo={repo} manual={manual}")
        except Exception:
            pass
        thread = QThread(self)
        worker = app_update.UpdateCheckWorker(owner, repo, APP_VERSION)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.finished.connect(lambda result, m=manual: self._on_update_check_finished(result, m))
        worker.failed.connect(lambda msg, m=manual: self._on_update_check_failed(msg, m))
        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._clear_update_check_refs)
        self._update_check_thread = thread
        self._update_check_worker = worker
        if manual and hasattr(self, "status_label"):
            self.status_label.setText("Checking for updates...")
        thread.start()

    def _clear_update_check_refs(self):
        self._update_check_thread = None
        self._update_check_worker = None

    def _clear_update_download_refs(self):
        self._update_download_thread = None
        self._update_download_worker = None

    def _on_update_check_failed(self, msg, manual):
        try:
            append_run_log("[UPDATE]", f"Update check failed: {msg}")
        except Exception:
            pass
        if manual:
            QMessageBox.warning(self, "Update", f"Update check failed:\n{msg}")

    def _on_update_check_finished(self, result, manual):
        self._update_last_result = result if isinstance(result, dict) else None
        if not isinstance(result, dict):
            if manual:
                QMessageBox.warning(self, "Update", "Invalid update response.")
            return
        if not result.get("has_update"):
            try:
                append_run_log("[UPDATE]", f"No update. current={result.get('current_version')} latest={result.get('latest_version')}")
            except Exception:
                pass
            if manual:
                QMessageBox.information(self, "Update", f"You are up to date.\n\nCurrent version: {result.get('current_version')}")
            return
        if not manual and self._update_prompt_open:
            return
        self._prompt_update_install(result, manual=manual)

    def _prompt_update_install(self, result, manual=False):
        self._update_prompt_open = True
        try:
            latest = str(result.get("latest_version") or "")
            current = str(result.get("current_version") or APP_VERSION)
            body = str(result.get("body") or "").strip() or "(No changelog provided.)"
            name = str(result.get("asset_name") or "update package")
            text = (
                f"A new version is available.\n\nCurrent: {current}\nLatest: {latest}\nPackage: {name}\n\n"
                f"Changelog:\n{body[:4000]}"
            )
            box = QMessageBox(self)
            box.setWindowTitle("Update Available")
            box.setIcon(QMessageBox.Icon.Information)
            box.setText(f"NEXUS-FBFARM v{latest} is available.")
            box.setInformativeText("Install now? The app will verify SHA-256 before applying.")
            box.setDetailedText(text)
            install_btn = box.addButton("Install", QMessageBox.ButtonRole.AcceptRole)
            skip_btn = box.addButton("Skip", QMessageBox.ButtonRole.RejectRole)
            box.setDefaultButton(install_btn)
            box.exec()
            clicked = box.clickedButton()
            if clicked == install_btn:
                self._start_update_download(result)
            else:
                try:
                    append_run_log("[UPDATE]", f"User skipped update {current} -> {latest}")
                except Exception:
                    pass
        finally:
            self._update_prompt_open = False

    def _start_update_download(self, result):
        if getattr(self, "_update_download_thread", None) is not None:
            QMessageBox.information(self, "Update", "Update download is already running.")
            return
        progress = QProgressDialog("Downloading update...", "Cancel", 0, 100, self)
        progress.setWindowTitle("Updating NEXUS-FBFARM")
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setMinimumDuration(0)
        progress.setValue(0)

        thread = QThread(self)
        worker = app_update.UpdateDownloadWorker(result)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.progress.connect(lambda read, total: self._on_update_download_progress(progress, read, total))
        worker.finished.connect(lambda res: self._on_update_download_finished(progress, res))
        worker.failed.connect(lambda msg: self._on_update_download_failed(progress, msg))
        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._clear_update_download_refs)
        progress.canceled.connect(lambda: self._on_update_download_canceled(thread, worker, progress))
        self._update_download_thread = thread
        self._update_download_worker = worker
        thread.start()

    def _on_update_download_canceled(self, thread, worker, progress):
        # Cooperative cancellation is limited (urllib download). We avoid killing thread mid-write.
        try:
            append_run_log("[UPDATE]", "Update download canceled by user (will ignore result if it completes).")
        except Exception:
            pass
        progress.setLabelText("Cancel requested...")

    def _on_update_download_progress(self, progress, read, total):
        if progress.wasCanceled():
            return
        if total > 0:
            pct = max(0, min(100, int((read * 100) / total)))
            progress.setRange(0, 100)
            progress.setValue(pct)
            progress.setLabelText(f"Downloading update... {pct}% ({read // 1024} KB / {total // 1024} KB)")
        else:
            progress.setRange(0, 0)
            progress.setLabelText(f"Downloading update... ({read // 1024} KB)")

    def _on_update_download_failed(self, progress, msg):
        try:
            progress.close()
        except Exception:
            pass
        try:
            append_run_log("[UPDATE]", f"Update download/install prep failed: {msg}")
        except Exception:
            pass
        QMessageBox.warning(self, "Update Failed", f"Update failed before install:\n{msg}\n\nNo files were swapped.")

    def _on_update_download_finished(self, progress, result):
        try:
            progress.close()
        except Exception:
            pass
        if isinstance(progress, QProgressDialog) and progress.wasCanceled():
            try:
                append_run_log("[UPDATE]", "Downloaded update ignored because user canceled.")
            except Exception:
                pass
            return
        if not isinstance(result, dict):
            QMessageBox.warning(self, "Update Failed", "Invalid update package result.")
            return
        self._install_downloaded_update(result)

    def _install_downloaded_update(self, result):
        if not app_update.is_frozen():
            QMessageBox.information(
                self,
                "Update Downloaded",
                "Update package was downloaded and verified (SHA-256 passed).\n\n"
                "Auto-swap is enabled only for packaged EXE builds. In source/dev mode, apply the update manually.\n\n"
                f"Package: {result.get('package_path')}"
            )
            return
        package_path = str(result.get("package_path") or "")
        expected_sha = str(result.get("sha256") or "")
        if not package_path or not os.path.exists(package_path):
            QMessageBox.warning(self, "Update Failed", "Verified package not found on disk.")
            return
        confirm = QMessageBox.question(
            self,
            "Install Update",
            "The update was downloaded and verified.\n\nInstall now? NEXUS-FBFARM will close, update safely, then relaunch.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return
        try:
            append_run_log("[UPDATE]", f"Preparing to install update package={package_path}")
        except Exception:
            pass
        # Preserve config before exit; release ChromeManager resources.
        try:
            self._save_config()
        except Exception:
            pass
        try:
            cm = getattr(self, "_chrome_manager_dialog", None)
            if cm is not None:
                cm.release_all(restore=True)
                cm.close()
        except Exception:
            pass
        try:
            helper = app_update.spawn_windows_swap_helper(
                package_path=package_path,
                target_exe=app_update.app_executable_path(),
                app_pid=os.getpid(),
                relaunch_path=app_update.app_executable_path(),
                cwd=app_update.app_base_dir(),
                expected_sha256=expected_sha,
            )
            append_run_log("[UPDATE]", f"Updater helper spawned script={helper.get('script')} log={helper.get('log')}")
        except Exception as e:
            try:
                append_run_log("[UPDATE]", f"Failed to spawn updater helper: {e}")
            except Exception:
                pass
            QMessageBox.critical(self, "Update Failed", f"Could not start updater helper:\n{e}\n\nNo files were swapped.")
            return
        QApplication.instance().quit()

    def _uncheck_other_cb(self, active_cb):
        pairs = (
            (self.verify_cb, self.verify_btn),
            (self.setup_cb, self.setup_info_btn),
            (self.create_acc_cb, self.create_acc_btn),
            (self.active_acc_cb, self.active_acc_btn),
            (self.auto_login_cb, self.auto_login_btn),
            (self.post_reel_cb, self.post_reel_btn),
            (self.create_page_cb, self.create_page_btn),
            (self.unlock_282_cb, self.unlock_282_btn),
        )
        for cb, btn in pairs:
            if cb is not active_cb and cb.isChecked():
                cb.blockSignals(True)
                cb.setChecked(False)
                cb.blockSignals(False)
                btn.setEnabled(False)

    def _batch_ready(self):
        """Batch Run is only available on the accounts (Facebook) view."""
        return getattr(self, "_view_mode", "accounts") != "pages" and bool(self._batch_steps_selected())

    def _any_function_checked(self):
        return bool(self._batch_ready()) or any(cb.isChecked() for cb in (
            self.verify_cb, self.setup_cb, self.create_acc_cb,
            self.active_acc_cb, self.auto_login_cb, self.post_reel_cb,
            self.create_page_cb, self.unlock_282_cb,
        ))

    def _update_start_enabled(self):
        # Never re-enable Start while a task is still running.
        if self.stop_btn.isEnabled():
            return
        self.start_btn.setEnabled(self._any_function_checked())

    def _on_verify_cb_toggled(self, checked):
        if checked:
            self._uncheck_other_cb(self.verify_cb)
        self.verify_btn.setEnabled(checked)
        self._update_start_enabled()

    def _on_setup_cb_toggled(self, checked):
        if checked:
            self._uncheck_other_cb(self.setup_cb)
        self.setup_info_btn.setEnabled(checked)
        self._update_start_enabled()

    def _on_create_acc_cb_toggled(self, checked):
        if checked:
            self._uncheck_other_cb(self.create_acc_cb)
        self.create_acc_btn.setEnabled(checked)
        self._update_start_enabled()

    def _on_active_acc_cb_toggled(self, checked):
        if checked:
            self._uncheck_other_cb(self.active_acc_cb)
        self.active_acc_btn.setEnabled(checked)
        self._update_start_enabled()

    def _on_auto_login_cb_toggled(self, checked):
        if checked:
            self._uncheck_other_cb(self.auto_login_cb)
        self.auto_login_btn.setEnabled(checked)
        self._update_start_enabled()

    def _on_post_reel_cb_toggled(self, checked):
        if checked:
            self._uncheck_other_cb(self.post_reel_cb)
        self.post_reel_btn.setStyleSheet("")
        self.post_reel_btn.setEnabled(checked)
        self._update_start_enabled()

    def _on_create_page_cb_toggled(self, checked):
        if checked:
            self._uncheck_other_cb(self.create_page_cb)
        self.create_page_btn.setStyleSheet("")
        self.create_page_btn.setEnabled(checked)
        self._update_start_enabled()

    def _on_unlock_282_cb_toggled(self, checked):
        if checked:
            self._uncheck_other_cb(self.unlock_282_cb)
        self.unlock_282_btn.setStyleSheet("")
        self.unlock_282_btn.setEnabled(checked)
        self._update_start_enabled()

    def _get_create_page_config(self, cat_name=None):
        cat_name = cat_name or self.current_cat
        configs = self._create_page_configs if isinstance(self._create_page_configs, dict) else {}
        per_cat = configs.get(cat_name)
        if not isinstance(per_cat, dict) or not per_cat:
            per_cat = self._create_page_default_config if isinstance(self._create_page_default_config, dict) else {}
        return normalize_create_page_config(per_cat)

    def on_create_page(self):
        if self.current_cat not in self.categories:
            return False
        dialog = AutoCreatePageDialog(self, config=self._get_create_page_config(self.current_cat))
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return False
        cfg = normalize_create_page_config(dialog.config)
        if isinstance(self._create_page_configs, dict):
            self._create_page_configs[self.current_cat] = dict(cfg)
            self._create_page_configs["_default"] = dict(cfg)
        else:
            self._create_page_configs = {self.current_cat: dict(cfg), "_default": dict(cfg)}
        self._create_page_default_config = dict(cfg)
        self._save_config()
        return True

    def _visual_row_for_account_index(self, data_idx, fallback_row=0):
        for r in range(self.table.rowCount()):
            item = self.table.item(r, 0)
            role = item.data(Qt.ItemDataRole.UserRole) if item else None
            if isinstance(role, int) and not isinstance(role, bool) and role == data_idx:
                return r
        if isinstance(fallback_row, int) and not isinstance(fallback_row, bool) and 0 <= fallback_row < self.table.rowCount():
            return fallback_row
        return -1

    def _on_start_create_page(self):
        if self.current_cat not in self.categories:
            return False
        data = self.categories[self.current_cat]
        accounts = data.get("accounts", [])
        if not accounts:
            QMessageBox.warning(self, "Auto Create Page", "No accounts in this category.")
            return False

        sel_rows = sorted({idx.row() for idx in self.table.selectedIndexes()})
        target_indices = []
        for r in sel_rows:
            item = self.table.item(r, 0)
            role = item.data(Qt.ItemDataRole.UserRole) if item else r
            d = role if isinstance(role, int) and not isinstance(role, bool) else r
            if isinstance(d, int) and 0 <= d < len(accounts) and d not in target_indices:
                target_indices.append(d)
        if not target_indices:
            target_indices = list(range(len(accounts)))

        cfg = self._get_create_page_config(self.current_cat)
        cat_name = self.current_cat
        added = 0
        for d in target_indices:
            entry = accounts[d]
            visual_row = self._visual_row_for_account_index(d, d)
            self._create_page_queue.append((entry, visual_row, d, dict(cfg), cat_name))
            self._set_row_status(visual_row, "Waiting...", self._waiting_color())
            added += 1

        if not added:
            return False

        self._create_page_batch_used = set()
        self._create_page_batch_counters = {}
        self._create_page_batch_cat = cat_name
        self._create_page_batch_had_success = False
        self._create_page_counter = 0
        self.start_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self._start_working_timer()
        self._process_create_page_queue()
        return True

    def _process_create_page_queue(self):
        limit = max(1, int(getattr(self, "_thread_count", 1) or 1))
        while self._create_page_queue and self._active_create_pages < limit:
            entry, visual_row, data_idx, cfg, cat_name = self._create_page_queue.pop(0)
            self._run_create_page(entry, visual_row, data_idx, cfg, cat_name)

    def _run_create_page(self, entry, visual_row, data_idx, cfg, cat_name):
        self._active_create_pages += 1
        grid_index = self._create_page_counter
        self._create_page_counter = grid_index + 1
        thread = QThread()
        chrome_cfg = self._chrome_config()
        worker_cfg = dict(cfg)
        worker_cfg.update(chrome_cfg)
        worker = CreatePageWorker(
            entry, worker_cfg,
            visual_row=visual_row,
            chrome_config=chrome_cfg,
            monitor_index=self._chrome_monitor(),
            grid_index=grid_index,
            used_names=self._create_page_batch_used,
            name_counters=self._create_page_batch_counters,
            account_index=data_idx,
            cat_name=cat_name,
        )
        self._attach_run_log(worker, WORKER_STATUS_TAGS["create_page"])
        cp_title = str(entry.get("Name", "") or "").strip() or str(entry.get("UID", "") or "").strip() or "Account"
        self._wire_chrome_manager(
            worker, f"createpage:{cat_name}:{data_idx}:{grid_index}", cp_title, "CREATE PAGE",
        )
        worker.moveToThread(thread)
        self._workers.append((worker, thread))
        worker.finished.connect(thread.quit)
        uid = str(entry.get("UID", "") or "").strip()
        worker.progress.connect(
            lambda msg, row, u=uid: self._on_create_page_progress(msg, row, u),
            Qt.ConnectionType.QueuedConnection,
        )
        worker.status.connect(
            lambda row, st, det="", u=uid: self._on_create_page_status(row, st, det, u),
            Qt.ConnectionType.QueuedConnection,
        )
        worker.page_created.connect(self._on_create_page_created, Qt.ConnectionType.QueuedConnection)
        worker.error.connect(self._on_create_page_error, Qt.ConnectionType.QueuedConnection)
        thread.started.connect(worker.run)
        thread.finished.connect(
            lambda w=worker, t=thread: self._cleanup_create_page_thread(w, t),
            Qt.ConnectionType.QueuedConnection,
        )
        thread.start()

    def _on_create_page_progress(self, msg, visual_row, uid=""):
        try:
            row = int(visual_row)
        except (TypeError, ValueError):
            row = None
        self._set_worker_status(
            WORKER_STATUS_TAGS["create_page"], msg,
            uid=uid, fallback_row=row,
        )

    def _on_create_page_status(self, visual_row, status_text, reason="", uid=""):
        try:
            row = int(visual_row)
        except (TypeError, ValueError):
            row = None
        status_text = self._strip_worker_status_tag(status_text)
        reason = str(reason or "").strip()
        color = self._waiting_color()
        if status_text in ("Failed", "Die"):
            color = self._status_color("Die")
        elif status_text in ("Live", "Completed"):
            color = self._status_color("Live")

        if status_text == "Failed" and reason:
            message = f"Failed: {reason}"
            reason = ""
        elif status_text in ("Live", "Completed", "Stopped", "Dry Run") and reason:
            message = f"{status_text} - {reason}"
            reason = ""
        else:
            message = reason or status_text or "Waiting..."
        self._set_worker_status(
            WORKER_STATUS_TAGS["create_page"], message,
            uid=uid, color=color, reason=reason, fallback_row=row,
        )

    def _on_create_page_error(self, msg):
        print(f"[Auto Create Page] {msg}")

    def _on_create_page_created(self, record, cat_name="", data_idx=None):
        if not isinstance(record, dict):
            return
        record = dict(record)
        rec_cat = str(record.pop("cat_name", "") or "").strip()
        rec_idx = record.pop("account_index", None)
        if isinstance(cat_name, int) and not isinstance(cat_name, bool) and data_idx is None:
            data_idx = cat_name
            cat_name = ""
        if data_idx is None and isinstance(rec_idx, int) and not isinstance(rec_idx, bool):
            data_idx = rec_idx
        cat_name = str(cat_name or rec_cat or self.current_cat)
        if cat_name not in self.categories:
            return
        if str(record.get("status") or "") == "Dry Run":
            return

        data = self.categories[cat_name]
        category_pages = data.setdefault("pages", [])
        try:
            data["page_no"] = max(1, int(data.get("page_no", len(category_pages) + 1) or 1))
        except (TypeError, ValueError):
            data["page_no"] = len(category_pages) + 1

        pid = str(record.get("page_id") or record.get("PID") or "").strip()
        page_name = str(record.get("page_name") or record.get("Page Name") or "").strip()
        uid = str(record.get("uid") or "").strip()
        admin_name = str(record.get("admin_name") or "").strip()
        admin_label = str(record.get("facebook (admin)") or "").strip()
        if not admin_label:
            if admin_name and uid:
                admin_label = f"{admin_name} ({uid})"
            else:
                admin_label = admin_name or uid

        page_norm = page_name.casefold()
        admin_norm = admin_label.casefold()
        existing = None
        for r in category_pages:
            if not isinstance(r, dict):
                continue
            row_pid = str(r.get("PID") or r.get("page_id") or "").strip()
            row_name = str(r.get("Page Name") or r.get("page_name") or "").strip().casefold()
            row_admin = str(r.get("facebook (admin)", "") or "").strip().casefold()
            if pid and row_pid and pid == row_pid:
                existing = r
                break
            if pid and row_pid:
                continue
            if page_norm and row_name == page_norm and (
                (admin_norm and (admin_norm in row_admin or (row_admin and row_admin in admin_norm)))
                or (uid and uid in row_admin)
                or (not row_admin and bool(admin_norm))
            ):
                existing = r
                break

        if existing is None:
            row = {page_store_key(k): "" for k in TABLE_KEYS_PAGE}
            row["#"] = str(data.get("page_no") or len(category_pages) + 1)
            for k in TABLE_KEYS_PAGE:
                val = page_field_value(record, k)
                if val:
                    row[page_store_key(k)] = val
            row["facebook (admin)"] = admin_label
            row["PID"] = pid
            row["Page Name"] = page_name
            row["note"] = record.get("note") or record.get("category") or ""
            row["last avtivity"] = record.get("last avtivity") or time.strftime("%Y-%m-%d %H:%M")
            row["description"] = record.get("description") or record.get("bio") or "Page created"
            category_pages.append(row)
            data["page_no"] = int(data.get("page_no", len(category_pages))) + 1
            target_row = row
        else:
            target_row = existing
            if pid and (not str(target_row.get("PID", "") or "").strip() or str(target_row.get("PID", "") or "").strip() == pid):
                target_row["PID"] = pid
            if page_name and not str(target_row.get("Page Name", "") or "").strip():
                target_row["Page Name"] = page_name
            if admin_label and not str(target_row.get("facebook (admin)", "") or "").strip():
                target_row["facebook (admin)"] = admin_label

        for k in ("uid", "admin_name", "page_id", "page_name", "category", "bio", "date_create", "status", "user_agent"):
            val = record.get(k, target_row.get(k, ""))
            if k == "page_id" and pid:
                val = pid
            if k == "page_name" and page_name:
                val = page_name
            if val is not None:
                target_row[k] = val
        if not target_row.get("date_create"):
            target_row["date_create"] = time.strftime("%Y-%m-%d %H:%M:%S")
        target_row.setdefault("status", "Live")

        accounts = data.get("accounts", [])
        acc = None
        acc_index = -1
        if uid:
            for i, a in enumerate(accounts):
                if isinstance(a, dict) and str(a.get("UID", "") or "").strip() == uid:
                    acc = a
                    acc_index = i
                    break
        if acc is None and isinstance(data_idx, int) and not isinstance(data_idx, bool) and 0 <= data_idx < len(accounts) and isinstance(accounts[data_idx], dict):
            acc = accounts[data_idx]
            acc_index = data_idx
        if acc is None and admin_name:
            for i, a in enumerate(accounts):
                if isinstance(a, dict) and str(a.get("Name", "") or "").strip().casefold() == admin_name.casefold():
                    acc = a
                    acc_index = i
                    break

        if acc is not None:
            count = 0
            admin_name_norm = admin_name.casefold()
            for r in category_pages:
                if not isinstance(r, dict):
                    continue
                ra = str(r.get("facebook (admin)", "") or "").strip()
                ra_norm = ra.casefold()
                if uid and (f"({uid})" in ra or uid == ra):
                    count += 1
                elif admin_name_norm and (admin_name_norm == ra_norm or admin_norm == ra_norm):
                    count += 1
            prev_page = str(acc.get("Page", "") or "").strip()
            prev_n = int(prev_page) if prev_page.isdigit() else 0
            new_count = str(max(count, prev_n + 1)) if prev_n else str(max(1, count))
            acc["Page"] = new_count
            if "page" in acc:
                acc["page"] = new_count

            if cat_name == self.current_cat:
                for r in range(self.table.rowCount()):
                    uitem = self.table.item(r, UID_COL)
                    c0 = self.table.item(r, 0)
                    role = c0.data(Qt.ItemDataRole.UserRole) if c0 else None
                    if (uid and uitem is not None and uitem.text().strip() == uid) or (
                        isinstance(role, int) and not isinstance(role, bool) and role == acc_index
                    ):
                        self._set_cell_by_key(r, "Page", new_count)
                        break

        self.save_category(cat_name)
        if cat_name == self.current_cat:
            self.refresh_page_table()
        append_run_log(
            WORKER_STATUS_TAGS["create_page"],
            f"Page saved: {record.get('Page Name') or record.get('page_name') or '?'} "
            f"(PID {record.get('PID') or record.get('page_id') or '?'}) "
            f"admin={record.get('facebook (admin)') or '-'}",
        )
        self._create_page_batch_had_success = True
        self._create_page_batch_cat = cat_name

    def _on_stop_create_page(self):
        self._create_page_queue.clear()
        for w, _t in list(self._workers):
            if isinstance(w, CreatePageWorker):
                w.stop()
        if self._active_create_pages == 0 and not (
            self._post_reel_queue or self._active_post_reels
            or self._post_image_queue or self._active_post_images
            or self._check_page_queue or self._active_check_pages
            or self._active_accounts_running or self._active_account_queue
        ):
            self._stop_working_timer()
            self.stop_btn.setEnabled(False)
            self._update_start_enabled()

    def _cleanup_create_page_thread(self, worker, thread):
        self._active_create_pages = max(0, self._active_create_pages - 1)
        thread.deleteLater()
        worker.deleteLater()
        self._workers[:] = [(w, t) for w, t in self._workers if w is not worker]
        if self._create_page_queue and self.stop_btn.isEnabled():
            self._process_create_page_queue()
        elif self._active_create_pages == 0 and not self._create_page_queue:
            other_busy = bool(
                self._post_reel_queue or self._active_post_reels
                or self._post_image_queue or self._active_post_images
                or self._check_page_queue or self._active_check_pages
                or self._active_accounts_running or self._active_account_queue
            )
            if not other_busy:
                self._stop_working_timer()
                self.stop_btn.setEnabled(False)
                self._update_start_enabled()
            cat_name = getattr(self, "_create_page_batch_cat", "") or self.current_cat
            if cat_name in self.categories:
                self.save_category(cat_name)
            if cat_name == self.current_cat:
                self.refresh_table()
                self.refresh_page_table()
                if getattr(self, "_create_page_batch_had_success", False):
                    self._switch_view("pages")

    def on_auto_login(self):
        from system.logic.auto_login import AutoLoginDialog
        dialog = AutoLoginDialog(
            self,
            self._auto_login_use_mail,
            self._auto_login_use_uid,
            self._auto_login_no_2fa,
        )
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._auto_login_use_mail = dialog.use_mail
            self._auto_login_use_uid = dialog.use_uid
            self._auto_login_no_2fa = dialog.no_2fa
            self._save_config()

    def on_create_account(self):
        dialog = CreateAccountDialog(
            self,
            self._create_acc_num_browsers,
            self._create_acc_num_loops,
            self._create_acc_language,
            self._create_acc_password_mode,
            self._create_acc_manual_password,
            self._create_acc_browser_mode,
            self._create_acc_registration_mode,
            self._create_acc_country,
            self._create_acc_fix_phone,
            self._create_acc_custom_prefix,
            self._create_acc_random_digits,
            self._create_acc_email_domains,
        )
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._create_acc_num_browsers = dialog.num_browsers
            self._create_acc_num_loops = dialog.num_loops
            self._create_acc_language = dialog.language
            self._create_acc_password_mode = dialog.password_mode
            self._create_acc_manual_password = dialog.manual_password
            self._create_acc_browser_mode = dialog.browser_mode
            self._create_acc_registration_mode = dialog.registration_mode
            self._create_acc_country = dialog.country
            self._create_acc_fix_phone = dialog.fix_phone
            self._create_acc_custom_prefix = dialog.custom_prefix
            self._create_acc_random_digits = dialog.random_digits
            self._create_acc_email_domains = dialog.email_domains
            self._save_config()

    def on_active_account(self):
        active_cfg = dict(self._active_account_config)
        # Pre-fill the Profile & Cover folders from Setup Info settings when empty.
        if not str(active_cfg.get("profile_folder") or "").strip():
            active_cfg["profile_folder"] = self._setup_profile_folder
        if not str(active_cfg.get("cover_folder") or "").strip():
            active_cfg["cover_folder"] = self._setup_cover_folder
        dialog = ActiveAccountDialog(
            self,
            active_cfg,
            self._chrome_monitor(),
        )
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._active_account_config = dialog.config
            self._chrome_options.update({
                "monitor_index": dialog.monitor_index,
                "grid_columns": dialog.config.get("grid_columns", 4),
                "scale_factor": dialog.config.get("scale_factor", "0.7"),
            })
            self._selected_monitor = dialog.monitor_index
            self._save_config()

    def _on_start_active_account(self):
        if self.current_cat not in self.categories:
            return
        accounts = self.categories[self.current_cat]["accounts"]
        selected = self.table.selectedIndexes()
        rows = sorted({idx.row() for idx in selected})
        if not rows:
            QMessageBox.warning(self, "Warning", "Select an account first.")
            return

        for row in rows:
            idx_item = self.table.item(row, 0)
            data_idx = idx_item.data(Qt.ItemDataRole.UserRole) if idx_item else row
            if not isinstance(data_idx, int) or data_idx >= len(accounts):
                continue
            entry = accounts[data_idx]
            uid = entry.get("UID", "").strip()
            if not uid:
                continue
            self._active_account_queue.append((entry, row))

        if not self._active_account_queue:
            QMessageBox.warning(self, "Warning", "No valid accounts with UID selected.")
            return

        for entry, row in self._active_account_queue:
            self._set_row_status(row, "Waiting...", self._waiting_color())
        QApplication.processEvents()

        self._active_account_counter = 0
        self.start_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self._start_working_timer()
        self._process_active_account_queue()

    def _process_active_account_queue(self):
        while self._active_account_queue and self._active_accounts_running < self._thread_count:
            entry, row = self._active_account_queue.pop(0)
            self._run_active_account(entry, row)

    def _run_active_account(self, entry, row):
        self._show_chrome_manager()
        self._active_accounts_running += 1
        grid_index = getattr(self, "_active_account_counter", 0)
        self._active_account_counter = grid_index + 1
        thread = QThread()
        active_config = dict(self._active_account_config)
        active_config.update(self._chrome_config())
        worker = ActiveAccountWorker(
            entry, row, active_config,
            self._chrome_monitor(), grid_index,
        )
        uid = str(entry.get("UID", "") or "").strip()
        active_owner = f"active:{uid or row}:{grid_index}"
        try:
            worker._chrome_owner = active_owner
            worker._chrome_title = str(entry.get("Name", "") or "").strip() or uid or "Account"
            worker._chrome_status = "ACTIVE ACCOUNT"
        except Exception:
            pass
        worker.driver_ready.connect(self._on_worker_driver_ready, Qt.ConnectionType.QueuedConnection)
        self._attach_run_log(worker, WORKER_STATUS_TAGS["active"])
        worker.moveToThread(thread)
        self._workers.append((worker, thread))
        worker.finished.connect(thread.quit)
        worker.error.connect(self._on_active_account_error)
        worker.progress.connect(
            lambda msg, row, u=str(entry.get("UID", "") or "").strip(), o=active_owner: self._on_active_account_progress(msg, row, u, o)
        )
        worker.step_done.connect(self._on_setup_info_step_done)
        thread.started.connect(worker.run)
        thread.finished.connect(lambda w=worker, t=thread: self._cleanup_active_account_thread(w, t))
        thread.start()

    def _on_active_account_error(self, msg):
        if self._active_accounts_running > 0:
            QMessageBox.critical(self, "Active Account Error", msg)

    def _on_active_account_progress(self, msg, visual_row, uid="", owner=""):
        QTimer.singleShot(0, lambda m=msg, r=visual_row, u=uid, o=owner: self._handle_active_account_progress(m, r, u, o))

    def _handle_active_account_progress(self, msg, visual_row, uid="", owner=""):
        canonical = self._strip_worker_status_tag(msg)
        if owner:
            self._update_chrome_slot(owner, canonical or msg)
        if canonical == "Completed":
            color = self._status_color("Live")
        elif canonical.startswith("Error"):
            color = self._status_color("Die")
        else:
            color = self._waiting_color()
        self._set_worker_status(
            WORKER_STATUS_TAGS["active"], msg,
            uid=uid, color=color, fallback_row=visual_row,
        )

    def _on_stop_active_account(self):
        self._active_account_queue.clear()
        for w, t in self._workers:
            if isinstance(w, ActiveAccountWorker):
                w.stop()

    def _cleanup_active_account_thread(self, worker, thread):
        self._active_accounts_running -= 1
        self._remove_chrome_slot(getattr(worker, "_chrome_owner", ""), restore=True)
        thread.deleteLater()
        worker.deleteLater()
        self._workers[:] = [(w, t) for w, t in self._workers if w is not worker]
        if self.current_cat in self.categories:
            self.save_category(self.current_cat)
            self.refresh_table()
        if self._active_account_queue:
            self._process_active_account_queue()
        elif self._active_accounts_running == 0:
            self._stop_working_timer()
            self.stop_btn.setEnabled(False)
            self._update_start_enabled()

    def _on_start_auto_login(self):
        if self.current_cat not in self.categories:
            return
        accounts = self.categories[self.current_cat]["accounts"]
        selected = self.table.selectedIndexes()
        rows = sorted({idx.row() for idx in selected})
        if not rows:
            QMessageBox.warning(self, "Warning", "Select an account first.")
            return

        for row in rows:
            idx_item = self.table.item(row, 0)
            data_idx = idx_item.data(Qt.ItemDataRole.UserRole) if idx_item else row
            if not isinstance(data_idx, int) or data_idx >= len(accounts):
                continue
            entry = accounts[data_idx]
            uid = entry.get("UID", "").strip()
            password = entry.get("Password", "").strip()
            if not uid and not entry.get("Mail", "").strip():
                continue
            if not password:
                continue
            self._auto_login_queue.append((entry, row))

        if not self._auto_login_queue:
            QMessageBox.warning(self, "Warning", "No valid accounts with UID/Mail and Password selected.")
            return

        for entry, row in self._auto_login_queue:
            self._set_row_status(row, "Waiting...", self._waiting_color())
        QApplication.processEvents()

        self._auto_login_counter = 0
        self.start_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self._start_working_timer()
        self._process_auto_login_queue()

    def _process_auto_login_queue(self):
        while self._auto_login_queue and self._active_auto_logins < self._thread_count:
            entry, row = self._auto_login_queue.pop(0)
            self._run_auto_login(entry, row)

    def _run_auto_login(self, entry, row):
        self._active_auto_logins += 1
        grid_index = getattr(self, "_auto_login_counter", 0)
        self._auto_login_counter = grid_index + 1
        thread = QThread()
        worker = AutoLoginWorker(
            entry, row, self._chrome_monitor(),
            chrome_config=self._chrome_config(), grid_index=grid_index,
            use_mail=self._auto_login_use_mail,
            use_uid=self._auto_login_use_uid,
            no_2fa=self._auto_login_no_2fa,
        )
        self._attach_run_log(worker, WORKER_STATUS_TAGS["login"])
        login_uid = str(entry.get("UID", "") or "").strip()
        self._wire_chrome_manager(
            worker, f"login:{login_uid or row}:{grid_index}",
            str(entry.get("Name", "") or "").strip() or login_uid or "Account",
            "AUTO LOGIN",
        )
        worker.moveToThread(thread)
        self._workers.append((worker, thread))
        worker.finished.connect(thread.quit)
        worker.error.connect(self._on_auto_login_error)
        worker.progress.connect(
            lambda msg, row, u=str(entry.get("UID", "") or "").strip(): self._on_auto_login_progress(msg, row, u)
        )
        worker.step_done.connect(self._on_setup_info_step_done)
        thread.started.connect(worker.run)
        thread.finished.connect(lambda w=worker, t=thread: self._cleanup_auto_login_thread(w, t))
        thread.start()

    def _on_auto_login_error(self, msg):
        if self._active_auto_logins > 0:
            QMessageBox.critical(self, "Auto Login Error", msg)

    def _on_auto_login_progress(self, msg, visual_row, uid=""):
        QTimer.singleShot(0, lambda m=msg, r=visual_row, u=uid: self._handle_auto_login_progress(m, r, u))

    def _handle_auto_login_progress(self, msg, visual_row, uid=""):
        canonical = self._strip_worker_status_tag(msg)
        if canonical in ("Live", "Login Done"):
            color = self._status_color("Live")
        elif canonical.startswith("Error") or canonical == "Login Fail":
            color = self._status_color("Die")
        else:
            color = self._waiting_color()
        self._set_worker_status(
            WORKER_STATUS_TAGS["login"], msg,
            uid=uid, color=color, fallback_row=visual_row,
        )

    def _on_stop_auto_login(self):
        self._auto_login_queue.clear()
        for w, t in self._workers:
            if isinstance(w, AutoLoginWorker):
                w.stop()

    def _cleanup_auto_login_thread(self, worker, thread):
        self._active_auto_logins -= 1
        thread.deleteLater()
        worker.deleteLater()
        self._workers[:] = [(w, t) for w, t in self._workers if w is not worker]
        if self.current_cat in self.categories:
            self.save_category(self.current_cat)
            self.refresh_table()
        if self._auto_login_queue:
            self._process_auto_login_queue()
        elif self._active_auto_logins == 0:
            self._stop_working_timer()
            self.stop_btn.setEnabled(False)
            self._update_start_enabled()

    def _unlock_282_worker_config(self):
        return {
            "unlock_282_api_key": str(self._unlock_282_api_key or "").strip(),
            "unlock_282_ua_url": (
                str(self._unlock_282_ua_url or DEFAULT_UNLOCK_282_UA_URL).strip()
                or DEFAULT_UNLOCK_282_UA_URL
            ),
            "unlock_282_timeout": int(self._unlock_282_timeout or 120),
            "unlock_282_retries": int(self._unlock_282_retries or 3),
            "unlock_282_upload_image": str(self._unlock_282_upload_image or "").strip(),
            "unlock_282_random_image": bool(self._unlock_282_random_image),
            "unlock_282_delete_used": bool(self._unlock_282_delete_used),
        }

    def on_unlock_282(self, rows=None, data_indices=None, cat_name=None):
        if isinstance(rows, bool):
            rows = None
        cat_name = str(cat_name or self.current_cat or "")
        if cat_name not in self.categories:
            return False
        if rows is None and data_indices is None:
            rows = {idx.row() for idx in self.table.selectedIndexes()}
        if not str(self._unlock_282_api_key or "").strip():
            QMessageBox.warning(
                self, "Unlock 282",
                "Please set the YSH Captcha API Key in Unlock 282 Settings.",
            )
            self.on_unlock_282_settings()
            if not str(self._unlock_282_api_key or "").strip():
                return False
        return self.start_unlock_282(
            data_indices=data_indices, cat_name=cat_name, rows=rows,
        )

    def on_unlock_282_settings(self):
        dialog = Unlock282SettingsDialog(self, config=self._unlock_282_worker_config())
        return dialog.exec() == QDialog.DialogCode.Accepted

    def _on_start_unlock_282(self, data_indices=None, cat_name=None):
        return self.start_unlock_282(data_indices=data_indices, cat_name=cat_name)

    def start_unlock_282(self, data_indices=None, cat_name=None, visual_rows=None, rows=None):
        cat_name = str(cat_name or self.current_cat or "")
        if cat_name not in self.categories:
            return False
        accounts = self.categories[cat_name].get("accounts", [])
        if not accounts:
            return False

        visual_map = {}
        if data_indices is None:
            if rows is None:
                rows = sorted({idx.row() for idx in self.table.selectedIndexes()})
            cleaned = []
            for r in sorted(set(rows or [])):
                if not isinstance(r, int) or isinstance(r, bool):
                    continue
                item = self.table.item(r, 0) if 0 <= r < self.table.rowCount() else None
                role = item.data(Qt.ItemDataRole.UserRole) if item else None
                d = role if isinstance(role, int) and not isinstance(role, bool) else r
                if 0 <= d < len(accounts) and d not in cleaned:
                    cleaned.append(d)
                    visual_map[d] = r
            data_indices = cleaned
        else:
            cleaned = []
            for d in data_indices or []:
                if isinstance(d, int) and not isinstance(d, bool) and 0 <= d < len(accounts) and d not in cleaned:
                    cleaned.append(d)
            data_indices = cleaned

        if isinstance(visual_rows, dict):
            visual_map.update(visual_rows)
        elif isinstance(visual_rows, (list, tuple)):
            for d, vr in zip(data_indices, visual_rows):
                visual_map[d] = vr

        added = 0
        for d in data_indices:
            key = (cat_name, d)
            if key in self._unlock_282_queued:
                continue
            vr = -1
            if cat_name == self.current_cat:
                vr = self._visual_row_for_account_index(d, -1)
                if vr < 0:
                    fallback = visual_map.get(d, d)
                    if isinstance(fallback, int) and 0 <= fallback < self.table.rowCount():
                        c0 = self.table.item(fallback, 0)
                        role = c0.data(Qt.ItemDataRole.UserRole) if c0 else None
                        if role == d:
                            vr = fallback
            entry = accounts[d]
            self._unlock_282_queue.append((entry, d, vr, cat_name))
            self._unlock_282_queued.add(key)
            self._unlock_282_batch_cats.add(cat_name)
            if vr >= 0 and cat_name == self.current_cat:
                self._set_row_status(vr, "Waiting...", self._waiting_color())
            added += 1

        if not added:
            return False

        self.start_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self._start_working_timer()
        self._process_unlock_282_queue()
        return True

    def _process_unlock_282_queue(self):
        limit = max(1, int(getattr(self, "_thread_count", 1) or 1))
        while self._unlock_282_queue and self._active_unlock_282 < limit:
            entry, data_idx, visual_row, cat_name = self._unlock_282_queue.pop(0)
            self._unlock_282_queued.discard((cat_name, data_idx))
            self._run_unlock_282(entry, data_idx, visual_row, cat_name)

    def _run_unlock_282(self, entry, data_idx, visual_row, cat_name=None):
        cat_name = cat_name or self.current_cat
        self._active_unlock_282 += 1
        grid_index = self._unlock_282_counter
        self._unlock_282_counter = grid_index + 1
        thread = QThread()
        worker_cfg = self._unlock_282_worker_config()
        worker = Unlock282Worker(
            entry,
            visual_row,
            config=worker_cfg,
            monitor_index=self._chrome_monitor(),
            chrome_config=self._chrome_config(),
            grid_index=grid_index,
            cat_name=cat_name,
            data_indices=[data_idx],
            visual_rows=[visual_row],
        )
        self._attach_run_log(worker, WORKER_STATUS_TAGS["unlock_282"])
        worker.moveToThread(thread)
        self._workers.append((worker, thread))
        self._unlock_282_workers.append(worker)
        self._unlock_282_batch_cats.add(cat_name)

        uid = str(entry.get("UID", "") or "").strip()
        self._wire_chrome_manager(
            worker, f"unlock:{cat_name}:{data_idx}:{grid_index}",
            str(entry.get("Name", "") or "").strip() or uid or "Account",
            "UNLOCK 282",
        )
        worker.finished.connect(thread.quit)
        if hasattr(worker, "progress"):
            worker.progress.connect(
                lambda msg, vrow, u=uid: self._on_unlock_282_progress(msg, vrow, u),
                Qt.ConnectionType.QueuedConnection,
            )
        if hasattr(worker, "status"):
            worker.status.connect(
                lambda vrow, st, det="", c=cat_name, u=uid: self._on_unlock_282_status(vrow, st, det, c, u),
                Qt.ConnectionType.QueuedConnection,
            )
        if hasattr(worker, "status_updated"):
            worker.status_updated.connect(
                lambda d, st, det="", c=cat_name: self._on_unlock_282_status_updated(d, st, det, c),
                Qt.ConnectionType.QueuedConnection,
            )
        if hasattr(worker, "account_unlocked"):
            worker.account_unlocked.connect(
                self._on_unlock_282_account_unlocked, Qt.ConnectionType.QueuedConnection,
            )
        if hasattr(worker, "error"):
            worker.error.connect(self._on_unlock_282_error, Qt.ConnectionType.QueuedConnection)
        thread.started.connect(worker.run)
        thread.finished.connect(
            lambda w=worker, t=thread, c=cat_name: self._cleanup_unlock_282_thread(w, t, c),
            Qt.ConnectionType.QueuedConnection,
        )
        thread.start()

    def _on_unlock_282_error(self, msg):
        print(f"[Unlock 282] {str(msg or '')[:300]}")

    def _on_unlock_282_progress(self, msg, visual_row, uid=""):
        try:
            row = int(visual_row)
        except (TypeError, ValueError):
            row = None
        self._set_worker_status(
            WORKER_STATUS_TAGS["unlock_282"], msg,
            uid=uid, fallback_row=row,
        )

    def _on_unlock_282_status(self, visual_row, status_text, reason="", cat_name=None, uid=""):
        if cat_name is not None and cat_name != self.current_cat:
            return
        try:
            row = int(visual_row)
        except (TypeError, ValueError):
            row = None
        canonical = self._strip_worker_status_tag(status_text)
        reason = str(reason or "").strip()
        if not canonical:
            return
        if canonical == "Live":
            color = self._status_color("Live")
        elif canonical in UNLOCK_282_TERMINAL_STATUSES or canonical.startswith("Error"):
            color = self._waiting_color() if canonical == "Stopped" else self._status_color("Die")
        else:
            color = self._waiting_color()
        self._set_worker_status(
            WORKER_STATUS_TAGS["unlock_282"], canonical,
            uid=uid, color=color, reason=reason, fallback_row=row,
        )

    def _on_unlock_282_status_updated(self, data_idx, status_text, detail="", cat_name=None):
        status_text = str(status_text or "").strip()
        detail = str(detail or "").strip()
        if not status_text:
            return
        cat_name = cat_name or self.current_cat
        if cat_name not in self.categories:
            return
        accounts = self.categories[cat_name].get("accounts", [])
        if isinstance(data_idx, bool):
            return
        try:
            idx_int = int(data_idx)
        except (TypeError, ValueError):
            return
        if not (0 <= idx_int < len(accounts)):
            return
        entry = accounts[idx_int]
        if not isinstance(entry, dict):
            return
        is_terminal = status_text in UNLOCK_282_TERMINAL_STATUSES or status_text.startswith("Error")
        if is_terminal:
            if status_text != "Stopped":
                entry["Status"] = status_text
            entry["Reason"] = detail
            self.save_category(cat_name)

        if cat_name == self.current_cat:
            row = self._visual_row_for_account_index(idx_int, -1)
            if status_text == "Live":
                color = self._status_color("Live")
            elif not is_terminal or status_text == "Stopped":
                color = self._waiting_color()
            else:
                color = self._status_color("Die")
            self._set_worker_status(
                WORKER_STATUS_TAGS["unlock_282"], status_text,
                uid=str(entry.get("UID", "") or "").strip(),
                color=color, reason=detail, fallback_row=row,
            )
        if is_terminal:
            self.update_footer()

    def _on_unlock_282_account_unlocked(self, payload):
        if not isinstance(payload, dict):
            return
        cat_name = str(payload.get("cat_name") or self.current_cat or "")
        if cat_name not in self.categories:
            return
        accounts = self.categories[cat_name].get("accounts", [])
        data_idx = payload.get("data_idx")
        try:
            idx_int = -1 if isinstance(data_idx, bool) else int(data_idx)
        except (TypeError, ValueError):
            idx_int = -1
        if not (0 <= idx_int < len(accounts)):
            uid = str(payload.get("uid") or "").strip()
            if uid:
                for i, a in enumerate(accounts):
                    if isinstance(a, dict) and str(a.get("UID") or "").strip() == uid:
                        idx_int = i
                        break
        if not (0 <= idx_int < len(accounts)) or not isinstance(accounts[idx_int], dict):
            return

        entry = accounts[idx_int]
        note = str(payload.get("note") or "282 Unlocked")
        cookie = str(payload.get("cookie") or "")
        entry["Status"] = "Live"
        entry["Reason"] = note
        if cookie:
            entry["Cookie"] = cookie
        self.save_category(cat_name)

        if cat_name == self.current_cat:
            row = self._set_worker_status(
                WORKER_STATUS_TAGS["unlock_282"], "Live",
                uid=str(entry.get("UID", "") or "").strip(),
                color=self._status_color("Live"), reason=note,
                fallback_row=self._visual_row_for_account_index(idx_int, -1),
            )
            if row >= 0 and cookie:
                self._set_cell_by_key(row, "Cookie", cookie)
            self.update_footer()

    def _header_task_states(self):
        return {
            "verify": self.verify_cb.isChecked(),
            "setup": self.setup_cb.isChecked(),
            "login": self.auto_login_cb.isChecked(),
            "unlock": self.unlock_282_cb.isChecked(),
            "create_acc": self.create_acc_cb.isChecked(),
            "active": self.active_acc_cb.isChecked(),
            "post_reel": self.post_reel_cb.isChecked(),
            "create_page": self.create_page_cb.isChecked(),
        }

    def on_batch_run(self):
        if getattr(self, "_view_mode", "accounts") == "pages":
            return
        dialog = BatchRunDialog(
            self, self._batch_run_config, self._header_task_states(),
            on_open_settings=self._open_batch_task_settings,
        )
        self._batch_popup_open = True
        self._update_tab_indicator()
        try:
            result = dialog.exec()
        finally:
            self._batch_popup_open = False
            self._update_tab_indicator()
        if result != QDialog.DialogCode.Accepted:
            return
        self._batch_run_config = {
            "steps": list(dialog.steps),
            "order": list(getattr(dialog, "task_order", dialog.steps)),
            "on_error": dialog.on_error,
            "delay": int(dialog.delay),
            "reuse_settings": bool(dialog.reuse_settings),
        }
        self._save_config()
        self._update_start_enabled()

    def _open_batch_task_settings(self, key, parent_dialog=None):
        """Open the same settings popup the header task button opens.

        Runs modally on top of Batch Run Setup and returns to it afterwards; every
        handler saves into the shared config attributes that ``_batch_task_configs``
        reads when the batch run starts, so changes are reused immediately.
        """
        handlers = {
            "verify": self.on_verify_novery,
            "setup": self.on_setup_info,
            "login": self.on_auto_login,
            "unlock": self.on_unlock_282_settings,
            "create_acc": self.on_create_account,
            "active": self.on_active_account,
            "create_page": self.on_create_page,
        }
        try:
            if key == "post_reel":
                self._open_batch_post_reel_settings(parent_dialog)
            else:
                handler = handlers.get(key)
                if handler is not None:
                    handler()
        finally:
            if parent_dialog is not None:
                try:
                    parent_dialog.raise_()
                    parent_dialog.activateWindow()
                except Exception:
                    pass

    def _open_batch_post_reel_settings(self, parent_dialog=None):
        if self.current_cat not in self.categories:
            return False
        pages = self.categories[self.current_cat].get("pages") or []
        if not pages:
            QMessageBox.information(
                parent_dialog or self, "Post Reel",
                "No pages in this category. Create a page before setting Post Reel.",
            )
            return False
        return self._open_post_reel_dialog()

    def _batch_steps_selected(self):
        steps = self._batch_run_config.get("steps") if isinstance(self._batch_run_config, dict) else None
        if not isinstance(steps, list):
            return []
        return [s for s in steps if s in BATCH_TASK_ORDER]

    def _selected_account_rows(self):
        out = []
        if self.current_cat not in self.categories:
            return out
        accounts = self.categories[self.current_cat].get("accounts", [])
        rows = sorted({idx.row() for idx in self.table.selectedIndexes()})
        for r in rows:
            item = self.table.item(r, 0)
            role = item.data(Qt.ItemDataRole.UserRole) if item else None
            data_idx = role if isinstance(role, int) and not isinstance(role, bool) else r
            if not isinstance(data_idx, int) or not (0 <= data_idx < len(accounts)):
                continue
            if any(d == data_idx for _r, d in out):
                continue
            out.append((r, data_idx))
        return out

    def _start_batch(self, steps):
        steps = [s for s in (steps or []) if s in BATCH_TASK_ORDER]
        if not steps:
            QMessageBox.warning(self, "Batch Run", "Select at least one task.")
            return
        if self.current_cat not in self.categories:
            return
        picked = self._selected_account_rows()
        if not picked:
            QMessageBox.warning(self, "Batch Run", "Select account(s) in the table first.")
            return
        accounts = self.categories[self.current_cat].get("accounts", [])
        grid_index = self._batch_counter
        self._batch_counter = grid_index + 1
        cfg = dict(self._batch_run_config)
        worker = BatchRunWorker(
            accounts=[accounts[d] for _r, d in picked],
            visual_rows=[r for r, _d in picked],
            data_indices=[d for _r, d in picked],
            steps=steps,
            on_error=cfg.get("on_error", "skip"),
            delay=cfg.get("delay", 3),
            reuse_settings=bool(cfg.get("reuse_settings", True)),
            task_configs=self._batch_task_configs(cfg),
            chrome_config=self._chrome_config(),
            monitor_index=self._chrome_monitor(),
            grid_index=grid_index,
            cat_name=self.current_cat,
        )
        self._attach_run_log(worker, WORKER_STATUS_TAGS["batch"])
        try:
            worker._chrome_owner = f"batch:{id(worker)}"
            worker._chrome_title = "Account"
            worker._chrome_status = "BATCH RUN"
        except Exception:
            pass
        worker.driver_ready.connect(self._on_worker_driver_ready, Qt.ConnectionType.QueuedConnection)
        thread = QThread()
        worker.moveToThread(thread)
        self._workers.append((worker, thread))
        self._batch_worker = worker
        self._active_batches += 1
        worker.finished.connect(thread.quit)
        worker.progress.connect(self._on_batch_progress, Qt.ConnectionType.QueuedConnection)
        worker.status_updated.connect(self._on_batch_status_updated, Qt.ConnectionType.QueuedConnection)
        worker.result.connect(self._on_batch_result, Qt.ConnectionType.QueuedConnection)
        worker.error.connect(self._on_batch_error, Qt.ConnectionType.QueuedConnection)
        thread.started.connect(worker.run)
        thread.finished.connect(
            lambda w=worker, t=thread: self._cleanup_batch_thread(w, t),
            Qt.ConnectionType.QueuedConnection,
        )
        self.start_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self._start_working_timer()
        thread.start()
        anim = getattr(self, "tab_anim", None)
        if anim is not None:
            anim.set_running(self.batch_btn, True)
        self._update_tab_indicator()
        self._set_worker_status(
            WORKER_STATUS_TAGS["batch"],
            f"Batch started: {' > '.join(BATCH_TASK_LABELS[s] for s in steps)} ({len(picked)} account(s))",
            fallback_row=picked[0][0],
        )

    def _batch_task_configs(self, batch_cfg=None):
        batch_cfg = batch_cfg if isinstance(batch_cfg, dict) else self._batch_run_config
        cat = self.current_cat
        post_cfg = dict(self._post_reel_configs.get(cat) or self._post_reel_configs.get("_default") or {})
        pages = []
        if cat in self.categories:
            pages = [dict(p) for p in (self.categories[cat].get("pages") or []) if isinstance(p, dict)]
        available = []
        if getattr(self, "_verify_use_angkor", True) and self._angkorphonesms_api_key:
            available.append(("angkorphonesms", self._angkorphonesms_api_key))
        if getattr(self, "_verify_use_ysh", True) and self._yshshopmails_api_key:
            available.append(("yshshopmails", self._yshshopmails_api_key))
        provider, api_key = random.choice(available) if available else ("angkorphonesms", "")
        return {
            "auto_login_use_mail": bool(getattr(self, "_auto_login_use_mail", False)),
            "auto_login_use_uid": bool(getattr(self, "_auto_login_use_uid", False)),
            "auto_login_no_2fa": bool(getattr(self, "_auto_login_no_2fa", False)),
            "verify_provider": provider,
            "verify_api_key": api_key,
            "angkorphonesms_country": self._angkorphonesms_country,
            "yshshopmails_service": self._yshshopmails_service,
            "setup_enable_2fa": bool(self._setup_enable_2fa),
            "setup_remove_old": bool(self._setup_remove_old),
            "setup_remove_phone": bool(self._setup_remove_phone),
            "setup_add_yandex": bool(self._setup_add_yandex),
            "setup_upload_profile": bool(self._setup_upload_profile),
            "setup_profile_folder": self._setup_profile_folder,
            "setup_upload_cover": bool(self._setup_upload_cover),
            "setup_cover_folder": self._setup_cover_folder,
            "yandex_username": self._yandex_username,
            "yandex_password": self._yandex_password,
            "active_account_config": dict(self._active_account_config or {}),
            "post_reel_config": post_cfg,
            "pages": pages,
            "create_page_config": dict(self._get_create_page_config(cat) or {}),
            "unlock_282_config": self._unlock_282_worker_config(),
            "create_acc_config": {
                "language": self._create_acc_language,
                "password_mode": self._create_acc_password_mode,
                "manual_password": self._create_acc_manual_password,
                "browser_mode": self._create_acc_browser_mode,
                "registration_mode": self._create_acc_registration_mode,
                "country": self._create_acc_country,
                "fix_phone": bool(self._create_acc_fix_phone),
                "custom_prefix": self._create_acc_custom_prefix,
                "random_digits": self._create_acc_random_digits,
                "email_domains": dict(self._create_acc_email_domains or {}),
                "num_loops": int(self._create_acc_num_loops or 1),
                "loop_delay": 10,
                "browser_index": 0,
                "reuse_settings": bool(batch_cfg.get("reuse_settings", True)),
            },
            "reuse_settings": bool(batch_cfg.get("reuse_settings", True)),
        }

    def _on_batch_progress(self, msg, visual_row):
        try:
            row = int(visual_row)
        except (TypeError, ValueError):
            row = None
        self._set_worker_status(WORKER_STATUS_TAGS["batch"], msg, fallback_row=row)

    def _on_batch_error(self, msg):
        print(f"[Batch Run] {str(msg or '')[:300]}")

    def _on_batch_status_updated(self, data_idx, status_text, detail=""):
        status_text = str(status_text or "").strip()
        detail = str(detail or "").strip()
        if not status_text or self.current_cat not in self.categories:
            return
        if isinstance(data_idx, bool):
            return
        try:
            idx_int = int(data_idx)
        except (TypeError, ValueError):
            return
        accounts = self.categories[self.current_cat].get("accounts", [])
        if not (0 <= idx_int < len(accounts)) or not isinstance(accounts[idx_int], dict):
            return
        store_states = {
            "Live", "Die", "Verify Fail", "Novery Account", "Still 282",
            "Photo Upload Needed", "Session Expired", "No Cookie", "Stopped", "Error",
        }
        is_terminal = status_text in store_states or status_text.startswith("Error")
        entry = accounts[idx_int]
        if is_terminal:
            if status_text != "Stopped":
                entry["Status"] = status_text
            entry["Reason"] = detail
            self.save_category(self.current_cat)
        if status_text in ("Live", "Completed"):
            color = self._status_color("Live")
        elif not is_terminal or status_text == "Stopped":
            color = self._waiting_color()
        else:
            color = self._status_color("Die")
        self._set_worker_status(
            WORKER_STATUS_TAGS["batch"], status_text,
            uid=str(entry.get("UID", "") or "").strip(),
            color=color, reason=detail,
            fallback_row=self._visual_row_for_account_index(idx_int, -1),
        )
        try:
            w = self._batch_worker
            slot_owner = getattr(w, "_chrome_owner_current", "") if w is not None else ""
            if slot_owner and status_text:
                self._update_chrome_slot(slot_owner, status_text + (f" - {detail}" if detail else ""))
        except Exception:
            pass
        if is_terminal:
            self.update_footer()

    def _on_batch_result(self, payload):
        if not isinstance(payload, dict):
            return
        kind = payload.get("type")
        if kind == "page_created":
            record = payload.get("record")
            if isinstance(record, dict):
                self._on_create_page_created(record, payload.get("cat_name") or self.current_cat)
        elif kind == "account_created":
            data = payload.get("data")
            if isinstance(data, dict):
                self._save_created_account(data)

    def _on_stop_batch(self):
        workers = []
        if isinstance(self._batch_worker, BatchRunWorker):
            workers.append(self._batch_worker)
        for w, _t in list(self._workers):
            if isinstance(w, BatchRunWorker) and w not in workers:
                workers.append(w)
        for w in workers:
            try:
                w.stop()
            except Exception:
                pass
        anim = getattr(self, "tab_anim", None)
        if anim is not None:
            anim.set_running(self.batch_btn, False)
        self._update_tab_indicator()
        if self._active_batches == 0 and not self._batch_worker and not self._other_workers_busy():
            self._stop_working_timer()
            self.stop_btn.setEnabled(False)
            self._update_start_enabled()

    def _cleanup_batch_thread(self, worker, thread):
        self._active_batches = max(0, self._active_batches - 1)
        try:
            self._remove_chrome_slot(getattr(worker, "_chrome_owner_current", ""), restore=False)
        except Exception:
            pass
        self._workers[:] = [(w, t) for w, t in self._workers if w is not worker and t is not thread]
        if self._batch_worker is worker:
            self._batch_worker = None
        try:
            thread.deleteLater()
            worker.deleteLater()
        except Exception:
            pass
        if self.current_cat in self.categories:
            self.save_category(self.current_cat)
            self.refresh_table()
            self.update_footer()
        if self._active_batches == 0:
            anim = getattr(self, "tab_anim", None)
            if anim is not None:
                anim.set_running(self.batch_btn, False)
            self._update_tab_indicator()
            self._stop_working_timer()
            self.stop_btn.setEnabled(False)
            self._update_start_enabled()

    def _other_workers_busy(self):
        return bool(
            self._browser_queue or self._active_browsers
            or self._verify_queue or self._active_verifies
            or self._setup_queue or self._active_setups
            or self._active_create_accs
            or self._active_accounts_running or self._active_account_queue
            or self._2fa_queue or self._active_2fas
            or self._auto_login_queue or self._active_auto_logins
            or self._get_page_queue or self._active_get_pages
            or self._post_reel_queue or self._active_post_reels
            or self._post_image_queue or self._active_post_images
            or self._check_page_queue or self._active_check_pages
            or self._create_page_queue or self._active_create_pages
            or self._primary_loc_queue or self._active_primary_locs
        )

    def _unlock_282_other_busy(self):
        return bool(
            self._browser_queue or self._active_browsers
            or self._verify_queue or self._active_verifies
            or self._setup_queue or self._active_setups
            or self._active_create_accs
            or self._active_accounts_running or self._active_account_queue
            or self._2fa_queue or self._active_2fas
            or self._auto_login_queue or self._active_auto_logins
            or self._get_page_queue or self._active_get_pages
            or self._post_reel_queue or self._active_post_reels
            or self._post_image_queue or self._active_post_images
            or self._check_page_queue or self._active_check_pages
            or self._create_page_queue or self._active_create_pages
        )

    def _on_stop_unlock_282(self):
        self._unlock_282_queue.clear()
        self._unlock_282_queued.clear()
        workers = list(getattr(self, "_unlock_282_workers", []))
        for w, _t in list(self._workers):
            if isinstance(w, Unlock282Worker) and w not in workers:
                workers.append(w)
        for w in workers:
            try:
                w.stop()
            except Exception:
                pass
        if self._active_unlock_282 == 0 and not self._unlock_282_queue and not self._unlock_282_other_busy():
            self._stop_working_timer()
            self.stop_btn.setEnabled(False)
            self._update_start_enabled()

    def _cleanup_unlock_282_thread(self, worker, thread, cat_name=None):
        self._active_unlock_282 = max(0, self._active_unlock_282 - 1)
        self._workers[:] = [(w, t) for w, t in self._workers if w is not worker and t is not thread]
        self._unlock_282_workers[:] = [w for w in self._unlock_282_workers if w is not worker]

        for c in list(self._unlock_282_batch_cats):
            if c in self.categories:
                self.save_category(c)

        if self._unlock_282_queue and self.stop_btn.isEnabled():
            self._process_unlock_282_queue()

        if self._active_unlock_282 == 0 and not self._unlock_282_queue:
            cats = set(self._unlock_282_batch_cats)
            if cat_name:
                cats.add(cat_name)
            self._unlock_282_batch_cats.clear()
            self._unlock_282_queued.clear()
            if not self._unlock_282_other_busy():
                self._stop_working_timer()
                self.stop_btn.setEnabled(False)
                self._update_start_enabled()
            for c in cats:
                if c in self.categories:
                    self.save_category(c)
            if self.current_cat in cats and self.current_cat in self.categories:
                self.refresh_table()

        try:
            thread.deleteLater()
            worker.deleteLater()
        except Exception:
            pass

    def _on_start_create_acc(self):
        if self.current_cat not in self.categories:
            return

        config = {
            "language": self._create_acc_language,
            "password_mode": self._create_acc_password_mode,
            "manual_password": self._create_acc_manual_password,
            "browser_mode": self._create_acc_browser_mode,
            "registration_mode": self._create_acc_registration_mode,
            "country": self._create_acc_country,
            "fix_phone": self._create_acc_fix_phone,
            "custom_prefix": self._create_acc_custom_prefix,
            "random_digits": self._create_acc_random_digits,
            "email_domains": self._create_acc_email_domains,
            "num_loops": self._create_acc_num_loops,
            "loop_delay": 10,
        }

        num_browsers = self._create_acc_num_browsers

        for browser_idx in range(num_browsers):
            cfg = dict(config)
            cfg["browser_index"] = browser_idx
            self._run_create_acc(cfg)

        self.start_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self._start_working_timer()

    def _run_create_acc(self, config):
        self._active_create_accs += 1
        thread = QThread()
        worker = RegFastWorker(config)
        self._attach_run_log(worker, WORKER_STATUS_TAGS["create_acc"])
        acc_num = 1
        try:
            acc_num = int((config or {}).get("browser_index", 0) or 0) + 1
        except (TypeError, ValueError, AttributeError):
            acc_num = 1
        self._wire_chrome_manager(
            worker, f"createacc:{id(worker)}", f"Create Account #{acc_num}", "CREATE ACCOUNT",
        )
        worker.moveToThread(thread)
        self._workers.append((worker, thread))
        worker.finished.connect(thread.quit)
        worker.error.connect(self._on_create_acc_error)
        if hasattr(worker, "draft_progress"):
            worker.draft_progress.connect(
                self._on_create_acc_draft_progress, Qt.ConnectionType.QueuedConnection
            )
        worker.account_created.connect(self._on_create_acc_account_created)
        thread.started.connect(worker.run)
        thread.finished.connect(lambda w=worker, t=thread: self._cleanup_create_acc_thread(w, t))
        thread.start()

    def _on_create_acc_error(self, msg):
        pass

    def _on_create_acc_progress(self, msg, draft_id=""):
        did = draft_id or getattr(self, "_create_acc_last_draft_id", "")
        if did:
            self._set_worker_status(WORKER_STATUS_TAGS["create_acc"], msg, draft_id=did)

    def _on_create_acc_draft_progress(self, draft_id, msg):
        if draft_id:
            self._create_acc_last_draft_id = draft_id
            if self._find_draft_row(draft_id) < 0 and self.current_cat in self.categories:
                self._upsert_draft_row(
                    draft_id,
                    {"Status": self._format_worker_status(WORKER_STATUS_TAGS["create_acc"], msg)},
                )
        self._on_create_acc_progress(msg, draft_id)

    def _on_create_acc_account_created(self, account_data):
        QTimer.singleShot(0, lambda: self._save_created_account(account_data))

    def _save_created_account(self, account_data):
        if self.current_cat not in self.categories or not isinstance(account_data, dict):
            return

        draft_id = account_data.get("draft_id") or ""
        if account_data.get("is_draft"):
            if draft_id:
                self._create_acc_last_draft_id = draft_id
                self._upsert_draft_row(draft_id, account_data)
            return

        uid = str(account_data.get("uid") or "").strip()
        status = str(account_data.get("status") or "")
        info = self._draft_rows.get(draft_id) if draft_id else None

        if status == "Failed" or not uid:
            append_run_log(
                WORKER_STATUS_TAGS["create_acc"],
                f"Registration failed: {account_data.get('reason') or status or 'Failed'}",
            )
            if draft_id:
                if info is None:
                    info = {"cat": self.current_cat, "row": -1, "data": {}}
                    self._draft_rows[draft_id] = info
                self._merge_draft_data(info["data"], account_data)
                info["data"]["status"] = status or "Failed"
                info["data"]["reason"] = account_data.get("reason") or info["data"].get("reason") or ""
                self._upsert_draft_row(draft_id, info["data"])
            return

        if draft_id:
            self._draft_rows.pop(draft_id, None)
            self._remove_draft_row(draft_id)

        accounts = self.categories[self.current_cat]["accounts"]
        no = len(accounts) + 1

        source = dict(info.get("data", {})) if info else {}
        self._merge_draft_data(source, account_data)
        entry = {key: "" for key in TABLE_KEYS}
        entry.update({
            "#": str(no),
            "Name": source.get("name") or source.get("Name") or "",
            "UID": uid,
            "Password": source.get("password") or source.get("Password") or "",
            "2FA": source.get("2fa") or source.get("2FA") or "",
            "Page": source.get("page") or source.get("Page") or "",
            "Friend Count": source.get("Friend Count") or source.get("friend_count") or source.get("Friend") or "",
            "IP address": source.get("ip_address") or source.get("IP address") or "",
            "Location": source.get("location") or source.get("Location") or "",
            "Gender": source.get("gender") or source.get("Gender") or "",
            "Date of birth": source.get("date_of_birth") or source.get("Date of birth") or "",
            "date create": source.get("date_create") or source.get("date create") or time.strftime("%Y-%m-%d %H:%M:%S"),
            "Mail": source.get("email") or source.get("Mail") or "",
            "Passwordmail": source.get("Passwordmail") or "",
            "Phone": source.get("phone") or source.get("Phone") or "",
            "Cookie": source.get("cookie") or source.get("Cookie") or "",
            "User-Agents": source.get("User-Agents") or "",
            "Status": "Live",
        })
        self._normalize_account(entry)
        accounts.append(entry)
        self.categories[self.current_cat]["no"] = no
        self.save_category(self.current_cat)
        append_run_log(
            WORKER_STATUS_TAGS["create_acc"],
            f"Account saved: UID={uid} Name={entry.get('Name', '')} Mail={entry.get('Mail', '')}",
        )
        self.refresh_table()

    def _on_stop_create_acc(self):
        for w, t in self._workers:
            if isinstance(w, RegFastWorker):
                w.stop()

    def _cleanup_create_acc_thread(self, worker, thread):
        self._active_create_accs -= 1
        thread.deleteLater()
        worker.deleteLater()
        self._workers[:] = [(w, t) for w, t in self._workers if w is not worker]
        if self._active_create_accs == 0:
            self._stop_working_timer()
            self.stop_btn.setEnabled(False)
            self._update_start_enabled()

    def _on_start(self):
        # Header task checkboxes always take priority: ticking e.g. CREATE ACCOUNT and
        # pressing Start runs that single task, even when Batch Run steps are saved in
        # batch_run_config. Saved Batch Run steps only run when NO header task checkbox
        # is checked (accounts view only - the page view ignores batch steps).
        if self.verify_cb.isChecked():
            self._on_start_verify()
            return
        if self.setup_cb.isChecked():
            self._on_start_setup_info()
            return
        if self.create_acc_cb.isChecked():
            self._on_start_create_acc()
            return
        if self.active_acc_cb.isChecked():
            self._on_start_active_account()
            return
        if self.auto_login_cb.isChecked():
            self._on_start_auto_login()
            return
        if self.post_reel_cb.isChecked():
            self._on_start_post_reel()
            return
        if self.create_page_cb.isChecked():
            self._on_start_create_page()
            return
        if self.unlock_282_cb.isChecked():
            self._on_start_unlock_282()
            return
        batch_steps = self._batch_steps_selected() if getattr(self, "_view_mode", "accounts") != "pages" else []
        if batch_steps:
            self._start_batch(batch_steps)
            return
        if self._setup_enable_2fa:
            self._on_start_enable_2fa()

    def _start_working_timer(self):
        self._working_seconds = 0
        self.working_time_label.setText("00:00:00")
        self._working_timer.start(1000)

    def _stop_working_timer(self):
        self._working_timer.stop()

    def _tick_working_timer(self):
        self._working_seconds += 1
        h = self._working_seconds // 3600
        m = (self._working_seconds % 3600) // 60
        s = self._working_seconds % 60
        self.working_time_label.setText(f"{h:02d}:{m:02d}:{s:02d}")

    def _on_stop(self):
        self._stop_working_timer()
        if self._verify_queue or self._active_verifies:
            self._on_stop_verify()
        if self._setup_queue or self._active_setups:
            self._on_stop_setup_info()
        if self._active_create_accs:
            self._on_stop_create_acc()
        if self._active_accounts_running:
            self._on_stop_active_account()
        if self._2fa_queue or self._active_2fas:
            self._on_stop_enable_2fa()
        if self._auto_login_queue or self._active_auto_logins:
            self._on_stop_auto_login()
        if self._get_page_queue or self._active_get_pages:
            self._get_page_queue.clear()
            for w, _t in list(self._workers):
                if isinstance(w, GetPageWorker):
                    w.stop()
        if (self._post_reel_queue or self._active_post_reels
                or self._post_image_queue or self._active_post_images):
            self._on_stop_post_reel()
        if self._check_page_queue or self._active_check_pages:
            self._on_stop_check_page()
        if self._create_page_queue or self._active_create_pages:
            self._on_stop_create_page()
        if self._unlock_282_queue or self._active_unlock_282 or self._unlock_282_workers:
            self._on_stop_unlock_282()
        if self._active_batches or self._batch_worker is not None:
            self._on_stop_batch()
        if self._primary_loc_queue or self._active_primary_locs:
            self._on_stop_primary_location()

    def _on_kill(self):
        self._stop_working_timer()
        self._on_stop_create_page()
        self._on_stop_unlock_282()
        self._on_stop_batch()
        killed_slots = self._kill_embedded_chrome()
        import subprocess
        try:
            result = subprocess.run(
                ["tasklist", "/FI", "IMAGENAME eq chromedriver.exe", "/NH"],
                capture_output=True, text=True, creationflags=subprocess.CREATE_NO_WINDOW
            )
            lines = [l.strip() for l in result.stdout.strip().splitlines() if "chromedriver.exe" in l.lower()]
            if not lines:
                if (
                    self._active_create_pages == 0 and not self._create_page_queue
                    and self._active_unlock_282 == 0 and not self._unlock_282_queue
                    and self._active_batches == 0
                ):
                    self.stop_btn.setEnabled(False)
                    self._update_start_enabled()
                if killed_slots:
                    QMessageBox.information(self, "Kill", f"Killed {killed_slots} embedded Chrome instance(s).")
                else:
                    QMessageBox.information(self, "Kill", "No chromedriver.exe processes found.")
                return
            subprocess.run(
                ["taskkill", "/F", "/IM", "chromedriver.exe"],
                capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW
            )
            self._active_browsers = 0
            self._browser_counter = 0
            self._browser_queue.clear()
            self._active_create_pages = 0
            self._create_page_queue.clear()
            self._active_unlock_282 = 0
            self._unlock_282_queue.clear()
            self._unlock_282_queued.clear()
            self._unlock_282_workers.clear()
            self._unlock_282_batch_cats.clear()
            self._active_batches = 0
            self._batch_worker = None
            anim = getattr(self, "tab_anim", None)
            if anim is not None:
                anim.set_running(self.batch_btn, False)
            self._update_tab_indicator()
            self._workers.clear()
            self.stop_btn.setEnabled(False)
            self._update_start_enabled()
            QMessageBox.information(self, "Kill", "All chromedriver.exe processes killed.")
        except Exception as e:
            QMessageBox.critical(self, "Error", f"Failed to kill processes:\n{e}")

    def _toggle_theme(self):
        self._theme = "light" if self.theme_toggle.isChecked() else "dark"
        self._apply_theme()

    def _apply_theme(self):
        anim = getattr(self, "tab_anim", None)
        if anim is not None:
            anim.set_theme(self._theme)
        qapp = QApplication.instance()
        if self._theme == "light":
            qapp.setStyleSheet(LIGHT_STYLE)
            self.theme_toggle.setChecked(True)
        else:
            qapp.setStyleSheet(DARK_STYLE)
            self.theme_toggle.setChecked(False)

        is_dark = self._theme == "dark"

        self.start_btn.setStyleSheet(
            "QPushButton { background-color: #27ae60; color: #fff; font-weight: bold; "
            "padding: 6px 20px; border-radius: 4px; font-size: 13px; }"
            "QPushButton:hover { background-color: #2ecc71; }"
            "QPushButton:disabled { background-color: #555; color: #888; }"
        )
        self.stop_btn.setStyleSheet(
            "QPushButton { background-color: #c0392b; color: #fff; font-weight: bold; "
            "padding: 6px 20px; border-radius: 4px; font-size: 13px; }"
            "QPushButton:hover { background-color: #e74c3c; }"
            "QPushButton:disabled { background-color: #555; color: #888; }"
        )
        self.kill_btn.setStyleSheet(
            "QPushButton { background-color: #c0392b; color: #fff; font-weight: bold; "
            "padding: 3px 3px; border-radius: 4px; font-size: 13px; }"
            "QPushButton:hover { background-color: #e74c3c; }"
        )
        timer_bg = "#ffffff" if not is_dark else "#2a2a2a"
        timer_border = "#b0a060" if not is_dark else "#d4a017"
        self.working_time_label.setStyleSheet(
            f"QLabel {{ background-color: {timer_bg}; color: #f5d061; font-weight: bold; "
            f"padding: 6px 14px; border: 0px solid {timer_border}; border-radius: 4px; "
            f"font-size: 14px; font-family: monospace; }}"
        )
        self._recalc_table_layout()
        self._save_config()

    def on_verify_novery(self):
        dialog = VerifyNoveryDialog(
            self,
            self._angkorphonesms_api_key,
            self._angkorphonesms_country,
            self._yshshopmails_api_key,
            self._setup_enable_2fa,
            self._setup_remove_old,
            self._setup_remove_phone,
            self._setup_add_yandex,
            self._chrome_monitor(),
            self._yshshopmails_service,
            self._verify_use_angkor,
            self._verify_use_ysh,
        )
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._angkorphonesms_api_key = dialog.api_key
            self._angkorphonesms_country = dialog.country
            self._yshshopmails_api_key = dialog.ys_api_key
            self._yshshopmails_service = dialog.service
            self._verify_use_angkor = dialog.use_angkor
            self._verify_use_ysh = dialog.use_ysh
            self._setup_enable_2fa = dialog.enable_2fa
            self._setup_remove_old = dialog.remove_old_contact
            self._setup_remove_phone = dialog.remove_phone
            self._setup_add_yandex = dialog.add_yandex
            self._setup_upload_profile = dialog.upload_profile
            self._setup_profile_folder = dialog.profile_folder
            self._setup_upload_cover = dialog.upload_cover
            self._setup_cover_folder = dialog.cover_folder
            self._chrome_options["monitor_index"] = dialog.monitor_index
            self._selected_monitor = dialog.monitor_index
            self._save_config()

    def on_setup_info(self):
        dialog = si.SetupInfoDialog(
            self,
            self._setup_enable_2fa,
            self._setup_remove_old,
            self._setup_remove_phone,
            self._setup_add_yandex,
            self._yandex_username,
            self._yandex_password,
            self._setup_upload_profile,
            self._setup_profile_folder,
            self._setup_upload_cover,
            self._setup_cover_folder,
        )
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._setup_enable_2fa = dialog.enable_2fa
            self._setup_remove_old = dialog.remove_old
            self._setup_remove_phone = dialog.remove_phone
            self._setup_add_yandex = dialog.add_yandex
            self._yandex_username = dialog.yandex_username
            self._yandex_password = dialog.yandex_password
            self._setup_upload_profile = dialog.upload_profile
            self._setup_profile_folder = dialog.profile_folder
            self._setup_upload_cover = dialog.upload_cover
            self._setup_cover_folder = dialog.cover_folder
            self._save_config()

    def _on_start_verify(self):
        if self.current_cat not in self.categories:
            return
        accounts = self.categories[self.current_cat]["accounts"]
        selected = self.table.selectedIndexes()
        rows = sorted({idx.row() for idx in selected})
        if not rows:
            QMessageBox.warning(self, "Warning", "Select an account first.")
            return

        for row in rows:
            idx_item = self.table.item(row, 0)
            data_idx = idx_item.data(Qt.ItemDataRole.UserRole) if idx_item else row
            if not isinstance(data_idx, int) or data_idx >= len(accounts):
                continue
            entry = accounts[data_idx]
            uid = entry.get("UID", "").strip()
            if not uid:
                continue
            self._verify_queue.append((entry, row))

        if not self._verify_queue:
            QMessageBox.warning(self, "Warning", "No valid accounts with UID selected.")
            return

        for entry, row in self._verify_queue:
            self._set_row_status(row, "Waiting...", self._waiting_color())
        QApplication.processEvents()

        self._verify_counter = 0
        self.start_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self._start_working_timer()
        self._process_verify_queue()

    def _process_verify_queue(self):
        while self._verify_queue and self._active_verifies < self._thread_count:
            entry, row = self._verify_queue.pop(0)
            self._run_verify(entry, row)

    def _run_verify(self, entry, row):
        self._active_verifies += 1
        grid_index = getattr(self, "_verify_counter", 0)
        self._verify_counter = grid_index + 1
        thread = QThread()
        available = []
        if self._verify_use_angkor and self._angkorphonesms_api_key:
            available.append(("angkorphonesms", self._angkorphonesms_api_key))
        if self._verify_use_ysh and self._yshshopmails_api_key:
            available.append(("yshshopmails", self._yshshopmails_api_key))
        if not available:
            provider, api_key = "angkorphonesms", ""
        else:
            provider, api_key = random.choice(available)
        worker = vn.VerifyNoveryWorker(
            entry, api_key, self._angkorphonesms_country, row,
            self._setup_enable_2fa, self._setup_remove_old, self._setup_remove_phone,
            self._setup_add_yandex,
            self._yandex_username, self._yandex_password,
            self._chrome_monitor(),
            provider,
            self._yshshopmails_service,
            self._setup_upload_profile,
            self._setup_profile_folder,
            chrome_config=self._chrome_config(),
            grid_index=grid_index,
            upload_cover=self._setup_upload_cover,
            cover_folder=self._setup_cover_folder,
        )
        self._attach_run_log(worker, WORKER_STATUS_TAGS["verify"])
        verify_uid = str(entry.get("UID", "") or "").strip()
        self._wire_chrome_manager(
            worker, f"verify:{verify_uid or row}:{grid_index}",
            str(entry.get("Name", "") or "").strip() or verify_uid or "Account",
            "VERIFY NOVERY",
        )
        worker.moveToThread(thread)
        self._workers.append((worker, thread))
        worker.finished.connect(thread.quit)
        worker.error.connect(self._on_verify_error)
        worker.progress.connect(
            lambda msg, row, u=str(entry.get("UID", "") or "").strip(): self._on_verify_progress(msg, row, u)
        )
        worker.step_done.connect(self._on_setup_info_step_done)
        thread.started.connect(worker.run)
        thread.finished.connect(lambda w=worker, t=thread: self._cleanup_verify_thread(w, t))
        thread.start()

    def _on_verify_error(self, msg):
        import traceback
        if self._active_verifies > 0:
            QMessageBox.critical(self, "Verify Error", msg)

    def _on_verify_progress(self, msg, visual_row, uid=""):
        QTimer.singleShot(0, lambda m=msg, r=visual_row, u=uid: self._handle_verify_progress(m, r, u))

    def _handle_verify_progress(self, msg, visual_row, uid=""):
        canonical = self._strip_worker_status_tag(msg)
        if canonical == "Live":
            color = self._status_color("Live")
        elif canonical in ("Die", "Verify Fail") or canonical.startswith("Error"):
            color = self._status_color("Die")
        else:
            color = self._waiting_color()
        row = self._set_worker_status(
            WORKER_STATUS_TAGS["verify"], msg,
            uid=uid, color=color, fallback_row=visual_row,
        )
        if canonical in ("Live", "Die", "Verify Fail") and self.current_cat in self.categories:
            if row >= 0:
                idx_item = self.table.item(row, COL_NUM)
            else:
                idx_item = self.table.item(visual_row, COL_NUM)
            if idx_item:
                data_idx = idx_item.data(Qt.ItemDataRole.UserRole)
                accounts = self.categories[self.current_cat]["accounts"]
                if isinstance(data_idx, int) and data_idx < len(accounts):
                    if canonical == "Verify Fail":
                        accounts[data_idx]["Status"] = "Verify Fail"
                        accounts[data_idx]["Phone"] = ""
                        self._set_cell_by_key(row if row >= 0 else visual_row, "Phone", "")
                    else:
                        accounts[data_idx]["Status"] = canonical
                        phone = accounts[data_idx].get("Phone", "")
                        self._set_cell_by_key(row if row >= 0 else visual_row, "Phone", phone)
                    self.save_category(self.current_cat)

    def _on_stop_verify(self):
        self._verify_queue.clear()
        for w, t in self._workers:
            if isinstance(w, vn.VerifyNoveryWorker):
                w.stop()

    def _cleanup_verify_thread(self, worker, thread):
        self._active_verifies -= 1
        thread.deleteLater()
        worker.deleteLater()
        self._workers[:] = [(w, t) for w, t in self._workers if w is not worker]
        if self.current_cat in self.categories:
            self.save_category(self.current_cat)
            self.refresh_table()
        if self._verify_queue:
            self._process_verify_queue()
        elif self._active_verifies == 0:
            self._stop_working_timer()
            self.stop_btn.setEnabled(False)
            self._update_start_enabled()

    def _on_start_setup_info(self):
        if self.current_cat not in self.categories:
            return
        accounts = self.categories[self.current_cat]["accounts"]
        selected = self.table.selectedIndexes()
        rows = sorted({idx.row() for idx in selected})
        if not rows:
            QMessageBox.warning(self, "Warning", "Select an account first.")
            return

        for row in rows:
            idx_item = self.table.item(row, 0)
            data_idx = idx_item.data(Qt.ItemDataRole.UserRole) if idx_item else row
            if not isinstance(data_idx, int) or data_idx >= len(accounts):
                continue
            entry = accounts[data_idx]
            self._setup_queue.append((entry, row))

        if not self._setup_queue:
            return

        self.start_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self._start_working_timer()
        self._process_setup_queue()

    def _process_setup_queue(self):
        while self._setup_queue and self._active_setups < self._thread_count:
            entry, row = self._setup_queue.pop(0)
            self._run_setup(entry, row)

    def _run_setup(self, entry, row):
        self._active_setups += 1
        thread = QThread()
        worker = si.SetupInfoWorker(
            entry, row,
            self._setup_enable_2fa, self._setup_remove_old, self._setup_remove_phone,
            self._setup_add_yandex, self._yandex_username, self._yandex_password,
            self._setup_upload_profile, self._setup_profile_folder,
            self._setup_upload_cover, self._setup_cover_folder,
        )
        self._attach_run_log(worker, WORKER_STATUS_TAGS["setup"])
        setup_uid = str(entry.get("UID", "") or "").strip()
        self._wire_chrome_manager(
            worker, f"setup:{setup_uid or row}:{id(worker)}",
            str(entry.get("Name", "") or "").strip() or setup_uid or "Account",
            "SETUP INFO",
        )
        worker.moveToThread(thread)
        self._workers.append((worker, thread))
        worker.finished.connect(thread.quit)
        worker.error.connect(self._on_setup_info_error)
        worker.progress.connect(
            lambda msg, row, u=str(entry.get("UID", "") or "").strip(): self._on_setup_info_progress(msg, row, u)
        )
        worker.step_done.connect(self._on_setup_info_step_done)
        thread.started.connect(worker.run)
        thread.finished.connect(lambda w=worker, t=thread: self._cleanup_setup_info_thread(w, t))
        thread.start()

    def _on_setup_info_error(self, msg):
        QMessageBox.critical(self, "Setup Info Error", msg)

    def _on_setup_info_progress(self, msg, visual_row, uid=""):
        QTimer.singleShot(0, lambda m=msg, r=visual_row, u=uid: self._handle_setup_progress(m, r, u))

    def _handle_setup_progress(self, msg, visual_row, uid=""):
        self._set_worker_status(
            WORKER_STATUS_TAGS["setup"], msg,
            uid=uid, fallback_row=visual_row,
        )

    def _on_setup_info_step_done(self, visual_row):
        QTimer.singleShot(0, lambda r=visual_row: self._handle_setup_step_done(r))

    def _handle_setup_step_done(self, visual_row):
        if self.current_cat not in self.categories or not (0 <= visual_row < self.table.rowCount()):
            return
        self.save_category(self.current_cat)
        accounts = self.categories[self.current_cat]["accounts"]
        idx_item = self.table.item(visual_row, COL_NUM)
        data_idx = idx_item.data(Qt.ItemDataRole.UserRole) if idx_item else visual_row
        if isinstance(data_idx, int) and data_idx < len(accounts):
            entry = accounts[data_idx]
            self.table.blockSignals(True)
            try:
                for col, key in enumerate(FB_COLUMNS):
                    if col in (COL_NUM, STATUS_COL):
                        continue
                    val = str(entry.get(key, "") or "")
                    existing = self.table.item(visual_row, col)
                    if existing is None:
                        existing = QTableWidgetItem(val)
                        self.table.setItem(visual_row, col, existing)
                    else:
                        existing.setText(val)
                    existing.setToolTip(val)
            finally:
                self.table.blockSignals(False)

    def _on_stop_setup_info(self):
        self._setup_queue.clear()
        for w, t in self._workers:
            if isinstance(w, si.SetupInfoWorker):
                w.stop()

    def _cleanup_setup_info_thread(self, worker, thread):
        self._active_setups -= 1
        thread.deleteLater()
        worker.deleteLater()
        self._workers[:] = [(w, t) for w, t in self._workers if w is not worker]
        if self.current_cat in self.categories:
            self.save_category(self.current_cat)
            self.refresh_table()
        if self._setup_queue:
            self._process_setup_queue()
        elif self._active_setups == 0:
            self._stop_working_timer()
            self.stop_btn.setEnabled(False)
            self._update_start_enabled()

    def _on_start_enable_2fa(self):
        if self.current_cat not in self.categories:
            return
        accounts = self.categories[self.current_cat]["accounts"]
        selected = self.table.selectedIndexes()
        rows = sorted({idx.row() for idx in selected})
        if not rows:
            QMessageBox.warning(self, "Warning", "Select an account first.")
            return

        for row in rows:
            idx_item = self.table.item(row, 0)
            data_idx = idx_item.data(Qt.ItemDataRole.UserRole) if idx_item else row
            if not isinstance(data_idx, int) or data_idx >= len(accounts):
                continue
            entry = accounts[data_idx]
            self._2fa_queue.append((entry, row))

        if not self._2fa_queue:
            return

        self.start_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self._start_working_timer()
        self._process_2fa_queue()

    def _process_2fa_queue(self):
        while self._2fa_queue and self._active_2fas < self._thread_count:
            entry, row = self._2fa_queue.pop(0)
            self._run_2fa(entry, row)

    def _run_2fa(self, entry, row):
        self._active_2fas += 1
        thread = QThread()
        worker = Enable2FAWorker(entry, row)
        self._attach_run_log(worker, "[2FA]")
        tfa_uid = str(entry.get("UID", "") or "").strip()
        self._wire_chrome_manager(
            worker, f"2fa:{tfa_uid or row}:{id(worker)}",
            str(entry.get("Name", "") or "").strip() or tfa_uid or "Account",
            "2FA",
        )
        worker.moveToThread(thread)
        self._workers.append((worker, thread))
        worker.finished.connect(thread.quit)
        worker.error.connect(self._on_enable_2fa_error)
        worker.progress.connect(self._on_enable_2fa_progress)
        thread.started.connect(worker.run)
        thread.finished.connect(lambda w=worker, t=thread: self._cleanup_enable_2fa_thread(w, t))
        thread.start()

    def _on_enable_2fa_error(self, msg):
        QMessageBox.critical(self, "2FA Error", msg)

    def _on_enable_2fa_progress(self, msg, visual_row):
        QTimer.singleShot(0, lambda m=msg, r=visual_row: self._handle_2fa_progress(m, r))

    def _handle_2fa_progress(self, msg, visual_row):
        self._set_row_status(visual_row, msg, self._waiting_color())

    def _on_stop_enable_2fa(self):
        self._2fa_queue.clear()
        for w, t in self._workers:
            if isinstance(w, Enable2FAWorker):
                w.stop()

    def _cleanup_enable_2fa_thread(self, worker, thread):
        self._active_2fas -= 1
        thread.deleteLater()
        worker.deleteLater()
        self._workers[:] = [(w, t) for w, t in self._workers if w is not worker]
        if self.current_cat in self.categories:
            self.save_category(self.current_cat)
            self.refresh_table()
        if self._2fa_queue:
            self._process_2fa_queue()
        elif self._active_2fas == 0:
            self._stop_working_timer()
            self.stop_btn.setEnabled(False)
            self._update_start_enabled()


class Unlock282SettingsDialog(QDialog):
    def __init__(self, parent=None, config=None, config_path=None):
        super().__init__(parent)
        self.config_path = config_path
        if config is not None:
            cfg = dict(config)
        elif parent is not None and hasattr(parent, "_unlock_282_worker_config"):
            cfg = dict(parent._unlock_282_worker_config())
        else:
            cfg = self._read_saved_config()
        merged = {
            "unlock_282_api_key": str(cfg.get("unlock_282_api_key", "") or "").strip(),
            "unlock_282_ua_url": str(cfg.get("unlock_282_ua_url", "") or DEFAULT_UNLOCK_282_UA_URL).strip() or DEFAULT_UNLOCK_282_UA_URL,
            "unlock_282_timeout": max(5, min(1800, int(cfg.get("unlock_282_timeout", 120) or 120))),
            "unlock_282_retries": max(1, min(20, int(cfg.get("unlock_282_retries", 3) or 3))),
            "unlock_282_upload_image": str(cfg.get("unlock_282_upload_image", "") or "").strip(),
            "unlock_282_random_image": bool(cfg.get("unlock_282_random_image", False)),
            "unlock_282_delete_used": bool(cfg.get("unlock_282_delete_used", False)),
        }
        self.config = dict(merged)
        self.api_key = merged["unlock_282_api_key"]
        self.ua_url = merged["unlock_282_ua_url"]
        self.upload_image = merged["unlock_282_upload_image"]
        self.random_image = merged["unlock_282_random_image"]
        self.delete_used = merged["unlock_282_delete_used"]
        self.timeout = merged["unlock_282_timeout"]
        self.retries = merged["unlock_282_retries"]

        self.setWindowTitle("Unlock 282 Settings")
        self.resize(660, 360)
        self.setStyleSheet("QGroupBox { padding: 6px 10px 8px; margin-top: 12px; }")
        layout = QVBoxLayout(self)
        layout.setSpacing(8)
        layout.setContentsMargins(8, 8, 8, 8)

        grp = QGroupBox("Unlock 282 (YSH Captcha)")
        grid = QGridLayout(grp)
        grid.setSpacing(8)

        grid.addWidget(QLabel("YSH Captcha API Key"), 0, 0)
        self.api_key_input = QLineEdit(merged["unlock_282_api_key"])
        self.api_key_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key_input.setPlaceholderText("captcha.yshshopmails.com clientKey / API key")
        grid.addWidget(self.api_key_input, 0, 1)
        self.show_key_cb = QCheckBox("Show")
        self.show_key_cb.toggled.connect(self._on_toggle_key_echo)
        grid.addWidget(self.show_key_cb, 0, 2)

        grid.addWidget(QLabel("Mobile UA URL"), 1, 0)
        self.ua_url_input = QLineEdit(merged["unlock_282_ua_url"])
        self.ua_url_input.setPlaceholderText(DEFAULT_UNLOCK_282_UA_URL)
        grid.addWidget(self.ua_url_input, 1, 1, 1, 2)

        grid.addWidget(QLabel("Post-captcha image folder"), 2, 0)
        self.upload_image_input = QLineEdit(merged["unlock_282_upload_image"])
        self.upload_image_input.setPlaceholderText("Folder with .png, .jpg, .jpeg, .webp images for checkpoint photo upload...")
        grid.addWidget(self.upload_image_input, 2, 1)
        self.browse_upload_btn = QPushButton("Browse...")
        self.browse_upload_btn.clicked.connect(self._browse_upload_image)
        grid.addWidget(self.browse_upload_btn, 2, 2)

        image_opts_row = QHBoxLayout()
        self.random_image_cb = QCheckBox("Random image")
        self.random_image_cb.setChecked(bool(merged["unlock_282_random_image"]))
        self.random_image_cb.setToolTip("Pick a random photo from the folder for every upload")
        image_opts_row.addWidget(self.random_image_cb)
        image_opts_row.addSpacing(16)
        self.delete_used_cb = QCheckBox("Delete used image")
        self.delete_used_cb.setChecked(bool(merged["unlock_282_delete_used"]))
        self.delete_used_cb.setToolTip("Delete the photo from the folder after it was submitted")
        image_opts_row.addWidget(self.delete_used_cb)
        image_opts_row.addStretch()
        grid.addLayout(image_opts_row, 3, 1, 1, 2)

        grid.addWidget(QLabel("Timeout (s)"), 4, 0)
        self.timeout_spin = QSpinBox()
        self.timeout_spin.setRange(5, 1800)
        self.timeout_spin.setValue(merged["unlock_282_timeout"])
        self.timeout_spin.setFixedWidth(90)
        grid.addWidget(self.timeout_spin, 4, 1, Qt.AlignmentFlag.AlignLeft)

        grid.addWidget(QLabel("Max Retries"), 5, 0)
        self.retries_spin = QSpinBox()
        self.retries_spin.setRange(1, 20)
        self.retries_spin.setValue(merged["unlock_282_retries"])
        self.retries_spin.setFixedWidth(90)
        grid.addWidget(self.retries_spin, 5, 1, Qt.AlignmentFlag.AlignLeft)
        grid.setColumnStretch(1, 1)

        layout.addWidget(grp)
        layout.addStretch()

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(self.cancel_btn)
        self.save_btn = QPushButton("Save")
        self.save_btn.clicked.connect(self._on_save)
        btn_row.addWidget(self.save_btn)
        layout.addLayout(btn_row)

    def _config_file_path(self):
        return str(self.config_path or CONFIG_FILE)

    def _read_saved_config(self):
        path = self._config_file_path()
        try:
            if os.path.exists(path):
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    return data if isinstance(data, dict) else {}
        except Exception:
            pass
        return {}

    def _on_toggle_key_echo(self, checked):
        self.api_key_input.setEchoMode(
            QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
        )

    def _browse_upload_image(self):
        current = self.upload_image_input.text().strip()
        if os.path.isdir(current):
            start_dir = current
        elif os.path.isfile(current):
            start_dir = os.path.dirname(current)
        else:
            start_dir = current
        folder = QFileDialog.getExistingDirectory(self, "Select Image Folder", start_dir or "")
        if folder:
            self.upload_image_input.setText(folder)

    def get_config(self):
        return {
            "unlock_282_api_key": self.api_key_input.text().strip(),
            "unlock_282_ua_url": self.ua_url_input.text().strip() or DEFAULT_UNLOCK_282_UA_URL,
            "unlock_282_upload_image": self.upload_image_input.text().strip(),
            "unlock_282_random_image": bool(self.random_image_cb.isChecked()),
            "unlock_282_delete_used": bool(self.delete_used_cb.isChecked()),
            "unlock_282_timeout": int(self.timeout_spin.value()),
            "unlock_282_retries": int(self.retries_spin.value()),
        }

    def _on_save(self):
        cfg = self.get_config()
        path = self._config_file_path()
        data = self._read_saved_config()
        data.update(cfg)
        try:
            directory = os.path.dirname(path)
            if directory:
                os.makedirs(directory, exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
        except Exception as exc:
            QMessageBox.critical(self, "Error", f"Failed to save settings:\n{exc}")
            return

        self.config = dict(cfg)
        self.api_key = cfg["unlock_282_api_key"]
        self.ua_url = cfg["unlock_282_ua_url"]
        self.upload_image = cfg["unlock_282_upload_image"]
        self.random_image = cfg["unlock_282_random_image"]
        self.delete_used = cfg["unlock_282_delete_used"]
        self.timeout = cfg["unlock_282_timeout"]
        self.retries = cfg["unlock_282_retries"]

        p = self.parent()
        if p is not None and hasattr(p, "_unlock_282_api_key"):
            p._unlock_282_api_key = cfg["unlock_282_api_key"]
            p._unlock_282_ua_url = cfg["unlock_282_ua_url"]
            p._unlock_282_upload_image = cfg["unlock_282_upload_image"]
            p._unlock_282_random_image = cfg["unlock_282_random_image"]
            p._unlock_282_delete_used = cfg["unlock_282_delete_used"]
            p._unlock_282_timeout = cfg["unlock_282_timeout"]
            p._unlock_282_retries = cfg["unlock_282_retries"]
        self.accept()


class VerifyNoveryDialog(QDialog):
    def __init__(self, parent=None, api_key="", country="KH", ys_api_key="", enable_2fa=False, remove_old=False, remove_phone=False, add_yandex=False, selected_monitor=0, service="facebook", use_angkor=True, use_ysh=True):
        super().__init__(parent)
        self.api_key = api_key
        self.country = country
        self.ys_api_key = ys_api_key
        self.service = service
        self.use_angkor = use_angkor
        self.use_ysh = use_ysh
        self.enable_2fa = enable_2fa
        self.remove_old_contact = remove_old
        self.remove_phone = remove_phone
        self.add_yandex = add_yandex
        self._selected_monitor = selected_monitor
        self.monitor_index = selected_monitor
        self.setWindowTitle("Verify Novery")
        self.resize(1200, 600)
        self.setStyleSheet("QGroupBox { padding: 6px 10px 8px; margin-top: 12px; }")
        layout = QVBoxLayout(self)
        layout.setSpacing(8)
        layout.setContentsMargins(10, 10, 10, 10)

        # Top row: Angkor Phone SMS (left 50%) | YSH Shop Mails (right 50%).
        providers_row = QHBoxLayout()
        providers_row.setSpacing(10)

        angkor_grp = QGroupBox("Angkor Phone SMS")
        angkor_grp.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        angkor_layout = QGridLayout(angkor_grp)
        angkor_layout.setContentsMargins(10, 12, 10, 10)
        angkor_layout.setHorizontalSpacing(8)
        angkor_layout.setVerticalSpacing(10)
        angkor_layout.setColumnStretch(1, 1)

        self.enable_angkor_cb = QCheckBox("Use Angkor Phone SMS method")
        self.enable_angkor_cb.setChecked(use_angkor)
        self.enable_angkor_cb.setMinimumHeight(28)
        self.enable_angkor_cb.toggled.connect(self._on_enable_angkor_toggled)
        angkor_layout.addWidget(self.enable_angkor_cb, 0, 0, 1, 2)

        angkor_key_label = QLabel("API Key:")
        angkor_key_label.setMinimumHeight(32)
        angkor_layout.addWidget(angkor_key_label, 1, 0)
        self.api_key_input = QLineEdit()
        self.api_key_input.setPlaceholderText("Enter Angkor Phone SMS API key...")
        self.api_key_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key_input.setMinimumHeight(32)
        self.api_key_input.setMinimumWidth(180)
        self.api_key_input.setText(api_key)
        angkor_layout.addWidget(self.api_key_input, 1, 1)

        angkor_bottom = QWidget()
        angkor_bottom_row = QHBoxLayout(angkor_bottom)
        angkor_bottom_row.setContentsMargins(0, 0, 0, 0)
        angkor_bottom_row.setSpacing(8)
        angkor_country_lbl = QLabel("Country:")
        angkor_country_lbl.setMinimumHeight(32)
        angkor_bottom_row.addWidget(angkor_country_lbl)
        self.country_combo = QComboBox()
        self.country_combo.addItems(["US", "KH"])
        self.country_combo.setCurrentText(country)
        self.country_combo.setMinimumWidth(80)
        self.country_combo.setMinimumHeight(32)
        angkor_bottom_row.addWidget(self.country_combo)
        self.angkor_balance_btn = QPushButton("Check Balance")
        self.angkor_balance_btn.setMinimumHeight(32)
        self.angkor_balance_btn.setStyleSheet(
            "QPushButton { background-color: #d4a017; color: #1a1a1a; font-weight: bold; "
            "padding: 6px 16px; border-radius: 4px; font-size: 13px; }"
            "QPushButton:hover { background-color: #e6b422; }"
            "QPushButton:disabled { background-color: #555; color: #888; }"
        )
        self.angkor_balance_btn.clicked.connect(lambda: self._check_balance("angkorphonesms"))
        angkor_bottom_row.addWidget(self.angkor_balance_btn)
        self.angkor_balance_label = QLabel("Balance: $0.00")
        self.angkor_balance_label.setMinimumHeight(32)
        angkor_bottom_row.addWidget(self.angkor_balance_label)
        angkor_bottom_row.addStretch()
        angkor_layout.addWidget(angkor_bottom, 2, 0, 1, 2)

        ysh_grp = QGroupBox("YSH Shop Mails")
        ysh_grp.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        ysh_layout = QGridLayout(ysh_grp)
        ysh_layout.setContentsMargins(10, 12, 10, 10)
        ysh_layout.setHorizontalSpacing(8)
        ysh_layout.setVerticalSpacing(10)
        ysh_layout.setColumnStretch(1, 1)

        self.enable_ysh_cb = QCheckBox("Use YSH Shop Mails method")
        self.enable_ysh_cb.setChecked(use_ysh)
        self.enable_ysh_cb.setMinimumHeight(28)
        self.enable_ysh_cb.toggled.connect(self._on_enable_ysh_toggled)
        ysh_layout.addWidget(self.enable_ysh_cb, 0, 0, 1, 2)

        ysh_key_label = QLabel("API Key:")
        ysh_key_label.setMinimumHeight(32)
        ysh_layout.addWidget(ysh_key_label, 1, 0)
        self.ysh_key_input = QLineEdit()
        self.ysh_key_input.setPlaceholderText("Enter YSH Shop Mails API key...")
        self.ysh_key_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.ysh_key_input.setMinimumHeight(32)
        self.ysh_key_input.setMinimumWidth(180)
        self.ysh_key_input.setText(ys_api_key)
        ysh_layout.addWidget(self.ysh_key_input, 1, 1)

        # Service dropdown + Check Balance + Balance label share ONE grid row so
        # they can never overlap or clip each other vertically.
        ysh_bottom = QWidget()
        ysh_bottom_row = QHBoxLayout(ysh_bottom)
        ysh_bottom_row.setContentsMargins(0, 0, 0, 0)
        ysh_bottom_row.setSpacing(8)
        ysh_service_lbl = QLabel("Service:")
        ysh_service_lbl.setMinimumHeight(32)
        ysh_bottom_row.addWidget(ysh_service_lbl)
        self.service_combo = QComboBox()
        self.service_combo.addItems([
            "facebook", "hotmailtrust", "outlooktrust", "hotmailnew", "outlooknew"
        ])
        self.service_combo.setCurrentText(service)
        self.service_combo.setMinimumWidth(120)
        self.service_combo.setMinimumHeight(32)
        ysh_bottom_row.addWidget(self.service_combo)
        self.ysh_balance_btn = QPushButton("Check Balance")
        self.ysh_balance_btn.setMinimumHeight(32)
        self.ysh_balance_btn.setStyleSheet(
            "QPushButton { background-color: #d4a017; color: #1a1a1a; font-weight: bold; "
            "padding: 6px 16px; border-radius: 4px; font-size: 13px; }"
            "QPushButton:hover { background-color: #e6b422; }"
            "QPushButton:disabled { background-color: #555; color: #888; }"
        )
        self.ysh_balance_btn.clicked.connect(lambda: self._check_balance("yshshopmails"))
        ysh_bottom_row.addWidget(self.ysh_balance_btn)
        self.ysh_balance_label = QLabel("Balance: $0.00")
        self.ysh_balance_label.setMinimumHeight(32)
        ysh_bottom_row.addWidget(self.ysh_balance_label)
        ysh_bottom_row.addStretch()
        ysh_layout.addWidget(ysh_bottom, 2, 0, 1, 2)

        # Equal 50% / 50% columns for both provider boxes: give them the same
        # minimum width so QHBoxLayout splits the row exactly in half.
        col_min = max(int(angkor_grp.minimumSizeHint().width()),
                      int(ysh_grp.minimumSizeHint().width()))
        angkor_grp.setMinimumWidth(col_min)
        ysh_grp.setMinimumWidth(col_min)
        providers_row.addWidget(angkor_grp, 1)
        providers_row.addWidget(ysh_grp, 1)
        layout.addLayout(providers_row)

        setup_grp = QGroupBox("Setup Account info")
        setup_layout = QGridLayout(setup_grp)
        setup_layout.setHorizontalSpacing(20)
        setup_layout.setVerticalSpacing(8)

        self._enable_2fa_cb = QCheckBox("Enable 2FA")
        self._enable_2fa_cb.setChecked(self.enable_2fa)
        setup_layout.addWidget(self._enable_2fa_cb, 0, 0)

        self._remove_old_contact_cb = QCheckBox("Remove Old Contact and pending Contact")
        self._remove_old_contact_cb.setChecked(self.remove_old_contact)
        setup_layout.addWidget(self._remove_old_contact_cb, 0, 1)

        self._remove_phone_cb = QCheckBox("Remove Phone Number")
        self._remove_phone_cb.setChecked(self.remove_phone)
        setup_layout.addWidget(self._remove_phone_cb, 1, 0)

        self._add_yandex_cb = QCheckBox("Add Yandex Account")
        self._add_yandex_cb.setChecked(self.add_yandex)
        setup_layout.addWidget(self._add_yandex_cb, 1, 1)

        layout.addWidget(setup_grp)

        profile_grp = QGroupBox("Profile Picture")
        profile_layout = QVBoxLayout(profile_grp)
        profile_layout.setSpacing(8)
        profile_row = QHBoxLayout()
        self._upload_profile_cb = QCheckBox("Upload Profile Picture")
        self._upload_profile_cb.setChecked(getattr(parent, '_setup_upload_profile', False))
        self._upload_profile_cb.toggled.connect(self._on_upload_profile_toggled)
        profile_row.addWidget(self._upload_profile_cb)
        profile_row.addSpacing(10)
        profile_row.addWidget(QLabel("Profile Folder:"))
        self._profile_folder_input = QLineEdit(getattr(parent, '_setup_profile_folder', ''))
        self._profile_folder_input.setPlaceholderText("Select folder with profile images...")
        self._profile_folder_input.setEnabled(self._upload_profile_cb.isChecked())
        self._profile_folder_input.setMinimumWidth(220)
        profile_row.addWidget(self._profile_folder_input)
        self._browse_profile_btn = QPushButton("Browse...")
        self._browse_profile_btn.setEnabled(self._upload_profile_cb.isChecked())
        self._browse_profile_btn.clicked.connect(self._on_browse_profile_folder)
        profile_row.addWidget(self._browse_profile_btn)
        profile_row.addStretch()
        profile_layout.addLayout(profile_row)
        layout.addWidget(profile_grp)

        cover_grp = QGroupBox("Cover Photo")
        cover_layout = QVBoxLayout(cover_grp)
        cover_layout.setSpacing(8)
        cover_row = QHBoxLayout()
        self._upload_cover_cb = QCheckBox("Upload Cover Photo")
        self._upload_cover_cb.setChecked(getattr(parent, '_setup_upload_cover', False))
        self._upload_cover_cb.toggled.connect(self._on_upload_cover_toggled)
        cover_row.addWidget(self._upload_cover_cb)
        cover_row.addSpacing(10)
        cover_row.addWidget(QLabel("Cover Folder:"))
        self._cover_folder_input = QLineEdit(getattr(parent, '_setup_cover_folder', ''))
        self._cover_folder_input.setPlaceholderText("Select folder with cover images...")
        self._cover_folder_input.setEnabled(self._upload_cover_cb.isChecked())
        self._cover_folder_input.setMinimumWidth(220)
        cover_row.addWidget(self._cover_folder_input)
        self._browse_cover_btn = QPushButton("Browse...")
        self._browse_cover_btn.setEnabled(self._upload_cover_cb.isChecked())
        self._browse_cover_btn.clicked.connect(self._on_browse_cover_folder)
        cover_row.addWidget(self._browse_cover_btn)
        cover_row.addStretch()
        cover_layout.addLayout(cover_row)
        layout.addWidget(cover_grp)

        layout.addStretch()

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)
        save_btn = QPushButton("Save")
        save_btn.clicked.connect(self._on_save)
        btn_row.addWidget(save_btn)
        layout.addLayout(btn_row)

        # Set initial state based on whether API key is provided
        self._balance_threads = {}
        self._balance_workers = {}

        self._apply_angkor_enabled()
        self._apply_ysh_enabled()

        # Keep the full layout (incl. the bottom Cancel/Save row) inside the window.
        try:
            self.layout().activate()
            need_w = max(1200, int(self.minimumSizeHint().width()))
            need_h = max(600, int(self.sizeHint().height()), int(self.minimumSizeHint().height()))
            self.resize(need_w, need_h)
        except Exception:
            pass

        # Load balances asynchronously
        if api_key and self.enable_angkor_cb.isChecked():
            QTimer.singleShot(100, lambda: self._check_balance("angkorphonesms"))
        if ys_api_key and self.enable_ysh_cb.isChecked():
            QTimer.singleShot(150, lambda: self._check_balance("yshshopmails"))

    def _apply_angkor_enabled(self):
        checked = self.enable_angkor_cb.isChecked()
        self.api_key_input.setEnabled(checked)
        self.country_combo.setEnabled(checked)
        self.angkor_balance_btn.setEnabled(checked and bool(self.api_key_input.text().strip()))

    def _apply_ysh_enabled(self):
        checked = self.enable_ysh_cb.isChecked()
        self.ysh_key_input.setEnabled(checked)
        self.service_combo.setEnabled(checked)
        self.ysh_balance_btn.setEnabled(checked and bool(self.ysh_key_input.text().strip()))

    def _on_enable_angkor_toggled(self, checked):
        self._apply_angkor_enabled()
        if not checked:
            self.angkor_balance_label.setText("Balance: $0.00")

    def _on_enable_ysh_toggled(self, checked):
        self._apply_ysh_enabled()
        if not checked:
            self.ysh_balance_label.setText("Balance: $0.00")

    def _check_balance(self, prov):
        """Check balance in a separate thread to avoid UI freezing"""
        if prov == "angkorphonesms":
            key = self.api_key_input.text().strip()
            btn, lbl = self.angkor_balance_btn, self.angkor_balance_label
        else:
            key = self.ysh_key_input.text().strip()
            btn, lbl = self.ysh_balance_btn, self.ysh_balance_label
        if not key:
            return
        if prov in getattr(self, "_balance_threads", {}):
            return

        # Disable button and show loading state
        btn.setEnabled(False)
        btn.setText("Checking...")
        lbl.setText("Loading...")

        # Create worker thread for balance check
        class BalanceWorker(QObject):
            finished = Signal(float)
            error = Signal(str)

            def __init__(self, prov, api_key):
                super().__init__()
                self.prov = prov
                self.api_key = api_key

            def run(self):
                try:
                    if self.prov == "yshshopmails":
                        balance = yshshopmails.get_balance(self.api_key)
                    else:
                        balance = angkorphonesms.get_balance(self.api_key)
                    self.finished.emit(balance)
                except Exception as e:
                    self.error.emit(str(e))

        # Setup thread and worker
        thread = QThread()
        worker = BalanceWorker(prov, key)
        worker.moveToThread(thread)
        self._balance_threads[prov] = thread
        self._balance_workers[prov] = worker

        # Connect signals
        thread.started.connect(worker.run)
        worker.finished.connect(lambda bal: self._on_balance_finished(prov, bal))
        worker.error.connect(lambda err: self._on_balance_error(prov, err))
        worker.finished.connect(thread.quit)
        worker.error.connect(thread.quit)
        thread.finished.connect(lambda p=prov: self._cleanup_balance_thread(p))

        # Start the thread
        thread.start()

    def _on_balance_finished(self, prov, balance):
        if prov == "angkorphonesms":
            self.angkor_balance_label.setText(f"Balance: ${balance:.2f}")
            self.angkor_balance_btn.setText("Check Balance")
            self.angkor_balance_btn.setEnabled(self.enable_angkor_cb.isChecked() and bool(self.api_key_input.text().strip()))
        else:
            self.ysh_balance_label.setText(f"Balance: ${balance:.2f}")
            self.ysh_balance_btn.setText("Check Balance")
            self.ysh_balance_btn.setEnabled(self.enable_ysh_cb.isChecked() and bool(self.ysh_key_input.text().strip()))

    def _on_balance_error(self, prov, error_msg):
        if prov == "angkorphonesms":
            self.angkor_balance_label.setText("Balance: Error")
            self.angkor_balance_btn.setText("Check Balance")
            self.angkor_balance_btn.setEnabled(self.enable_angkor_cb.isChecked() and bool(self.api_key_input.text().strip()))
        else:
            self.ysh_balance_label.setText("Balance: Error")
            self.ysh_balance_btn.setText("Check Balance")
            self.ysh_balance_btn.setEnabled(self.enable_ysh_cb.isChecked() and bool(self.ysh_key_input.text().strip()))
        QMessageBox.critical(self, "Error", f"{prov} balance check failed:\n{error_msg}")

    def _cleanup_balance_thread(self, prov):
        if prov in getattr(self, "_balance_threads", {}):
            self._balance_threads[prov].deleteLater()
            del self._balance_threads[prov]
        if prov in getattr(self, "_balance_workers", {}):
            self._balance_workers[prov].deleteLater()
            del self._balance_workers[prov]

    def _on_upload_profile_toggled(self, checked):
        self._profile_folder_input.setEnabled(checked)
        self._browse_profile_btn.setEnabled(checked)

    def _on_browse_profile_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Select Profile Images Folder", self._profile_folder_input.text())
        if folder:
            self._profile_folder_input.setText(folder)

    def _on_upload_cover_toggled(self, checked):
        self._cover_folder_input.setEnabled(checked)
        self._browse_cover_btn.setEnabled(checked)

    def _on_browse_cover_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Select Cover Images Folder", self._cover_folder_input.text())
        if folder:
            self._cover_folder_input.setText(folder)

    def _on_save(self):
        self.api_key = self.api_key_input.text().strip()
        self.ys_api_key = self.ysh_key_input.text().strip()
        self.service = self.service_combo.currentText()
        self.country = self.country_combo.currentText()
        self.use_angkor = self.enable_angkor_cb.isChecked()
        self.use_ysh = self.enable_ysh_cb.isChecked()
        self.enable_2fa = self._enable_2fa_cb.isChecked()
        self.remove_old_contact = self._remove_old_contact_cb.isChecked()
        self.remove_phone = self._remove_phone_cb.isChecked()
        self.add_yandex = self._add_yandex_cb.isChecked()
        self.upload_profile = self._upload_profile_cb.isChecked()
        self.profile_folder = self._profile_folder_input.text().strip()
        self.upload_cover = self._upload_cover_cb.isChecked()
        self.cover_folder = self._cover_folder_input.text().strip()
        self.monitor_index = self._selected_monitor
        self.accept()


class PostReelDialog(QDialog):
    def __init__(self, parent=None, post_reel=False, post_image=False, video_path="", image_path="", hashtag="", note="",
                 post_reel_count=1, random_video=False, move_to_used=False, post_wait=1):
        super().__init__(parent)
        self.post_reel = post_reel
        self.post_image = bool(post_image)
        self.video_path = video_path
        self.image_path = image_path
        self.hashtag = hashtag
        self.note = note
        self.post_reel_count = int(post_reel_count)
        self.random_video = bool(random_video)
        self.move_to_used = bool(move_to_used)
        self.post_wait = int(post_wait)
        self.config = {}
        self.setWindowTitle("\U0001F3AC Post Reel Settings")
        self.resize(1200, 600)
        self.setStyleSheet("QGroupBox { padding: 6px 10px 8px; margin-top: 12px; }")
        layout = QVBoxLayout(self)
        layout.setSpacing(8)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)

        action_grp = QGroupBox("Execution & Queue")
        action_layout = QHBoxLayout(action_grp)
        self._post_reel_cb = QCheckBox("Enable Post Reel")
        self._post_reel_cb.setChecked(bool(post_reel))
        action_layout.addWidget(self._post_reel_cb)
        action_layout.addSpacing(20)
        self._post_image_cb = QCheckBox("Enable Post Image")
        self._post_image_cb.setChecked(bool(post_image))
        action_layout.addWidget(self._post_image_cb)
        action_layout.addSpacing(20)
        action_layout.addWidget(QLabel("Videos / Page:"))
        self._post_reel_count_spin = QSpinBox()
        self._post_reel_count_spin.setRange(1, 5)
        self._post_reel_count_spin.setValue(max(1, min(5, int(post_reel_count))))
        self._post_reel_count_spin.setFixedWidth(70)
        action_layout.addWidget(self._post_reel_count_spin)
        action_layout.addSpacing(20)
        action_layout.addWidget(QLabel("Wait / Post:"))
        self._post_wait_spin = QSpinBox()
        self._post_wait_spin.setRange(1, 10)
        self._post_wait_spin.setValue(max(1, min(10, int(post_wait))))
        self._post_wait_spin.setFixedWidth(70)
        action_layout.addWidget(self._post_wait_spin)
        action_layout.addStretch()
        layout.addWidget(action_grp)

        content_grp = QGroupBox("Content & Folders")
        content_layout = QVBoxLayout(content_grp)
        content_layout.setSpacing(8)

        video_row = QHBoxLayout()
        video_row.addWidget(QLabel("Path video:"))
        self._video_edit = QLineEdit(self.video_path)
        self._video_edit.setPlaceholderText("Select video folder...")
        video_row.addWidget(self._video_edit)
        video_browse = QPushButton("Browse")
        video_browse.clicked.connect(self._browse_video)
        video_row.addWidget(video_browse)
        content_layout.addLayout(video_row)

        image_row = QHBoxLayout()
        image_row.addWidget(QLabel("Path image:"))
        self._image_edit = QLineEdit(self.image_path)
        self._image_edit.setPlaceholderText("Select image folder...")
        image_row.addWidget(self._image_edit)
        image_browse = QPushButton("Browse")
        image_browse.clicked.connect(self._browse_image)
        image_row.addWidget(image_browse)
        content_layout.addLayout(image_row)

        opt_row = QHBoxLayout()
        self._random_video_cb = QCheckBox("Random video")
        self._random_video_cb.setChecked(bool(random_video))
        opt_row.addWidget(self._random_video_cb)
        self._move_used_cb = QCheckBox("Move posted video to usedvideo folder")
        self._move_used_cb.setChecked(bool(move_to_used))
        opt_row.addWidget(self._move_used_cb)
        opt_row.addStretch()
        content_layout.addLayout(opt_row)

        hashtag_row = QHBoxLayout()
        hashtag_label = QLabel("Hashtag:")
        hashtag_label.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        hashtag_row.addWidget(hashtag_label)
        self._hashtag_edit = QTextEdit()
        self._hashtag_edit.setAcceptRichText(False)
        self._hashtag_edit.setFixedHeight(64)
        self._hashtag_edit.setPlaceholderText("#reels #viral #trending")
        self._hashtag_edit.setPlainText(str(self.hashtag or ""))
        hashtag_row.addWidget(self._hashtag_edit)
        self.hashtag_input = self._hashtag_edit
        content_layout.addLayout(hashtag_row)

        note_row = QHBoxLayout()
        note_label = QLabel("Note:")
        note_label.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        note_row.addWidget(note_label)
        self._note_edit = QTextEdit()
        self._note_edit.setAcceptRichText(False)
        self._note_edit.setFixedHeight(64)
        self._note_edit.setPlaceholderText("Internal note only (not posted with reel)...")
        self._note_edit.setPlainText(str(self.note or ""))
        note_row.addWidget(self._note_edit)
        self.note_input = self._note_edit
        content_layout.addLayout(note_row)

        layout.addWidget(content_grp)
        layout.addStretch()

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)
        save_btn = QPushButton("Save Settings")
        save_btn.clicked.connect(self._on_save)
        btn_row.addWidget(save_btn)
        layout.addLayout(btn_row)

    def _browse_video(self):
        path = QFileDialog.getExistingDirectory(self, "Select video folder", self._video_edit.text().strip())
        if path:
            self._video_edit.setText(path)

    def _browse_image(self):
        path = QFileDialog.getExistingDirectory(self, "Select image folder", self._image_edit.text().strip())
        if path:
            self._image_edit.setText(path)

    def get_config(self):
        return {
            "post_reel": self._post_reel_cb.isChecked(),
            "post_image": self._post_image_cb.isChecked(),
            "path_video": self._video_edit.text().strip(),
            "path_image": self._image_edit.text().strip(),
            "hashtag": self._hashtag_edit.toPlainText().strip(),
            "note": self._note_edit.toPlainText().strip(),
            "post_reel_count": self._post_reel_count_spin.value(),
            "random_video": self._random_video_cb.isChecked(),
            "move_to_used": self._move_used_cb.isChecked(),
            "post_wait": self._post_wait_spin.value(),
        }

    def load_config(self, cfg=None):
        cfg = dict(cfg or {})
        self._post_reel_cb.setChecked(bool(cfg.get("post_reel", False)))
        self._post_image_cb.setChecked(bool(cfg.get("post_image", False)))
        self._video_edit.setText(str(cfg.get("path_video", "") or ""))
        self._image_edit.setText(str(cfg.get("path_image", "") or ""))
        self._hashtag_edit.setPlainText(str(cfg.get("hashtag", "") or ""))
        self._note_edit.setPlainText(str(cfg.get("note", "") or ""))
        self._post_reel_count_spin.setValue(max(1, min(5, int(cfg.get("post_reel_count", 1) or 1))))
        self._random_video_cb.setChecked(bool(cfg.get("random_video", False)))
        self._move_used_cb.setChecked(bool(cfg.get("move_to_used", False)))
        self._post_wait_spin.setValue(max(1, min(10, int(cfg.get("post_wait", 1) or 1))))

    def _on_save(self):
        self.config = self.get_config()
        self.post_reel = self.config["post_reel"]
        self.post_image = self.config["post_image"]
        self.video_path = self.config["path_video"]
        self.image_path = self.config["path_image"]
        self.hashtag = self.config["hashtag"]
        self.note = self.config["note"]
        self.post_reel_count = self.config["post_reel_count"]
        self.random_video = self.config["random_video"]
        self.move_to_used = self.config["move_to_used"]
        self.post_wait = self.config["post_wait"]
        self.accept()


class CreateAccountDialog(QDialog):
    def __init__(self, parent=None, num_browsers=4, num_loops=1, language="English",
                 password_mode="Random", manual_password="", browser_mode="Chrome",
                 registration_mode="Phone", country="Khmer", fix_phone=False,
                 custom_prefix="", random_digits=6, email_domains=None):
        super().__init__(parent)
        self.num_browsers = num_browsers
        self.num_loops = num_loops
        self.language = language
        self.password_mode = password_mode
        self.manual_password = manual_password
        self.browser_mode = browser_mode
        self.registration_mode = registration_mode
        self.country = country
        self.fix_phone = fix_phone
        self.custom_prefix = custom_prefix
        self.random_digits = random_digits
        self.email_domains = email_domains or {"hotmail": False, "gmail": False, "yahoo": False, "yandex": False}
        self.setWindowTitle("\U0001F4E5 Create Account Settings")
        self.resize(1200, 600)
        self.setStyleSheet("QGroupBox { padding: 6px 10px 8px; margin-top: 12px; }")
        layout = QVBoxLayout(self)
        layout.setSpacing(8)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)

        general_grp = QGroupBox("General")
        general_layout = QVBoxLayout(general_grp)
        general_layout.setSpacing(8)

        row1 = QHBoxLayout()
        row1.addWidget(QLabel("Browsers:"))
        self.browser_count_combo = QComboBox()
        self.browser_count_combo.addItems([str(i) for i in range(1, 51)])
        self.browser_count_combo.setCurrentText(str(self.num_browsers))
        self.browser_count_combo.setFixedWidth(70)
        row1.addWidget(self.browser_count_combo)
        row1.addSpacing(20)
        row1.addWidget(QLabel("Loops:"))
        self.loop_count_combo = QComboBox()
        self.loop_count_combo.addItems([str(i) for i in range(1, 301)])
        self.loop_count_combo.setCurrentText(str(self.num_loops))
        self.loop_count_combo.setFixedWidth(70)
        row1.addWidget(self.loop_count_combo)
        row1.addStretch()
        general_layout.addLayout(row1)
        layout.addWidget(general_grp)

        lang_grp = QGroupBox("Language")
        lang_layout = QHBoxLayout(lang_grp)
        self._lang_var = self.language
        self._lang_cbs = {}
        for lang_name in ["English", "Khmer", "Thai", "Khmer_English"]:
            cb = QCheckBox(lang_name)
            cb.setChecked(lang_name == self._lang_var)
            cb.toggled.connect(lambda checked, ln=lang_name: self._set_language(ln))
            self._lang_cbs[lang_name] = cb
            lang_layout.addWidget(cb)
        lang_layout.addStretch()
        layout.addWidget(lang_grp)

        pw_grp = QGroupBox("Password")
        pw_layout = QVBoxLayout(pw_grp)
        pw_row = QHBoxLayout()
        self._pw_random_cb = QCheckBox("Random")
        self._pw_random_cb.setChecked(self.password_mode == "Random")
        self._pw_random_cb.toggled.connect(lambda checked: self._set_pw_mode("Random" if checked else "Manual"))
        pw_row.addWidget(self._pw_random_cb)
        self._pw_manual_cb = QCheckBox("Custom")
        self._pw_manual_cb.setChecked(self.password_mode == "Manual")
        self._pw_manual_cb.toggled.connect(lambda checked: self._set_pw_mode("Manual" if checked else "Random"))
        pw_row.addWidget(self._pw_manual_cb)
        self._pw_manual_input = QLineEdit(self.manual_password)
        self._pw_manual_input.setPlaceholderText("Enter password...")
        self._pw_manual_input.setEnabled(self.password_mode == "Manual")
        self._pw_manual_input.setFixedWidth(220)
        pw_row.addWidget(self._pw_manual_input)
        pw_row.addStretch()
        pw_layout.addLayout(pw_row)
        layout.addWidget(pw_grp)

        browser_grp = QGroupBox("Browser Mode")
        browser_layout = QHBoxLayout(browser_grp)
        self._browser_var = self.browser_mode
        self._browser_cbs = {}
        for mode_name in ["Chrome", "Hide"]:
            cb = QCheckBox(mode_name)
            cb.setChecked(mode_name == self._browser_var)
            cb.toggled.connect(lambda checked, mn=mode_name: self._set_browser_mode(mn))
            self._browser_cbs[mode_name] = cb
            browser_layout.addWidget(cb)
        browser_layout.addStretch()
        layout.addWidget(browser_grp)

        reg_grp = QGroupBox("Registration Mode")
        reg_layout = QVBoxLayout(reg_grp)
        reg_layout.setSpacing(8)

        reg_row = QHBoxLayout()
        self._reg_var = self.registration_mode
        self._reg_cbs = {}
        for mode_name in ["Phone", "Email"]:
            cb = QCheckBox(mode_name)
            cb.setChecked(mode_name == self._reg_var)
            cb.toggled.connect(lambda checked, mn=mode_name: self._set_reg_mode(mn))
            self._reg_cbs[mode_name] = cb
            reg_row.addWidget(cb)
        reg_row.addSpacing(20)
        reg_row.addWidget(QLabel("Country:"))
        self._country_combo = QComboBox()
        self._country_combo.addItems(["Khmer", "USA", "Thai"])
        self._country_combo.setCurrentText(self.country)
        self._country_combo.setFixedWidth(100)
        self._country_combo.setEnabled(self.registration_mode == "Phone")
        reg_row.addWidget(self._country_combo)
        reg_row.addStretch()
        reg_layout.addLayout(reg_row)

        phone_row = QHBoxLayout()
        self._fix_phone_cb = QCheckBox("Fix Phone")
        self._fix_phone_cb.setChecked(self.fix_phone)
        self._fix_phone_cb.toggled.connect(self._on_fix_phone_toggled)
        phone_row.addWidget(self._fix_phone_cb)
        phone_row.addSpacing(10)
        phone_row.addWidget(QLabel("Prefix:"))
        self._prefix_input = QLineEdit(self.custom_prefix)
        self._prefix_input.setFixedWidth(80)
        self._prefix_input.setEnabled(self.fix_phone)
        phone_row.addWidget(self._prefix_input)
        phone_row.addSpacing(10)
        phone_row.addWidget(QLabel("Digits:"))
        self._digits_input = QSpinBox()
        self._digits_input.setRange(1, 15)
        self._digits_input.setValue(self.random_digits)
        self._digits_input.setFixedWidth(60)
        self._digits_input.setEnabled(self.fix_phone)
        phone_row.addWidget(self._digits_input)
        phone_row.addStretch()
        reg_layout.addLayout(phone_row)

        email_row = QHBoxLayout()
        email_row.addWidget(QLabel("Domains:"))
        self._email_hotmail_cb = QCheckBox("Hotmail")
        self._email_hotmail_cb.setChecked(self.email_domains.get("hotmail", False))
        self._email_hotmail_cb.setEnabled(self.registration_mode == "Email")
        email_row.addWidget(self._email_hotmail_cb)
        self._email_gmail_cb = QCheckBox("Gmail")
        self._email_gmail_cb.setChecked(self.email_domains.get("gmail", False))
        self._email_gmail_cb.setEnabled(self.registration_mode == "Email")
        email_row.addWidget(self._email_gmail_cb)
        self._email_yahoo_cb = QCheckBox("Yahoo")
        self._email_yahoo_cb.setChecked(self.email_domains.get("yahoo", False))
        self._email_yahoo_cb.setEnabled(self.registration_mode == "Email")
        email_row.addWidget(self._email_yahoo_cb)
        self._email_yandex_cb = QCheckBox("Yandex")
        self._email_yandex_cb.setChecked(self.email_domains.get("yandex", False))
        self._email_yandex_cb.setEnabled(self.registration_mode == "Email")
        email_row.addWidget(self._email_yandex_cb)
        email_row.addStretch()
        reg_layout.addLayout(email_row)

        hint_row = QHBoxLayout()
        hint_row.addWidget(QLabel("If no domain selected, random domain will be used"))
        hint_row.addStretch()
        reg_layout.addLayout(hint_row)

        layout.addWidget(reg_grp)
        layout.addStretch()

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)
        save_btn = QPushButton("Save")
        save_btn.clicked.connect(self._on_save)
        btn_row.addWidget(save_btn)
        layout.addLayout(btn_row)

    def _set_language(self, lang):
        self._lang_var = lang
        for name, cb in self._lang_cbs.items():
            cb.blockSignals(True)
            cb.setChecked(name == lang)
            cb.blockSignals(False)

    def _set_pw_mode(self, mode):
        self.password_mode = mode
        self._pw_random_cb.blockSignals(True)
        self._pw_manual_cb.blockSignals(True)
        self._pw_random_cb.setChecked(mode == "Random")
        self._pw_manual_cb.setChecked(mode == "Manual")
        self._pw_random_cb.blockSignals(False)
        self._pw_manual_cb.blockSignals(False)
        self._pw_manual_input.setEnabled(mode == "Manual")

    def _set_browser_mode(self, mode):
        self._browser_var = mode
        for name, cb in self._browser_cbs.items():
            cb.blockSignals(True)
            cb.setChecked(name == mode)
            cb.blockSignals(False)

    def _set_reg_mode(self, mode):
        self._reg_var = mode
        for name, cb in self._reg_cbs.items():
            cb.blockSignals(True)
            cb.setChecked(name == mode)
            cb.blockSignals(False)
        is_phone = mode == "Phone"
        self._country_combo.setEnabled(is_phone)
        self._fix_phone_cb.setEnabled(not is_phone)
        self._prefix_input.setEnabled(not is_phone and self._fix_phone_cb.isChecked())
        self._digits_input.setEnabled(not is_phone and self._fix_phone_cb.isChecked())
        self._email_hotmail_cb.setEnabled(not is_phone)
        self._email_gmail_cb.setEnabled(not is_phone)
        self._email_yahoo_cb.setEnabled(not is_phone)
        self._email_yandex_cb.setEnabled(not is_phone)

    def _on_fix_phone_toggled(self, checked):
        self._prefix_input.setEnabled(checked)
        self._digits_input.setEnabled(checked)
        if checked:
            self._country_combo.setEnabled(False)
        else:
            self._country_combo.setEnabled(self._reg_var == "Phone")

    def _on_save(self):
        self.num_browsers = int(self.browser_count_combo.currentText())
        self.num_loops = int(self.loop_count_combo.currentText())
        self.language = self._lang_var
        self.browser_mode = self._browser_var
        self.registration_mode = self._reg_var
        self.country = self._country_combo.currentText()
        self.fix_phone = self._fix_phone_cb.isChecked()
        self.custom_prefix = self._prefix_input.text().strip()
        self.random_digits = self._digits_input.value()
        self.manual_password = self._pw_manual_input.text().strip()
        self.email_domains = {
            "hotmail": self._email_hotmail_cb.isChecked(),
            "gmail": self._email_gmail_cb.isChecked(),
            "yahoo": self._email_yahoo_cb.isChecked(),
            "yandex": self._email_yandex_cb.isChecked(),
        }
        self.accept()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    icon_path = os.path.join(os.path.dirname(__file__), "images", "logo.ico")
    if os.path.exists(icon_path):
        app.setWindowIcon(QIcon(icon_path))
    form = DataEntryForm()
    form._apply_theme()
    form.show()
    sys.exit(app.exec())
