import base64
import binascii
import json
import os
import random
import re
import shutil
import tempfile
import threading
import time

import requests
from PySide6.QtCore import QObject, Signal, Slot
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.common.exceptions import TimeoutException, WebDriverException

from system.logic.browser import DRIVER_PATH, resolve_driver_path
from system.logic.captcha_yshshopmails import solve_282_captcha
from system.logic.ip_geo import get_ip_geo, apply_ip_geo_cdp
from system.logic.get_page import inject_cookies
from system.logic.reg_fast import (
    UA_URL as REG_FAST_UA_URL,
    random_geolocation,
    random_timezone,
)

STATUS_TAG = "[UNLOCK 282]"


def _tag_status(msg):
    text = str(msg or "").strip()
    if not text:
        return ""
    if text.startswith("["):
        end = text.find("]")
        if 0 < end <= 16:
            text = text[end + 1:].strip()
    return f"{STATUS_TAG} {text}" if text else ""


DEFAULT_UNLOCK_282_UA_URL = REG_FAST_UA_URL
MOBILE_FACEBOOK_URL = "https://m.facebook.com/?locale=en_US"
MOBILE_CHECKPOINT_URL = "https://m.facebook.com/checkpoint/?locale=en_US"
REG_FAST_GRID_COLUMNS = 5
REG_FAST_WINDOW_SIZE = (291, 460)
REG_FAST_APP_URL = "https://m.facebook.com/"
ENGLISH_ACCEPT_LANGUAGE = "en-US,en;q=0.9"

FALLBACK_MOBILE_UAS = [
    "Mozilla/5.0 (Linux; Android 14; SM-S928B) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.6778.135 Mobile Safari/537.36",
    "Mozilla/5.0 (Linux; Android 14; Pixel 8 Pro) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.6723.86 Mobile Safari/537.36",
    "Mozilla/5.0 (Linux; Android 13; SM-G991B) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/129.0.6668.100 Mobile Safari/537.36",
    "Mozilla/5.0 (Linux; Android 14; 23127PN0CG) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.6778.200 Mobile Safari/537.36",
    "Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.6613.146 Mobile Safari/537.36",
    "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1",
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_6 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.6 Mobile/15E148 Safari/604.1",
]

BODY_282_MARKERS = (
    "we noticed something unusual",
    "unusual activity",
    "temporarily locked",
    "account is temporarily locked",
    "your account has been locked",
    "account locked",
    "confirm your identity",
    "confirm you're human",
    "confirm you are human",
    "enter the code from the image",
    "enter the text you see",
    "security check to confirm",
    "checkpoint required",
    "you need to complete a security check",
    "solve this puzzle",
)

BODY_HARD_LOCK_MARKERS = (
    "we noticed something unusual",
    "unusual activity",
    "temporarily locked",
    "account is temporarily locked",
    "your account has been locked",
    "confirm your identity",
    "confirm you're human",
    "confirm you are human",
    "enter the code from the image",
    "enter the text you see",
    "security check to confirm",
)

CONTINUE_LABELS = (
    "continue", "next", "get started", "take action", "confirm", "ok", "verify", "submit", "done",
)
SUBMIT_LABELS = (
    "submit", "continue", "verify", "confirm", "next", "ok", "done", "log in", "login",
)

APPEAL_SUBMITTED_MARKERS = (
    "you submitted an appeal",
    "submitted an appeal",
    "check back here for the result",
    "it usually takes us about an hour to review",
    "appeal submitted",
    "appeal has been submitted",
    "your appeal is being reviewed",
    "we're reviewing your appeal",
)

ALLOWED_UPLOAD_EXTS = (".png", ".jpg", ".jpeg", ".webp")

_UA_CACHE_LOCK = threading.Lock()
_UA_CACHE = {"url": "", "uas": [], "ts": 0.0}
_UA_CACHE_TTL = 3600
_UA_DISK_CACHE = os.path.join(tempfile.gettempdir(), "nexus_282_mobile_ua_cache.json")

_CHROME_FETCH_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def _is_mobile_ua(ua):
    low = str(ua or "").lower()
    if not low.startswith("mozilla/"):
        return False
    if "mobile" in low or "iphone" in low or "ipod" in low:
        return True
    return "android" in low and "windows" not in low


def _filter_mobile_uas(lines):
    cleaned = [str(x).strip() for x in (lines or []) if str(x or "").strip()]
    mobile = [u for u in cleaned if _is_mobile_ua(u)]
    return mobile if mobile else cleaned


def fetch_mobile_user_agents(url=DEFAULT_UNLOCK_282_UA_URL, timeout=10):
    url = str(url or DEFAULT_UNLOCK_282_UA_URL).strip() or DEFAULT_UNLOCK_282_UA_URL
    try:
        timeout = max(3.0, min(20.0, float(timeout)))
    except (TypeError, ValueError):
        timeout = 10.0

    now = time.time()
    with _UA_CACHE_LOCK:
        if _UA_CACHE["uas"] and _UA_CACHE["url"] == url and (now - _UA_CACHE["ts"]) < _UA_CACHE_TTL:
            return list(_UA_CACHE["uas"])

    fetched = []
    try:
        resp = requests.get(url, timeout=timeout, headers={"User-Agent": _CHROME_FETCH_UA})
        if getattr(resp, "status_code", 200) == 200:
            text = getattr(resp, "text", "") or ""
            fetched = _filter_mobile_uas(text.splitlines())
    except Exception:
        fetched = []

    if fetched:
        with _UA_CACHE_LOCK:
            _UA_CACHE["url"] = url
            _UA_CACHE["uas"] = list(fetched)
            _UA_CACHE["ts"] = now
        try:
            with open(_UA_DISK_CACHE, "w", encoding="utf-8") as f:
                json.dump({"url": url, "ts": now, "uas": fetched[:500]}, f)
        except Exception:
            pass
        return list(fetched)

    with _UA_CACHE_LOCK:
        if _UA_CACHE["uas"]:
            return list(_UA_CACHE["uas"])

    try:
        if os.path.exists(_UA_DISK_CACHE):
            with open(_UA_DISK_CACHE, "r", encoding="utf-8") as f:
                cached = json.load(f)
            disk_uas = _filter_mobile_uas(cached.get("uas") or [])
            if disk_uas:
                with _UA_CACHE_LOCK:
                    _UA_CACHE["uas"] = list(disk_uas)
                return list(disk_uas)
    except Exception:
        pass
    return list(FALLBACK_MOBILE_UAS)


def _cfg_value(config, *names, default=None):
    if config is None:
        return default
    candidates = []
    for name in names:
        candidates.append(name)
        if not name.startswith("_"):
            candidates.append("_" + name)
    for name in candidates:
        try:
            if isinstance(config, dict):
                if name in config and config[name] is not None:
                    return config[name]
            elif hasattr(config, name):
                val = getattr(config, name)
                if val is not None:
                    return val
        except Exception:
            continue
    return default


