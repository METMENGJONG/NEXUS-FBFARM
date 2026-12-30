import json
import os
import random
import re
import sys
import tempfile
import time
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from system.logic.chrome_option import build_chrome_options, position_window, DEFAULT_SCALE_FACTOR, DEFAULT_GRID_COLUMNS, DEFAULT_FIT_MODE, get_chrome_option
from system.logic.ip_geo import get_ip_geo, apply_ip_geo_cdp


def _is_frozen():
    return bool(getattr(sys, "frozen", False) or globals().get("__compiled__"))


def _app_base_dir():
    if _is_frozen():
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def _resource_base_dir():
    return os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


RESOURCE_BASE_DIR = _resource_base_dir()
APP_BASE_DIR = _app_base_dir()
BASE_DIR = APP_BASE_DIR
SYSTEM_DIR = os.path.join(APP_BASE_DIR, "system")
RESOURCE_SYSTEM_DIR = os.path.join(RESOURCE_BASE_DIR, "system")
APP_DRIVER_PATH = os.path.join(SYSTEM_DIR, "driver", "chromedriver.exe")
APP_DEVICE_DIR = os.path.join(SYSTEM_DIR, "device_info")
RESOURCE_DEVICE_DIR = os.path.join(RESOURCE_SYSTEM_DIR, "device_info")
RESOURCE_DRIVER_PATH = os.path.join(RESOURCE_SYSTEM_DIR, "driver", "chromedriver.exe")


def resolve_driver_path():
    # Prefer writable app-dir driver (can be updated), then bundled resource.
    for path in (APP_DRIVER_PATH, RESOURCE_DRIVER_PATH):
        if path and os.path.exists(path):
            return path
    return APP_DRIVER_PATH


def resolve_device_dir():
    for path in (APP_DEVICE_DIR, RESOURCE_DEVICE_DIR):
        if path and os.path.isdir(path):
            return path
    return APP_DEVICE_DIR


DRIVER_PATH = resolve_driver_path()
DEVICE_DIR = resolve_device_dir()


def random_line(path):
    candidates = [path]
    base = os.path.basename(str(path or ""))
    if base:
        for root in (resolve_device_dir(), DEVICE_DIR, RESOURCE_DEVICE_DIR):
            if root:
                candidates.append(os.path.join(root, base))
    seen = set()
    for p in candidates:
        if not p or p in seen:
            continue
        seen.add(p)
        if not os.path.exists(p):
            continue
        try:
            with open(p, "r", encoding="utf-8") as f:
                lines = [l.strip() for l in f if l.strip()]
            if lines:
                return random.choice(lines)
        except Exception:
            continue
    return ""


def is_placeholder_facebook_name(name):
    val = re.sub(r"^\(\d+\)\s*", "", (name or "").strip())
    val = val.split(" | ")[0].strip(" -–")
    low = val.lower()
    if not low or low in {"facebook", "log in", "log into facebook", "home", "feed", "profile"}:
        return True
    if low.endswith("facebook") and len(low.split()) <= 3:
        return True
    return False


