"""Read "Your primary location" from the Facebook Privacy Center location page.

Page: https://www.facebook.com/privacy/guide/location/?entry_point=privacy_center_home
It shows a line like:  "Your primary location: Phnom Penh, Phnom Penh"
The value is stored in the account row as ``entry["Primary location"]``.
"""
import os
import re
import shutil
import tempfile
import time

from PySide6.QtCore import QMetaObject, QObject, Qt, Signal, Slot
from selenium import webdriver
from selenium.common.exceptions import TimeoutException, WebDriverException
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By

from system.logic.browser import DEVICE_DIR, DRIVER_PATH, random_line
from system.logic.chrome_option import build_chrome_options, position_window
from system.logic.get_page import inject_cookies
from system.logic.ip_geo import apply_ip_geo_cdp, get_ip_geo

PRIMARY_LOCATION_URL = (
    "https://www.facebook.com/privacy/guide/location/?entry_point=privacy_center_home"
)
STATUS_TAG = "[LOCATION]"

_PRIMARY_RE = re.compile(r"primary\s+location\s*[:\-\u2013\u2014]\s*([^\n\r]+)", re.IGNORECASE)
_LOCATION_LABEL_XPATH = (
    "//*[contains(translate(text(), 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', "
    "'abcdefghijklmnopqrstuvwxyz'), 'primary location')]"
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


def _clean_location(value):
    text = re.sub(r"\s+", " ", str(value or "")).strip(" \t:-\u2013\u2014")
    for tail in ("only you can see this.", "only you can see this"):
        if text.lower().endswith(tail):
            text = text[: -len(tail)].strip(" :-\u2013\u2014")
    return text[:120]


def parse_primary_location(text):
    """Extract the value after 'Your primary location:' from page text."""
    match = _PRIMARY_RE.search(str(text or ""))
    return _clean_location(match.group(1)) if match else ""


def read_primary_location(driver, emit=None, stop_flag=None, timeout=25):
    """Open the privacy location page and return the primary-location text ('' if not found)."""
    def _log(msg):
        if emit is not None:
            try:
                emit(msg)
            except Exception:
                pass

    def _stopped():
        if stop_flag is None:
            return False
        try:
            return bool(stop_flag())
        except Exception:
            return False

    _log("Opening Privacy Center location page...")
    try:
        driver.set_page_load_timeout(45)
    except Exception:
        pass
    try:
        driver.get(PRIMARY_LOCATION_URL)
    except (TimeoutException, WebDriverException):
        try:
            driver.execute_script("window.stop();")
        except Exception:
            pass

    deadline = time.time() + max(5.0, float(timeout or 0))
    value = ""
    while time.time() < deadline:
        if _stopped():
            break
        try:
            body = driver.find_element(By.TAG_NAME, "body").text or ""
        except Exception:
            body = ""
        value = parse_primary_location(body)
        if value:
            return value
        # Fallback: find the label element directly (text may be split over nodes).
        try:
            elements = driver.find_elements(By.XPATH, _LOCATION_LABEL_XPATH)
        except Exception:
            elements = []
        for el in elements[:6]:
            try:
                txt = str(el.get_attribute("textContent") or "").strip()
            except Exception:
                continue
            if not txt:
                continue
            candidate = parse_primary_location(txt)
            if not candidate and ":" in txt:
                candidate = _clean_location(txt.split(":", 1)[1])
            if candidate:
                return candidate
        time.sleep(1.0)
    return value


class PrimaryLocationWorker(QObject):
    """Opens the account in Chrome, reads Primary location and reports it back."""

    finished = Signal()
    error = Signal(str)
    progress = Signal(str, int)
    result = Signal(object)
    driver_ready = Signal(object)

    def __init__(self, entry, data_idx=0, visual_row=0, monitor_index=0, chrome_config=None, grid_index=0):
        super().__init__()
        self.entry = entry if isinstance(entry, dict) else {}
        self.data_idx = data_idx
        self._visual_row = int(visual_row or 0)
        self._monitor_index = monitor_index
        self._chrome_config = dict(chrome_config or {})
        self._grid_index = grid_index
        self.driver = None
        self._profile_dir = None
        self._stop_flag = False

    def _emit_status(self, msg):
        self.progress.emit(_tag_status(msg), self._visual_row)

    def stop(self):
        self._stop_flag = True
        if self.driver is not None:
            QMetaObject.invokeMethod(self, "_quit_driver", Qt.ConnectionType.QueuedConnection)

    @Slot()
    def _quit_driver(self):
        drv = self.driver
        self.driver = None
        if drv is not None:
            try:
                drv.quit()
            except Exception:
                pass
        if self._profile_dir:
            path = self._profile_dir
            self._profile_dir = None
            shutil.rmtree(path, ignore_errors=True)

    def run(self):
        try:
            cookie_raw = str(self.entry.get("Cookie", "") or "").strip()
            if not cookie_raw:
                self.error.emit("No cookie data for this account.")
                return
            self._emit_status("Opening browser...")
            self._profile_dir = tempfile.mkdtemp(prefix="fb_ploc_")
            ua = str(self.entry.get("User-Agents", "") or "").strip() or random_line(
                os.path.join(DEVICE_DIR, "chrome_user-agents.txt")
            )
            if ua:
                self.entry["User-Agents"] = ua
            ip_geo = get_ip_geo()
            lang = (ip_geo or {}).get("locale") or random_line(os.path.join(DEVICE_DIR, "languages.txt"))
            timezone = (ip_geo or {}).get("timezone") or random_line(os.path.join(DEVICE_DIR, "timezones.txt"))
            options = build_chrome_options(
                user_data_dir=self._profile_dir,
                ua=ua,
                lang=lang,
                timezone=timezone,
                scale_factor=self._chrome_config.get("scale_factor", "0.7"),
            )
            self.driver = webdriver.Chrome(
                service=Service(executable_path=DRIVER_PATH), options=options
            )
            try:
                self.driver_ready.emit(self.driver)
            except Exception:
                pass
            try:
                self.driver.set_page_load_timeout(45)
            except Exception:
                pass
            apply_ip_geo_cdp(self.driver, ip_geo)
            inject_cookies(self.driver, cookie_raw, log=self._emit_status,
                           stop_flag=lambda: self._stop_flag)
            if self._stop_flag:
                return
            try:
                position_window(
                    self.driver,
                    self._grid_index,
                    grid_columns=int(self._chrome_config.get("grid_columns", 4)),
                    monitor_index=self._monitor_index,
                    fit_mode=self._chrome_config.get("fit_mode"),
                    min_window_width=self._chrome_config.get("min_window_width"),
                )
            except Exception:
                pass
            value = read_primary_location(
                self.driver, emit=self._emit_status, stop_flag=lambda: self._stop_flag
            )
            if value:
                self.entry["Primary location"] = value
                self._emit_status(f"Primary location: {value}")
            else:
                self._emit_status("Primary location not found")
            try:
                self.result.emit({
                    "data_idx": self.data_idx,
                    "location": value,
                    "uid": str(self.entry.get("UID", "") or ""),
                })
            except Exception:
                pass
        except Exception:
            import traceback
            try:
                self.error.emit(traceback.format_exc())
            except Exception:
                pass
        finally:
            try:
                self._quit_driver()
            except Exception:
                pass
            self.finished.emit()