def _scrub(text, secret=""):
    msg = str(text or "")
    sec = str(secret or "")
    if sec and sec in msg:
        msg = msg.replace(sec, "***")
    return msg[:400]


class Unlock282Worker(QObject):
    finished = Signal()
    error = Signal(str)
    progress = Signal(str, int)
    status = Signal(int, str, str)
    status_updated = Signal(object, str, str)
    account_unlocked = Signal(dict)
    driver_ready = Signal(object)

    def __init__(self, accounts=None, visual_row=0, config=None, monitor_index=0,
                 chrome_config=None, grid_index=0, cat_name="", data_indices=None,
                 entry=None, selected_accounts=None, data_idx=None, visual_rows=None, **kwargs):
        super().__init__()
        if isinstance(visual_row, dict):
            if config is None:
                config = visual_row
            visual_row = 0

        src = accounts
        if src is None:
            src = selected_accounts
        if src is None:
            src = entry
        if src is None:
            src = kwargs.get("entries")

        self.cat_name = str(cat_name or kwargs.get("cat") or "")
        if isinstance(src, dict) and isinstance(src.get("accounts"), list) and not ("Cookie" in src or "UID" in src):
            self._accounts = [a for a in src.get("accounts") if isinstance(a, dict)]
        elif isinstance(src, dict):
            self._accounts = [src]
        elif isinstance(src, (list, tuple)):
            self._accounts = [a for a in src if isinstance(a, dict)]
        else:
            self._accounts = []

        self.entry = self._accounts[0] if self._accounts else (entry if isinstance(entry, dict) else {})
        self.accounts = self._accounts

        if data_indices is not None:
            self.data_indices = list(data_indices)
        elif data_idx is not None and len(self._accounts) == 1:
            self.data_indices = [data_idx]
        else:
            self.data_indices = list(range(len(self._accounts)))
        while len(self.data_indices) < len(self._accounts):
            self.data_indices.append(len(self.data_indices))

        if visual_rows is not None:
            self.visual_rows = [int(v) for v in visual_rows]
        elif len(self._accounts) <= 1:
            self.visual_rows = [self._safe_int(visual_row, 0)]
        else:
            base_vr = self._safe_int(visual_row, 0)
            self.visual_rows = [base_vr + i for i in range(len(self._accounts))]

        self._visual_row = self.visual_rows[0] if self.visual_rows else 0
        self._current_data_idx = self.data_indices[0] if self.data_indices else 0

        self._config = dict(config) if isinstance(config, dict) else config
        self._monitor_index = self._safe_int(monitor_index, 0)
        self._chrome_config = dict(chrome_config or {})
        self._grid_index = self._safe_int(grid_index, 0)
        self._current_grid_index = self._grid_index
        self._driver_service = kwargs.get("driver_service")
        self._chrome_driver_factory = kwargs.get("driver_factory")

        self.driver = None
        self._profile_dir = None
        self._stop_flag = False
        self._mobile_ua = ""
        self._ua_pool_cache = None

        self._api_key = str(self._opt("unlock_282_api_key", "api_key", default="") or "").strip()
        self._ua_url = str(self._opt("unlock_282_ua_url", "ua_url", default=DEFAULT_UNLOCK_282_UA_URL) or DEFAULT_UNLOCK_282_UA_URL).strip()
        self._timeout = self._opt_float("unlock_282_timeout", "timeout", default=120.0)
        self._retries = max(1, self._opt_int("unlock_282_retries", "retries", default=3))
        self._upload_image = str(self._opt("unlock_282_upload_image", "upload_image", default="") or "").strip()
        self._random_image = self._opt_bool("unlock_282_random_image", "random_image", default=False)
        self._delete_used_image = self._opt_bool("unlock_282_delete_used", "delete_used", default=False)
        self._numeric = self._opt_int("unlock_282_numeric", "numeric", default=0)
        self._custom_solver = self._opt("solver", "solve_captcha", default=None)

    @staticmethod
    def _safe_int(value, default=0):
        try:
            return int(value)
        except (TypeError, ValueError):
            return default

    def _opt(self, *names, default=None):
        return _cfg_value(self._config, *names, default=default)

    def _opt_float(self, *names, default=0.0):
        raw = self._opt(*names, default=default)
        try:
            return float(raw)
        except (TypeError, ValueError):
            return float(default)

    def _opt_int(self, *names, default=0):
        raw = self._opt(*names, default=default)
        try:
            return int(raw)
        except (TypeError, ValueError):
            return int(default)

    def _opt_bool(self, *names, default=False):
        raw = self._opt(*names, default=default)
        if isinstance(raw, bool):
            return raw
        if isinstance(raw, (int, float)):
            return bool(raw)
        text = str(raw or "").strip().lower()
        if text in ("1", "true", "yes", "on"):
            return True
        if text in ("0", "false", "no", "off", ""):
            return False
        return bool(default)

    def stop(self):
        self._stop_flag = True
        self._quit_driver()

    @Slot()
    def _quit_driver(self):
        drv = self.driver
        self.driver = None
        if drv is not None:
            try:
                drv.quit()
            except Exception:
                pass

    def _cleanup_profile(self):
        path = self._profile_dir
        self._profile_dir = None
        self._mobile_ua = ""
        if path:
            for _ in range(2):
                try:
                    shutil.rmtree(path, ignore_errors=True)
                    break
                except Exception:
                    time.sleep(0.2)
            shutil.rmtree(path, ignore_errors=True)

    def _sleep(self, seconds):
        try:
            total = float(seconds)
        except (TypeError, ValueError):
            return
        if total <= 0:
            return
        end = time.time() + total
        while not self._stop_flag:
            remaining = end - time.time()
            if remaining <= 0:
                break
            time.sleep(min(0.2, remaining))

    def _emit_progress(self, msg):
        text = str(msg or "")
        vrow = self._safe_int(self._visual_row, 0)
        self.progress.emit(_tag_status(text), vrow)
        try:
            self.status.emit(vrow, text, "")
        except Exception:
            pass

    def _emit_state(self, state, detail=""):
        state_s = str(state or "")
        detail_s = str(detail or "")
        vrow = self._safe_int(self._visual_row, 0)
        self.progress.emit(_tag_status(state_s if not detail_s else f"{state_s}: {detail_s}"), vrow)
        try:
            self.status.emit(vrow, state_s, detail_s)
        except Exception:
            pass
        try:
            self.status_updated.emit(self._current_data_idx, state_s, detail_s)
        except Exception:
            pass

    def _solve_captcha(self, image_data, numeric=None):
        cfg = {
            "unlock_282_api_key": self._api_key,
            "unlock_282_timeout": self._timeout,
            "unlock_282_retries": self._retries,
            "numeric": self._numeric if numeric is None else int(numeric),
            "stop_check": lambda: self._stop_flag,
        }
        base_url = self._opt("unlock_282_base_url", "base_url", default=None)
        if base_url:
            cfg["unlock_282_base_url"] = base_url
        log_fn = self._opt("log", default=None)
        if callable(log_fn):
            cfg["log"] = log_fn
        solver = self._custom_solver if callable(self._custom_solver) else solve_282_captcha
        result = solver(image_data, cfg)
        if isinstance(result, (tuple, list)) and result:
            result = result[0]
        return str(result or "").strip()

    def _get_ua_pool(self):
        if self._ua_pool_cache:
            return self._ua_pool_cache
        pool = fetch_mobile_user_agents(self._ua_url, timeout=min(10.0, max(3.0, self._timeout)))
        pool = [u for u in (pool or []) if _is_mobile_ua(u)] or list(FALLBACK_MOBILE_UAS)
        self._ua_pool_cache = list(pool)
        return self._ua_pool_cache

    @staticmethod
    def _parse_cookies(raw):
        text = str(raw or "").strip()
        if not text:
            return []

        def _clean_cookie(c):
            if not isinstance(c, dict) or not c.get("name"):
                return None
            name = str(c.get("name", "")).strip()
            if not name or name.startswith("$"):
                return None
            domain = str(c.get("domain") or ".facebook.com").strip() or ".facebook.com"
            if "facebook" not in domain.lower():
                domain = ".facebook.com"
            out = {
                "name": name,
                "value": str(c.get("value", "")),
                "domain": domain,
                "path": str(c.get("path") or "/"),
                "secure": bool(c.get("secure", True)),
            }
            if "httpOnly" in c:
                out["httpOnly"] = bool(c.get("httpOnly"))
            same_site = c.get("sameSite")
            if same_site in ("Strict", "Lax", "None"):
                out["sameSite"] = same_site
            exp = c.get("expiry", c.get("expires"))
            if exp not in (None, ""):
                try:
                    exp_i = int(float(exp))
                    if exp_i > 0:
                        out["expiry"] = exp_i
                except (TypeError, ValueError):
                    pass
            return out

        if text.startswith("["):
            try:
                arr = json.loads(text)
                if isinstance(arr, list):
                    cleaned = [_clean_cookie(x) for x in arr]
                    return [c for c in cleaned if c]
            except Exception:
                pass

        if "\n" in text and "\t" in text:
            cookies = []
            for line in text.splitlines():
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                parts = line.split("\t")
                if len(parts) >= 7:
                    domain, _, path, secure, expires, name, value = parts[:7]
                    ck = _clean_cookie({
                        "domain": domain,
                        "path": path,
                        "secure": secure.upper() == "TRUE",
                        "expiry": expires,
                        "name": name,
                        "value": value,
                    })
                    if ck:
                        cookies.append(ck)
            if cookies:
                return cookies

        cookies = []
        for pair in text.split(";"):
            pair = pair.strip()
            if not pair or "=" not in pair:
                continue
            name, value = pair.split("=", 1)
            ck = _clean_cookie({"name": name.strip(), "value": value.strip()})
            if ck:
                cookies.append(ck)
        return cookies

    @staticmethod
    def _serialize_cookies(cookies):
        pairs = []
        for c in cookies or []:
            if isinstance(c, dict) and c.get("name"):
                name = str(c["name"])
                val = str(c.get("value", ""))
                if name not in ("wd", "m_pixel_ratio"):
                    pairs.append(f"{name}={val}")
        return "; ".join(pairs)

    def _safe_get_cookies(self):
        try:
            if self.driver is None:
                return []
            cks = self.driver.get_cookies()
            return cks if isinstance(cks, list) else []
        except Exception:
            return []

    def _load_cookies_into_browser(self, raw):
        try:
            cookies = self._parse_cookies(raw)
            if not cookies or self.driver is None:
                return len(cookies or [])
            res = inject_cookies(
                self.driver, cookies, url="https://m.facebook.com/", log=None,
                stop_flag=lambda: (self._stop_flag or self.driver is None),
                verify_names=(),
            )
            return int(res.get("total") or len(cookies))
        except Exception:
            return 0

    def _safe_get(self, url):
        if self.driver is None:
            return False
        try:
            self.driver.set_page_load_timeout(35)
        except Exception:
            pass
        try:
            self.driver.get(url)
            return True
        except TimeoutException:
            try:
                self.driver.execute_script("window.stop();")
            except Exception:
                pass
            return True
        except Exception:
            return False

    def _current_url(self):
        try:
            if self.driver is None:
                return ""
            return str(self.driver.current_url or "")
        except Exception:
            return ""

    def _body_text(self):
        if self.driver is None:
            return ""
        try:
            txt = self.driver.execute_script("return document.body ? document.body.innerText : '';")
            if txt:
                return str(txt)
        except Exception:
            pass
        try:
            els = self.driver.find_elements(By.TAG_NAME, "body")
            if els:
                return str(getattr(els[0], "text", "") or "")
        except Exception:
            pass
        return ""

    def _find_all(self, queries):
        results = []
        if self.driver is None:
            return results
        for by, selector in queries:
            try:
                els = self.driver.find_elements(by, selector)
                if els:
                    for el in els:
                        if el is not None and el not in results:
                            results.append(el)
            except Exception:
                continue
        return results

    @staticmethod
    def _el_displayed(el):
        try:
            return bool(el.is_displayed())
        except Exception:
            return True

    def _first_displayed(self, elements):
        first = None
        for el in elements:
            if first is None:
                first = el
            if self._el_displayed(el):
                return el
        return first

    def _find_captcha_input(self):
        queries = [
            (By.CSS_SELECTOR, 'input[name="captcha"]'),
            (By.CSS_SELECTOR, 'input[name="captcha_text"]'),
            (By.XPATH, "//input[contains(translate(@name,'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),'captcha')]"),
            (By.XPATH, "//input[contains(translate(@id,'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),'captcha')]"),
            (By.XPATH, "//input[contains(translate(@aria-label,'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),'type the text')]"),
            (By.XPATH, "//input[contains(translate(@placeholder,'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),'type the text')]"),
            (By.XPATH, "//input[contains(translate(@aria-label,'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),'captcha')]"),
            (By.XPATH, "//form[.//img]//input[(@type='text' or @type='tel') and not(@name='email') and not(@name='pass')]"),
        ]
        for by, sel in queries:
            try:
                els = self.driver.find_elements(by, sel) if self.driver is not None else []
            except Exception:
                continue
            for el in els:
                if self._el_displayed(el) and not self._is_login_or_search_input(el):
                    return el
        try:
            if self._find_captcha_image() is not None:
                for el in self._find_all([
                    (By.CSS_SELECTOR, 'input[type="text"]'),
                    (By.CSS_SELECTOR, 'input[type="tel"]'),
                ]):
                    if self._el_displayed(el) and not self._is_login_or_search_input(el):
                        return el
        except Exception:
            pass
        return None

    @staticmethod
    def _is_login_or_search_input(el):
        try:
            nm = str(el.get_attribute("name") or "").strip().lower()
            tp = str(el.get_attribute("type") or "").strip().lower()
            ac = str(el.get_attribute("autocomplete") or "").strip().lower()
        except Exception:
            return True
        return (
            nm in ("email", "pass", "password", "username", "login", "q", "search")
            or tp in ("email", "password", "search", "hidden")
            or ac in ("username", "current-password")
        )

    def _captcha_input_numeric(self, inp):
        if inp is None:
            return False
        try:
            tp = str(inp.get_attribute("type") or "").strip().lower()
            im = str(inp.get_attribute("inputmode") or "").strip().lower()
        except Exception:
            return False
        return tp == "tel" or im in ("numeric", "decimal")

    def _find_captcha_image(self):
        queries = [
            (By.CSS_SELECTOR, 'img[src*="captcha"]'),
            (By.CSS_SELECTOR, 'img[src*="tfbimage"]'),
            (By.XPATH, "//img[contains(translate(@alt,'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),'captcha')]"),
            (By.XPATH, "//img[contains(@src, 'captcha') or contains(@id, 'captcha')]"),
            (By.XPATH, "//input[contains(@name, 'captcha')]/preceding::img[1]"),
            (By.XPATH, "//input[contains(@name, 'captcha')]/ancestor::form//img[1]"),
            (By.XPATH, "//form[.//img]//img"),
        ]
        for by, sel in queries:
            try:
                els = self.driver.find_elements(by, sel) if self.driver is not None else []
            except Exception:
                continue
            for el in els:
                src = ""
                try:
                    src = str(el.get_attribute("src") or "")
                except Exception:
                    pass
                low = src.lower()
                if any(bad in low for bad in ("emoji", "rsrc.php", "static.xx.fbcdn.net/images/emoji")) and "captcha" not in low:
                    continue
                if self._el_displayed(el):
                    return el
            if els:
                return els[0]
        return None

    def _find_file_inputs(self):
        els = self._find_all([
            (By.CSS_SELECTOR, 'input[type="file"]'),
            (By.XPATH, "//input[@type='file']"),
        ])
        return els

    def _is_login_page(self, url=None, body=None):
        url_l = str(url if url is not None else self._current_url()).lower()
        if "checkpoint" in url_l and self._find_captcha_input() is not None:
            return False
        email_els = self._find_all([(By.CSS_SELECTOR, 'input[name="email"]')])
        pass_els = self._find_all([(By.CSS_SELECTOR, 'input[name="pass"]')])
        if not (email_els and pass_els):
            return False
        if "login" in url_l:
            return True
        return self._el_displayed(email_els[0]) and self._el_displayed(pass_els[0]) and self._find_captcha_input() is None

    def _is_checkpoint_context(self, url=None, body=None):
        url_l = str(url if url is not None else self._current_url()).lower()
        if "/checkpoint" in url_l or "checkpoint.php" in url_l:
            return True
        txt = str(body if body is not None else self._body_text()).lower()
        if any(m in txt for m in BODY_282_MARKERS):
            return True
        if self._find_captcha_input() is not None and any(
            m in txt for m in ("captcha", "security", "enter the code", "confirm", "image", "human")
        ):
            return True
        return False

    def _is_unlocked(self, url=None, body=None):
        url_l = str(url if url is not None else self._current_url()).lower()
        if not url_l or "facebook.com" not in url_l:
            return False
        if any(k in url_l for k in ("checkpoint", "login", "recover", "two_factor", "approvals")):
            return False
        if self._is_login_page(url=url_l):
            return False
        txt = str(body if body is not None else self._body_text()).lower()
        if any(m in txt for m in BODY_HARD_LOCK_MARKERS):
            return False
        cookies = self._safe_get_cookies()
        cookie_names = {str(c.get("name")) for c in cookies if isinstance(c, dict)}
        return "c_user" in cookie_names

    def _resolve_upload_path(self):
        raw = str(self._upload_image or "").strip()
        if not raw:
            return ""
        if os.path.isdir(raw):
            try:
                files = [
                    os.path.abspath(os.path.join(raw, fname))
                    for fname in sorted(os.listdir(raw))
                    if os.path.isfile(os.path.join(raw, fname))
                    and os.path.splitext(fname)[1].lower() in ALLOWED_UPLOAD_EXTS
                ]
                if not files:
                    return ""
                if self._random_image:
                    return random.choice(files)
                used = getattr(self, "_used_upload_paths", None)
                if used is None:
                    used = set()
                    self._used_upload_paths = used
                for full in files:
                    if full not in used:
                        used.add(full)
                        return full
                self._used_upload_paths = {files[0]}
                return files[0]
            except Exception:
                return ""
        if os.path.isfile(raw):
            return os.path.abspath(raw)
        return ""

    def _delete_uploaded_file(self, path):
        """Optionally delete the photo that was just sent to Facebook.

        Only files that live inside the configured image folder are deleted, so
        a single hand-picked file path is never removed.
        """
        if not self._delete_used_image or not path:
            return
        raw = str(self._upload_image or "").strip()
        if not os.path.isdir(raw):
            return
        try:
            full = os.path.abspath(path)
            folder = os.path.abspath(raw)
            if os.path.commonpath([full, folder]) != folder:
                return
            if os.path.isfile(full):
                os.remove(full)
                self._emit_progress(f"Deleted used photo: {os.path.basename(full)}")
        except Exception as exc:
            self._emit_progress(f"Could not delete used photo: {exc}")

    def _is_appeal_submitted(self, body=None):
        if body is None:
            body = self._body_text()
        b = str(body or "").lower()
        return any(marker in b for marker in APPEAL_SUBMITTED_MARKERS)

    @staticmethod
    def _is_button_enabled(el):
        try:
            if str(el.get_attribute("aria-disabled") or "").strip().lower() == "true":
                return False
            if el.get_attribute("disabled") not in (None, "", False):
                return False
            return bool(el.is_enabled())
        except Exception:
            return True

    def _el_label(self, el):
        parts = []
        for attr in ("text",):
            try:
                val = getattr(el, attr, "")
                if val:
                    parts.append(str(val))
            except Exception:
                pass
        for attr in ("value", "aria-label", "title"):
            try:
                val = el.get_attribute(attr)
                if val:
                    parts.append(str(val))
            except Exception:
                pass
        return " ".join(parts).strip().lower()

    def _click_named_button(self, labels):
        candidates = self._find_all([
            (By.XPATH, "//button"),
            (By.XPATH, "//*[@role='button']"),
            (By.XPATH, "//input[@type='submit']"),
            (By.CSS_SELECTOR, "button"),
            (By.CSS_SELECTOR, "input[type='submit']"),
            (By.CSS_SELECTOR, "[role='button']"),
        ])
        wanted = {str(x).strip().lower() for x in labels}
        for el in candidates:
            lbl = self._el_label(el)
            matched = lbl in wanted
            if not matched and lbl:
                for w in wanted:
                    if len(w) >= 4 and lbl.startswith(w) and len(lbl) <= len(w) + 25:
                        matched = True
                        break
            if not matched:
                continue
            if not self._el_displayed(el) or not self._is_button_enabled(el):
                continue
            try:
                el.click()
                return True
            except Exception:
                try:
                    self.driver.execute_script("arguments[0].click();", el)
                    return True
                except Exception:
                    continue
        return False

    def _find_captcha_input_form_submit(self):
        inp = self._find_captcha_input()
        if inp is not None:
            try:
                inp.send_keys(Keys.ENTER)
                return True
            except Exception:
                pass
        return False

    def _type_captcha(self, answer):
        inp = self._find_captcha_input()
        if inp is None:
            return False
        text = str(answer or "")
        if not text:
            return False
        try:
            inp.click()
        except Exception:
            pass
        try:
            inp.clear()
        except Exception:
            pass
        try:
            inp.send_keys(Keys.CONTROL, "a")
            inp.send_keys(Keys.DELETE)
        except Exception:
            pass
        try:
            inp.clear()
        except Exception:
            pass
        try:
            inp.send_keys(text)
            cur = str(inp.get_attribute("value") or "").strip()
            if cur.replace(" ", "") == text.replace(" ", ""):
                return True
        except Exception:
            pass
        try:
            self.driver.execute_script(
                "var el = arguments[0], val = arguments[1];"
                "var setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value').set;"
                "setter.call(el, val);"
                "el.dispatchEvent(new Event('input', {bubbles:true}));"
                "el.dispatchEvent(new Event('change', {bubbles:true}));",
                inp, text,
            )
            cur = str(inp.get_attribute("value") or "").strip()
            return bool(cur)
        except Exception:
            return False

    def _submit_captcha(self):
        if self._click_named_button(SUBMIT_LABELS):
            return True
        return self._find_captcha_input_form_submit()

    def _capture_captcha_image_bytes(self, img_el=None):
        el = img_el or self._find_captcha_image()
        if el is None:
            return b""
        src = ""
        try:
            src = str(el.get_attribute("src") or "")
        except Exception:
            src = ""

        if src.startswith("data:image") and "," in src:
            try:
                payload = src.split(",", 1)[1]
                raw = base64.b64decode(payload + "=" * (-len(payload) % 4))
                if raw:
                    return raw
            except (binascii.Error, ValueError):
                pass

        try:
            png = getattr(el, "screenshot_as_png", None)
            png = png() if callable(png) else png
            if isinstance(png, (bytes, bytearray)) and png:
                return bytes(png)
        except Exception:
            pass

        try:
            data_url = self.driver.execute_script(
                "var img = arguments[0]; try {"
                "var c = document.createElement('canvas');"
                "c.width = img.naturalWidth || img.width;"
                "c.height = img.naturalHeight || img.height;"
                "c.getContext('2d').drawImage(img, 0, 0);"
                "return c.toDataURL('image/png');"
                "} catch (e) { return ''; }", el,
            )
            if isinstance(data_url, str) and data_url.startswith("data:image") and "," in data_url:
                raw = base64.b64decode(data_url.split(",", 1)[1])
                if raw:
                    return raw
        except Exception:
            pass

        if src.startswith("http"):
            try:
                cookie_jar = {}
                for ck in self._safe_get_cookies():
                    if isinstance(ck, dict) and "name" in ck:
                        cookie_jar[ck["name"]] = ck.get("value", "")
                resp = requests.get(
                    src,
                    timeout=15,
                    cookies=cookie_jar or None,
                    headers={
                        "User-Agent": self._mobile_ua or _CHROME_FETCH_UA,
                        "Referer": self._current_url() or "https://m.facebook.com/",
                    },
                )
                content = getattr(resp, "content", b"")
                if getattr(resp, "status_code", 200) == 200 and isinstance(content, (bytes, bytearray)) and content:
                    return bytes(content)
            except Exception:
                pass
        return b""

    def _find_upload_trigger_button(self):
        candidates = self._find_all([
            (By.CSS_SELECTOR, "[role='button']"),
            (By.CSS_SELECTOR, "button"),
            (By.CSS_SELECTOR, "label"),
        ])
        wanted = (
            "upload image or take photo", "upload image", "take photo",
            "upload a photo", "upload photo", "choose file", "select photo", "browse",
        )
        for el in candidates:
            if not self._el_displayed(el) or not self._is_button_enabled(el):
                continue
            lbl = self._el_label(el)
            if lbl and any(w in lbl for w in wanted):
                return el
        return None

    def _find_enabled_submit_button(self):
        candidates = self._find_all([
            (By.CSS_SELECTOR, "[role='button']"),
            (By.CSS_SELECTOR, "button"),
            (By.XPATH, "//input[@type='submit']"),
        ])
        wanted = {str(x).strip().lower() for x in SUBMIT_LABELS}
        for el in candidates:
            lbl = self._el_label(el)
            matched = lbl in wanted
            if not matched and lbl:
                for w in wanted:
                    if len(w) >= 4 and lbl.startswith(w) and len(lbl) <= len(w) + 25:
                        matched = True
                        break
            if not matched:
                continue
            if self._el_displayed(el) and self._is_button_enabled(el):
                return el
        return None

    def _capture_file_input_for_upload(self):
        trigger = self._find_upload_trigger_button()
        try:
            self.driver.execute_script(
                "window.__u282_file_input = null;"
                "if (!window.__u282_orig_file_click) {"
                "  window.__u282_orig_file_click = HTMLInputElement.prototype.click;"
                "  HTMLInputElement.prototype.click = function() {"
                "    if (this && this.type === 'file') { window.__u282_file_input = this; return; }"
                "    return window.__u282_orig_file_click.apply(this, arguments);"
                "  };"
                "}"
            )
        except Exception:
            return None

        try:
            if trigger is not None:
                try:
                    self.driver.execute_script(
                        "arguments[0].scrollIntoView({block: 'center'});", trigger
                    )
                except Exception:
                    pass
                try:
                    trigger.click()
                except Exception:
                    try:
                        self.driver.execute_script("arguments[0].click();", trigger)
                    except Exception:
                        pass
                for _ in range(10):
                    if self._stop_flag:
                        return None
                    try:
                        captured = self.driver.execute_script("return window.__u282_file_input || null;")
                    except Exception:
                        captured = None
                    if captured is not None:
                        return captured
                    self._sleep(0.5)
        finally:
            try:
                self.driver.execute_script(
                    "if (window.__u282_orig_file_click) {"
                    "  HTMLInputElement.prototype.click = window.__u282_orig_file_click;"
                    "  window.__u282_orig_file_click = null;"
                    "}"
                )
            except Exception:
                pass

        fallback_inputs = self._find_file_inputs()
        return fallback_inputs[0] if fallback_inputs else None

    def _handle_file_upload(self):
        if self.driver is None:
            return False
        if self._is_unlocked() or self._is_appeal_submitted():
            return True

        path = self._resolve_upload_path()
        if not path:
            self._emit_progress("Photo upload requested but unlock_282_upload_image is empty or missing.")
            return False

        self._emit_progress(f"Opening photo picker and attaching {os.path.basename(path)}...")
        target = self._capture_file_input_for_upload()
        if target is None:
            self._emit_progress("Could not locate file input for photo upload.")
            return False

        uploaded = False
        try:
            target.send_keys(path)
            uploaded = True
        except Exception:
            try:
                self.driver.execute_script(
                    "arguments[0].style.display='block'; arguments[0].style.visibility='visible';",
                    target,
                )
                target.send_keys(path)
                uploaded = True
            except Exception:
                pass

        if not uploaded:
            self._emit_progress("Found photo upload field but could not set file.")
            return False

        self._emit_progress("Photo attached; waiting for preview and enabled Submit...")
        sub_btn = None
        for _ in range(12):
            if self._stop_flag:
                return False
            if self._is_unlocked() or self._is_appeal_submitted():
                return True
            sub_btn = self._find_enabled_submit_button()
            if sub_btn is not None:
                break
            self._sleep(1.0)

        if sub_btn is None:
            self._emit_progress("Submit button still disabled after attaching photo.")
            return False

        self._emit_progress("Submitting verification photo...")
        clicked = False
        try:
            sub_btn.click()
            clicked = True
        except Exception:
            try:
                self.driver.execute_script("arguments[0].click();", sub_btn)
                clicked = True
            except Exception:
                clicked = self._click_named_button(SUBMIT_LABELS)

        if not clicked:
            return False

        self._delete_uploaded_file(path)

        for _ in range(15):
            if self._stop_flag:
                return True
            self._sleep(1.0)
            if self._is_unlocked() or self._is_appeal_submitted():
                return True
            try:
                url = self._current_url() or ""
                if self._is_login_page(url=url, body=self._body_text()):
                    return True
                if not self._find_file_inputs() and self._find_captcha_input() is None:
                    return True
            except Exception:
                pass
        return True

    def _get_ip_geo_safe(self):
        try:
            return get_ip_geo()
        except Exception:
            return None

    def _build_reg_fast_options(self, mobile_ua, lang="en-US"):
        win_w, win_h = REG_FAST_WINDOW_SIZE
        row, col = divmod(self._safe_int(self._current_grid_index, 0), REG_FAST_GRID_COLUMNS)
        options = webdriver.ChromeOptions()
        options.add_argument(f"--user-data-dir={self._profile_dir}")

        browser_mode = self._chrome_config.get("browser_mode") or self._opt("browser_mode", default="Chrome")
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
        options.add_argument(f"--user-agent={mobile_ua}")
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
        options.add_argument(f"--app={REG_FAST_APP_URL}")
        options.add_experimental_option("detach", False)
        return options

    def _apply_reg_fast_browser_cdp(self, ip_geo=None):
        drv = self.driver
        if drv is None:
            return
        try:
            drv.execute_cdp_cmd("Page.addScriptToEvaluateOnNewDocument", {
                "source": """
                    Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
                    Object.defineProperty(navigator, 'mediaDevices', { get: () => undefined });
                """
            })
        except Exception:
            pass

        timezone = (ip_geo or {}).get("timezone") or random_timezone()
        apply_ip_geo_cdp(drv, ip_geo)
        if not ip_geo:
            try:
                latitude, longitude, accuracy = random_geolocation()
            except Exception:
                latitude, longitude, accuracy = 0.0, 0.0, 50
            try:
                drv.execute_cdp_cmd("Emulation.setGeolocationOverride", {
                    "latitude": latitude, "longitude": longitude, "accuracy": accuracy,
                })
            except Exception:
                pass
            try:
                drv.execute_cdp_cmd("Emulation.setTimezoneOverride", {
                    "timezoneId": timezone,
                })
            except Exception:
                pass

    def _apply_mobile_session_profile(self, mobile_ua):
        drv = self.driver
        if drv is None:
            return
        is_android = "android" in mobile_ua.lower()
        width = random.choice((390, 393, 412, 430))
        height = int(width * 2.16)
        dpr = 3
        platform_name = "Android" if is_android else "iPhone"
        user_agent_data = {
            "userAgent": mobile_ua,
            "acceptLanguage": ENGLISH_ACCEPT_LANGUAGE,
            "platform": platform_name,
        }
        try:
            chrome_ver = re.search(r"Chrome/(\d+)([\d.]*)", mobile_ua)
            if chrome_ver:
                major = chrome_ver.group(1)
                full_ver = f"{major}{chrome_ver.group(2) or '.0.0.0'}"
                plat_ver = "14.0.0"
                m_plat = re.search(r"Android\s+([\d.]+)", mobile_ua)
                if m_plat:
                    plat_ver = m_plat.group(1)
                m_model = re.search(r"Android\s+[\d.]+;\s*([^)]+)\)", mobile_ua)
                model = m_model.group(1).strip() if m_model else ""
                user_agent_data["userAgentMetadata"] = {
                    "brands": [
                        {"brand": "Not_A Brand", "version": "8"},
                        {"brand": "Chromium", "version": major},
                        {"brand": "Google Chrome", "version": major},
                    ],
                    "fullVersion": full_ver,
                    "platform": platform_name,
                    "platformVersion": plat_ver,
                    "architecture": "arm",
                    "model": model,
                    "mobile": True,
                }
        except Exception:
            pass

        for method, params in (
            ("Network.setUserAgentOverride", user_agent_data),
            ("Emulation.setUserAgentOverride", {
                "userAgent": mobile_ua,
                "acceptLanguage": ENGLISH_ACCEPT_LANGUAGE,
                "platform": platform_name,
            }),
            ("Emulation.setDeviceMetricsOverride", {
                "width": width, "height": height, "deviceScaleFactor": dpr, "mobile": True,
            }),
            ("Emulation.setTouchEmulationEnabled", {"enabled": True, "maxTouchPoints": 5}),
            ("Network.setExtraHTTPHeaders", {"headers": {"Accept-Language": ENGLISH_ACCEPT_LANGUAGE}}),
        ):
            try:
                drv.execute_cdp_cmd(method, params)
            except Exception:
                if method == "Network.setUserAgentOverride" and "userAgentMetadata" in params:
                    try:
                        minimal = {k: v for k, v in params.items() if k != "userAgentMetadata"}
                        drv.execute_cdp_cmd(method, minimal)
                    except Exception:
                        pass
        try:
            plat_js = "Linux armv8l" if is_android else "iPhone"
            drv.execute_cdp_cmd("Page.addScriptToEvaluateOnNewDocument", {
                "source": (
                    f"Object.defineProperty(navigator,'platform',{{get:()=>'{plat_js}'}});"
                    "Object.defineProperty(navigator,'maxTouchPoints',{get:()=>5});"
                )
            })
        except Exception:
            pass

    def _has_c_user_cookie(self):
        cookies = self._safe_get_cookies()
        return any(isinstance(c, dict) and str(c.get("name")) == "c_user" for c in cookies)

    def _build_unlocked_result(self, note="282 Unlocked"):
        cookies = self._safe_get_cookies()
        cookie_str = self._serialize_cookies(cookies)
        return {
            "unlocked": True,
            "status": "Live",
            "note": note,
            "cookie": cookie_str,
        }

    def _run_single(self, entry, visual_row, data_idx):
        self.entry = entry
        self._visual_row = visual_row
        self._current_data_idx = data_idx
        cookie_raw = str(entry.get("Cookie") or "").strip()
        if not cookie_raw:
            return {
                "unlocked": False,
                "status": "No Cookie",
                "note": "Account has no cookie; unlock works with cookies only",
                "cookie": "",
            }

        cookie_has_c_user = False
        try:
            cookie_has_c_user = any(
                isinstance(c, dict) and str(c.get("name")) == "c_user"
                for c in self._parse_cookies(cookie_raw)
            )
        except Exception:
            cookie_has_c_user = "c_user=" in cookie_raw
        if not cookie_has_c_user:
            return {
                "unlocked": False,
                "status": "Session Expired",
                "note": "Cookie has no session token (c_user missing); unlock works with cookies only",
                "cookie": "",
            }

        try:
            pool = self._get_ua_pool()
        except Exception:
            pool = list(FALLBACK_MOBILE_UAS)
        mobile_ua = random.choice(pool or FALLBACK_MOBILE_UAS)
        self._mobile_ua = mobile_ua

        self._emit_state("Opening Browser", "Opening temporary mobile session...")
        self._profile_dir = tempfile.mkdtemp(prefix="fb_unlock282_")

        ip_geo = self._get_ip_geo_safe()
        lang = (ip_geo or {}).get("locale") or "en-US"
        options = self._build_reg_fast_options(mobile_ua, lang=lang)

        if self._chrome_driver_factory is not None:
            self.driver = self._chrome_driver_factory(options)
        else:
            service = self._driver_service or Service(executable_path=resolve_driver_path())
            self.driver = webdriver.Chrome(service=service, options=options)
        try:
            self.driver_ready.emit(self.driver)
        except Exception:
            pass

        self._apply_reg_fast_browser_cdp(ip_geo)
        self._apply_mobile_session_profile(mobile_ua)

        if self._stop_flag:
            return {"unlocked": False, "status": "Stopped", "note": "Stopped by user", "cookie": ""}

        self._emit_progress("Resuming account cookies...")
        self._safe_get("https://m.facebook.com/")
        self._sleep(1.5)
        if self._stop_flag:
            return {"unlocked": False, "status": "Stopped", "note": "Stopped by user", "cookie": ""}

        self._load_cookies_into_browser(cookie_raw)
        self._safe_get(MOBILE_CHECKPOINT_URL)
        self._sleep(3.0)

        if self._is_unlocked():
            return self._build_unlocked_result("282 Unlocked (session active)")

        url_now = self._current_url()
        body_now = self._body_text()
        if self._is_login_page(url=url_now, body=body_now) or not self._has_c_user_cookie():
            return {
                "unlocked": False,
                "status": "Session Expired",
                "note": "Cookie expired or redirected to login; cookie-only mode",
                "cookie": "",
            }

        rounds = 0
        max_rounds = max(40, self._retries * 20)
        captcha_attempts = 0
        max_captcha_attempts = max(8, self._retries * 4)
        time_budget = max(240.0, float(self._timeout) * float(self._retries) * 2.0)
        deadline = time.time() + time_budget
        photo_failures = 0
        max_photo_attempts = max(3, self._retries * 2)

        while not self._stop_flag and rounds < max_rounds and time.time() < deadline and captcha_attempts < max_captcha_attempts:
            if self.driver is None:
                return {"unlocked": False, "status": "Stopped", "note": "Browser closed", "cookie": ""}

            url = self._current_url()
            body = self._body_text()

            if self._is_unlocked(url=url, body=body):
                return self._build_unlocked_result("282 Unlocked")

            if self._is_appeal_submitted(body):
                return {
                    "unlocked": False,
                    "status": "Still 282",
                    "note": "Appeal submitted (verification selfie sent); awaiting Facebook review",
                    "cookie": "",
                }

            captcha_input = self._find_captcha_input()
            captcha_img_present = captcha_input is not None or self._find_captcha_image() is not None
            file_inputs = self._find_file_inputs() if not captcha_img_present else []

            if self._is_login_page(url=url, body=body):
                return {
                    "unlocked": False,
                    "status": "Session Expired",
                    "note": "Cookie session became invalid (login page); cookie-only mode",
                    "cookie": "",
                }

            if file_inputs and captcha_input is None and not captcha_img_present:
                self._emit_state("Photo Upload", "Handling checkpoint photo upload step...")
                ok = self._handle_file_upload()
                if self._stop_flag:
                    return {"unlocked": False, "status": "Stopped", "note": "Stopped by user", "cookie": ""}
                if self._is_unlocked():
                    return self._build_unlocked_result("282 Unlocked after photo step")
                if self._is_appeal_submitted():
                    return {
                        "unlocked": False,
                        "status": "Still 282",
                        "note": "Appeal submitted (verification selfie sent); awaiting Facebook review",
                        "cookie": "",
                    }
                if self._is_login_page(url=self._current_url(), body=self._body_text()):
                    return {
                        "unlocked": False,
                        "status": "Session Expired",
                        "note": "Cookie session became invalid after photo step; cookie-only mode",
                        "cookie": "",
                    }
                if not ok:
                    if not self._resolve_upload_path():
                        return {
                            "unlocked": False,
                            "status": "Photo Upload Needed",
                            "note": "Photo upload requested but unlock_282_upload_image is empty or missing",
                            "cookie": "",
                        }
                    photo_failures += 1
                    if photo_failures >= max_photo_attempts:
                        return {
                            "unlocked": False,
                            "status": "Photo Upload Needed",
                            "note": f"Photo upload could not be completed after {photo_failures} attempt(s)",
                            "cookie": "",
                        }
                    self._sleep(2.5)
                else:
                    photo_failures = 0
                rounds += 1
                continue

            if captcha_input is None:
                if captcha_img_present:
                    self._emit_progress("Captcha image visible but input not ready; waiting for checkpoint to load...")
                    self._sleep(2.5)
                    rounds += 1
                    continue
                self._emit_progress("Checkpoint step - clicking Continue...")
                clicked = self._click_named_button(CONTINUE_LABELS)
                if not clicked:
                    self._safe_get(MOBILE_CHECKPOINT_URL)
                self._sleep(3.0)
                if self._is_unlocked():
                    return self._build_unlocked_result("282 Unlocked")
                rounds += 1
                continue

            photo_failures = 0
            img_el = self._find_captcha_image()
            if img_el is None:
                self._emit_progress("Captcha image not found; refreshing checkpoint...")
                self._safe_get(MOBILE_CHECKPOINT_URL)
                self._sleep(3.0)
                rounds += 1
                continue

            img_data = self._capture_captcha_image_bytes(img_el)
            if not img_data:
                self._emit_progress("Could not capture captcha image; refreshing...")
                self._safe_get(self._current_url() or MOBILE_CHECKPOINT_URL)
                self._sleep(3.0)
                rounds += 1
                continue

            self._emit_state("Solving Captcha", f"Sending captcha to YSH (attempt {captcha_attempts + 1})...")
            numeric_hint = 1 if self._captcha_input_numeric(captcha_input) else None
            try:
                answer = self._solve_captcha(img_data, numeric=numeric_hint)
            except Exception as exc:
                answer = ""
                self._emit_progress(f"Captcha solver error: {_scrub(exc, self._api_key)}")

            if self._stop_flag:
                return {"unlocked": False, "status": "Stopped", "note": "Stopped by user", "cookie": ""}

            if not answer:
                self._emit_progress("Captcha solve failed; refreshing captcha and retrying...")
                if not self._click_named_button(("refresh", "try another", "new image")):
                    self._safe_get(self._current_url() or MOBILE_CHECKPOINT_URL)
                self._sleep(3.0)
                rounds += 1
                continue

            self._emit_state("Submitting Captcha", f"Typing captcha '{answer}' and submitting...")
            if not self._type_captcha(answer):
                self._emit_progress("Could not type captcha into input; retrying...")
                rounds += 1
                continue
            self._sleep(0.3)
            captcha_attempts += 1
            if not self._submit_captcha():
                try:
                    captcha_input.send_keys(Keys.ENTER)
                except Exception:
                    pass

            for _ in range(10):
                self._sleep(1.0)
                if self._stop_flag:
                    return {"unlocked": False, "status": "Stopped", "note": "Stopped by user", "cookie": ""}
                if self._is_unlocked():
                    return self._build_unlocked_result("282 Unlocked")
                try:
                    cur_url = str(self._current_url() or "").lower()
                    if cur_url and "facebook.com" in cur_url and "checkpoint" not in cur_url:
                        break
                except Exception:
                    break

            self._emit_progress("Captcha submitted; checking checkpoint state...")
            rounds += 1

        if self._stop_flag:
            return {"unlocked": False, "status": "Stopped", "note": "Stopped by user", "cookie": ""}
        if self._is_unlocked():
            return self._build_unlocked_result("282 Unlocked")

        if self._is_appeal_submitted():
            return {
                "unlocked": False,
                "status": "Still 282",
                "note": "Appeal submitted (verification selfie sent); awaiting Facebook review",
                "cookie": "",
            }

        if self._find_file_inputs() and not self._find_captcha_input():
            note = "Photo upload still pending (set unlock_282_upload_image in Settings)"
        else:
            note = f"Still checkpoint 282 after {rounds} attempt(s)"
        return {"unlocked": False, "status": "Still 282", "note": note, "cookie": ""}

    def run(self):
        try:
            total = len(self._accounts)
            for idx, account in enumerate(self._accounts):
                if self._stop_flag:
                    for rem in range(idx, total):
                        self._visual_row = self.visual_rows[rem] if rem < len(self.visual_rows) else self._visual_row
                        self._current_data_idx = self.data_indices[rem] if rem < len(self.data_indices) else rem
                        self._emit_state("Stopped", "Stopped by user")
                    break

                visual_row = self.visual_rows[idx] if idx < len(self.visual_rows) else idx
                data_idx = self.data_indices[idx] if idx < len(self.data_indices) else idx
                self._visual_row = visual_row
                self._current_data_idx = data_idx
                self.entry = account
                self._grid_index_for(account, idx)

                try:
                    result = self._run_single(account, visual_row, data_idx)
                except Exception as exc:
                    err_msg = _scrub(exc, self._api_key)
                    self.error.emit(err_msg)
                    result = {"unlocked": False, "status": "Error", "note": err_msg, "cookie": ""}

                try:
                    self._quit_driver()
                except Exception:
                    pass
                self._cleanup_profile()

                unlocked = bool(result.get("unlocked"))
                st = str(result.get("status") or ("Live" if unlocked else "Error"))
                note = str(result.get("note") or "")

                if unlocked:
                    st = "Live"
                try:
                    if isinstance(account, dict):
                        if not (st == "Stopped" and account.get("Status")):
                            account["Status"] = st
                        account["Reason"] = note
                        if unlocked and result.get("cookie"):
                            account["Cookie"] = str(result["cookie"])
                except Exception:
                    pass

                self._current_data_idx = data_idx
                self._visual_row = visual_row
                self.status_updated.emit(data_idx, st, note)
                try:
                    self.status.emit(int(visual_row), st, note)
                except Exception:
                    pass
                self.progress.emit(_tag_status(f"{st}" + (f" - {note}" if note else "")), int(visual_row))

                if unlocked:
                    payload = {
                        "data_idx": data_idx,
                        "visual_row": visual_row,
                        "cat_name": self.cat_name,
                        "uid": str(account.get("UID") or "") if isinstance(account, dict) else "",
                        "status": st,
                        "note": note,
                        "cookie": str(result.get("cookie") or ""),
                    }
                    self.account_unlocked.emit(payload)
        except Exception as exc:
            try:
                self.error.emit(_scrub(exc, self._api_key))
            except Exception:
                pass
        finally:
            self._quit_driver()
            self._cleanup_profile()
            self.finished.emit()

    def _grid_index_for(self, account, idx):
        self._current_account_ordinal = idx
        self._current_grid_index = self._grid_index + max(0, idx)