def read_facebook_name(driver):
    """Read the logged-in Facebook account display name from the current page."""
    try:
        url = (driver.current_url or "").lower()
        if any(m in url for m in ("checkpoint", "/login", "login?", "recover", "security check")):
            return ""
    except Exception:
        return ""

    invalid = {"facebook", "log in", "log into facebook", "facebook | log in", "home", "feed", "profile"}

    def _clean(val):
        val = (val or "").strip()
        val = re.sub(r"^\(\d+\)\s*", "", val)
        if " | " in val:
            val = val.split(" | ")[0].strip()
        val = val.strip(" -–")
        if not val or val.lower() in invalid:
            return ""
        if val.lower().endswith("facebook") and len(val.lower().split()) <= 3:
            return ""
        return val

    try:
        name = _clean(driver.title)
        if name:
            return name
    except Exception:
        pass

    try:
        html = driver.page_source or ""
        for pat in (
            r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)["\']',
            r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:title["\']',
        ):
            m = re.search(pat, html, re.I)
            if m:
                name = _clean(m.group(1))
                if name:
                    return name
    except Exception:
        pass

    try:
        for el in driver.find_elements(By.CSS_SELECTOR, "[aria-label]"):
            label = (el.get_attribute("aria-label") or "").strip()
            if label.endswith("'s Timeline") or label.endswith("'s Profile"):
                name = _clean(label.rsplit("'s ", 1)[0])
                if name:
                    return name
    except Exception:
        pass

    try:
        lines = [l.strip() for l in (driver.find_element(By.TAG_NAME, "body").text or "").splitlines() if l.strip()]
        skip_patterns = (
            "number of unread notifications", "add to story", "edit profile",
            "create a post", "friends", "groups", "watch", "marketplace",
            "get more out of facebook", "update your profile", "personal details",
            "highlights", "see all", "menu", "notifications", "log in",
        )
        for i, line in enumerate(lines[:25]):
            low = line.lower()
            if low in invalid or low.isdigit() or any(p in low for p in skip_patterns):
                continue
            name = _clean(line)
            if name and len(name) < 80 and not name.lower().startswith(("remember", "forgot", "sign up")):
                return name
    except Exception:
        pass
    return ""


def extract_friend_count(driver):
    if driver is None:
        return ""

    bad_markers = ("checkpoint", "/login", "login?", "login.php", "recover", "disabled", "security check")

    def _current_url():
        try:
            return str(driver.current_url or "").lower()
        except Exception:
            return ""

    def _is_bad_url(url):
        return any(m in url for m in bad_markers)

    def _clean_count(val):
        val = re.sub(r"[^0-9.,kKmMbB]", "", (val or ""))
        if not val or not re.fullmatch(r"\d[\d,.]*[KkMmBb]?", val):
            return ""
        return val

    def _match_text(text):
        text = re.sub(r"\s+", " ", (text or "").replace("\xa0", " ")).strip()
        if not text or len(text) > 40:
            return ""
        patterns = (
            r"^\s*([\d][\d,.]*(?:\s*[KkMmBb])?)\s+friends\s*$",
            r"^\s*(?:all\s+)?friends\s*[:：\-·•]*\s*([\d][\d,.]*(?:\s*[KkMmBb])?)\s*$",
        )
        for pat in patterns:
            m = re.fullmatch(pat, text, re.I)
            if m:
                return _clean_count(m.group(1))
        return ""

    def _from_dom():
        try:
            candidates = driver.execute_script(
                """
                const out = [];
                document.querySelectorAll('a[href*="sk=friends"], a[href*="/friends?"], a[role="tab"]').forEach(el => {
                    const t = (el.innerText || el.textContent || '').trim();
                    if (t && t.length <= 40) out.push(t);
                });
                document.querySelectorAll('span, a, div, strong').forEach(el => {
                    if (el.children.length > 2) return;
                    const t = (el.innerText || el.textContent || '').trim();
                    if (t && t.length <= 40 && /friends/i.test(t) && /\\d/.test(t)) out.push(t);
                });
                return out;
                """
            ) or []
            for text in candidates:
                val = _match_text(text)
                if val:
                    return val
        except Exception:
            pass
        try:
            links = driver.find_elements(
                By.CSS_SELECTOR,
                'a[href*="sk=friends"], a[href*="/friends?"]',
            )
        except Exception:
            links = []
        for el in links or []:
            try:
                val = _match_text(el.text or "")
                if val:
                    return val
            except Exception:
                continue
        try:
            body = driver.find_element(By.TAG_NAME, "body").text or ""
            for line in body.splitlines():
                val = _match_text(line)
                if val:
                    return val
        except Exception:
            pass
        try:
            src = driver.page_source or ""
            for pat in (
                r'"friends_count"\s*:\s*(?:\{\s*"value"\s*:\s*)?(\d+)',
                r'"friend_count"\s*:\s*(?:\{\s*"value"\s*:\s*)?(\d+)',
                r'"friendCount"\s*:\s*(?:\{\s*"value"\s*:\s*)?(\d+)',
            ):
                m = re.search(pat, src)
                if m:
                    return _clean_count(m.group(1))
        except Exception:
            pass
        return ""

    try:
        url = _current_url()
        if _is_bad_url(url):
            return ""
        is_profile = "profile.php" in url or url.rstrip("/").endswith("/me") or "/friends" in url
        if is_profile:
            val = _from_dom()
            if val:
                return val

        try:
            driver.get("https://www.facebook.com/me")
            time.sleep(2)
        except Exception:
            try:
                driver.execute_script("window.stop();")
            except Exception:
                pass
            time.sleep(1)

        url = _current_url()
        if _is_bad_url(url):
            return ""
        return _from_dom()
    except Exception:
        return ""


def normalize_2fa_secret(secret):
    secret = (secret or "").strip()
    if secret.lower().startswith("otpauth://"):
        from urllib.parse import parse_qs, urlparse
        secret = parse_qs(urlparse(secret).query).get("secret", [""])[0]
    return re.sub(r"[\s\-]+", "", secret).upper()


class BrowserOpener:
    def __init__(self):
        self.profile_dir = None
        self.driver = None

    def open_account(self, entry, idx=0, grid_columns=None, scale_factor=None):
        if grid_columns is None:
            grid_columns = get_chrome_option("grid_columns", DEFAULT_GRID_COLUMNS)
        if scale_factor is None:
            scale_factor = get_chrome_option("scale_factor", DEFAULT_SCALE_FACTOR)
        cookie_raw = entry.get("Cookie", "").strip()
        if not cookie_raw:
            raise ValueError("No cookie data for this account.")
        used_ua = None

        self.profile_dir = tempfile.mkdtemp(prefix="fb_profile_")

        ua = entry.get("User-Agents", "").strip() or random_line(os.path.join(DEVICE_DIR, "chrome_user-agents.txt"))
        if ua:
            used_ua = ua

        ip_geo = get_ip_geo()
        lang = (ip_geo or {}).get("locale") or random_line(os.path.join(DEVICE_DIR, "languages.txt"))
        timezone = (ip_geo or {}).get("timezone") or random_line(os.path.join(DEVICE_DIR, "timezones.txt"))

        geo = random_line(os.path.join(DEVICE_DIR, "geolocations.txt"))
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

        vendor = random_line(os.path.join(DEVICE_DIR, "webgl_vendors.txt"))
        renderer = random_line(os.path.join(DEVICE_DIR, "webgl_renderers.txt"))
        if vendor or renderer:
            webgl_prefs = {
                "webgl.vendor": vendor or "",
                "webgl.renderer": renderer or "",
            }
            webgl_prefs.update(prefs)
            prefs = webgl_prefs

        options = build_chrome_options(
            user_data_dir=self.profile_dir,
            ua=ua,
            lang=lang,
            timezone=timezone,
            scale_factor=scale_factor,
            webgl_renderer=renderer,
            webgl_vendor=vendor,
            prefs=prefs if prefs else None,
        )

        service = Service(executable_path=resolve_driver_path())
        self.driver = webdriver.Chrome(service=service, options=options)
        self.driver.get("https://facebook.com")
        time.sleep(1)

        from system.logic.get_page import inject_cookies as _inject_cookies
        _inject_cookies(self.driver, cookie_raw, log=print)

        self.driver.get("https://facebook.com")
        self.position_window(idx, grid_columns)
        return used_ua

    def position_window(self, index, grid_columns=None, monitor_index=None, fit_mode=None):
        if grid_columns is None:
            grid_columns = get_chrome_option("grid_columns", DEFAULT_GRID_COLUMNS)
        if monitor_index is None:
            monitor_index = get_chrome_option("monitor_index", 0)
        if fit_mode is None:
            fit_mode = get_chrome_option("fit_mode", DEFAULT_FIT_MODE)
        position_window(self.driver, index, grid_columns, monitor_index, fit_mode)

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
