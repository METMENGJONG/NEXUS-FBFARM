import json
import os
import re
import tempfile
import time
import shutil
from urllib.parse import urlparse, parse_qs

from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.common.exceptions import (
    NoSuchElementException,
    TimeoutException,
    WebDriverException,
    StaleElementReferenceException,
    ElementClickInterceptedException,
)
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from PySide6.QtCore import Qt, QObject, Signal, Slot, QMetaObject

from system.logic.browser import random_line, DEVICE_DIR, DRIVER_PATH
from system.logic.chrome_option import build_chrome_options, position_window
from system.logic.ip_geo import get_ip_geo, apply_ip_geo_cdp

AVATAR_SELECTORS = [
    '[aria-label="Account, your profile"]',
    '[aria-label="Account"]',
    '[aria-label="Accounts"]',
    '[aria-label="Account menu"]',
    '[aria-label="Profile"]',
    '[data-testid="top_profile_menu"]',
    '#userNav',
    'div[role="button"][aria-label*="Account"]',
    'div[role="button"][aria-label*="Profile"]',
]

SEE_ALL_TEXT = "see all profiles"

MENU_CONTAINER_SELECTORS = [
    '[role="menu"]',
    '[role="dialog"]',
    '[data-testid="account_switcher"]',
    '[data-testid="account_switcher_menu"]',
    '#userNavMenu',
    '.uiContextualLayer',
]

UI_LABELS = {
    "see all profiles", "see more", "show more", "see all",
    "settings & privacy", "settings", "privacy", "log out", "logout",
    "help & support", "help", "support", "account center", "accounts center",
    "manage profiles", "switch profile", "switch account", "switch accounts",
    "create a page", "create page", "create new account", "add account",
    "find friends", "pages", "profile", "home", "menu", "display",
    "display & accessibility", "language", "report a problem", "feedback",
    "activity log", "saved", "groups", "watch", "marketplace", "gaming",
    "events", "messenger", "notifications", "account settings",
    "security and login", "your pages", "page settings", "manage pages",
    "cancel", "close", "consumer health privacy", "terms", "advertising",
    "ad choices", "cookies", "more",
}

AUTH_FAILURE_MARKERS = (
    "checkpoint", "/login", "login?", "recover", "disabled",
    "security check", "confirm your identity", "enter your password",
    "the password you entered is incorrect", "your account has been disabled",
    "log in to facebook", "forgotten password", "account locked",
)

PID_PATTERNS = [
    re.compile(r'[?&](?:pid|page_id|pageid)=(\d{5,})', re.I),
    re.compile(r'facebook\.com/pages/[^/]+/(\d{5,})', re.I),
    re.compile(r'facebook\.com/profile\.php\?.*\bid=(\d{5,})', re.I),
    re.compile(r'facebook\.com/(\d{5,})(?:[/?#]|$)', re.I),
    re.compile(r'^/(?:pages/[^/]+/)?(\d{5,})(?:[/?#]|$)', re.I),
    re.compile(r'^/profile\.php\?.*\bid=(\d{5,})', re.I),
]


class PageScrapeError(Exception):
    pass


class SessionError(PageScrapeError):
    pass


def _norm(text):
    return re.sub(r"\s+", " ", (text or "").strip()).casefold()


def _clean_name(text):
    text = re.sub(r"\s+", " ", (text or "").strip())
    return text.strip(" \t\r\n|•·-–—")


def extract_pid_from_url(url):
    if not url:
        return ""
    for pattern in PID_PATTERNS:
        m = pattern.search(url)
        if m:
            return m.group(1)
    qs = parse_qs(urlparse(url).query)
    for key in ("pid", "page_id", "pageid", "id"):
        val = (qs.get(key) or [""])[0]
        if re.fullmatch(r"\d{5,}", str(val)):
            return str(val)
    return ""


_SAMESITE_MAP = {
    "strict": "Strict", "lax": "Lax", "none": "None",
    "no_restriction": "None", "unspecified": "Lax", "": "Lax",
}


def _fb_cookie_domain(domain):
    """Return a domain usable on *.facebook.com pages, or '' to skip the cookie."""
    dom = str(domain or "").strip().lower().lstrip(".")
    if not dom:
        return ".facebook.com"
    if dom == "facebook.com" or dom.endswith(".facebook.com"):
        return ".facebook.com"
    return ""


def normalize_cookies(cookies):
    """Sanitize cookie dicts for Selenium's add_cookie (whitelist keys, valid values).

    Drops unrelated-domain and already-expired cookies, normalizes domain/path/
    sameSite/expiry and de-duplicates by name (last value wins).
    """
    out = {}
    now = int(time.time())
    for c in cookies or []:
        if not isinstance(c, dict):
            continue
        name = str(c.get("name") or "").strip()
        if not name:
            continue
        domain = _fb_cookie_domain(c.get("domain"))
        if not domain:
            continue
        value = c.get("value")
        path = str(c.get("path") or "/").strip() or "/"
        if not path.startswith("/"):
            path = "/" + path
        cookie = {
            "name": name,
            "value": "" if value is None else str(value),
            "domain": domain,
            "path": path,
            "secure": bool(c.get("secure", True)),
            "httpOnly": bool(c.get("httpOnly", False)),
            "sameSite": _SAMESITE_MAP.get(str(c.get("sameSite") or "").strip().lower(), "Lax"),
        }
        exp = c.get("expiry", c.get("expirationDate", c.get("expires")))
        try:
            exp_i = int(float(exp)) if exp not in (None, "", -1, "-1") else 0
        except (TypeError, ValueError):
            exp_i = 0
        if exp_i > 0:
            if exp_i <= now:
                continue  # already expired
            cookie["expiry"] = exp_i
        out[name] = cookie
    return list(out.values())


def parse_cookies(raw):
    """Parse a Cookie field (JSON list / Netscape text / 'a=1; b=2' string)."""
    if isinstance(raw, (list, tuple)):
        return normalize_cookies(list(raw))
    raw = str(raw or "").strip()
    if not raw:
        return []
    if raw.lower().startswith("cookie:"):
        raw = raw.split(":", 1)[1].strip()
    cookies = []
    if raw.startswith("["):
        try:
            data = json.loads(raw)
            if isinstance(data, list):
                cookies = [c for c in data if isinstance(c, dict)]
        except json.JSONDecodeError:
            cookies = []
    if not cookies and ("\n" in raw or "\t" in raw):
        for line in raw.splitlines():
            line = line.strip()
            if not line:
                continue
            http_only = False
            if line.startswith("#HttpOnly_"):
                line = line[len("#HttpOnly_"):]
                http_only = True
            elif line.startswith("#"):
                continue
            parts = line.split("\t")
            if len(parts) >= 7:
                domain, _flag, path, secure, expires, name, value = parts[:7]
                cookies.append({
                    "name": name,
                    "value": value,
                    "domain": domain,
                    "path": path,
                    "secure": str(secure).upper() == "TRUE",
                    "httpOnly": http_only,
                    "sameSite": "Lax",
                    "expiry": expires,
                })
    if not cookies and not raw.lstrip().startswith("["):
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
    return normalize_cookies(cookies)


def _fb_page_ready(driver, timeout=10):
    """Wait until the current facebook page has finished loading its document."""
    deadline = time.time() + max(0.5, float(timeout or 0))
    while time.time() < deadline:
        try:
            if driver.execute_script("return document.readyState") == "complete":
                return True
        except Exception:
            pass
        time.sleep(0.25)
    return False


def _on_facebook(driver):
    try:
        return "facebook.com" in str(driver.current_url or "").lower()
    except Exception:
        return False


def _open_cookie_page(driver, url="https://www.facebook.com/"):
    try:
        driver.set_page_load_timeout(45)
    except Exception:
        pass
    try:
        driver.get(url)
    except Exception:
        try:
            driver.execute_script("window.stop();")
        except Exception:
            pass
    _fb_page_ready(driver, 12)


def _add_one_cookie(driver, cookie, log=None):
    """Add one cookie: add_cookie with a retry, then a safe document.cookie fallback."""
    last_error = None
    for _ in range(2):
        try:
            driver.add_cookie(dict(cookie))
            return True
        except Exception as exc:
            last_error = exc
            _fb_page_ready(driver, 3)
    # document.cookie cannot set HttpOnly cookies - never fake it for those.
    if not cookie.get("httpOnly"):
        try:
            part = (f"{cookie['name']}={cookie['value']}; path={cookie.get('path') or '/'}"
                    f"; domain=.facebook.com")
            if cookie.get("secure"):
                part += "; Secure"
            driver.execute_script("document.cookie = arguments[0];", part)
            return True
        except Exception:
            pass
    if log is not None:
        try:
            log(f"Cookie '{cookie.get('name')}' could not be injected: "
                f"{str(last_error).splitlines()[0][:120]}")
        except Exception:
            pass
    return False


def inject_cookies(driver, raw, url="https://www.facebook.com/", log=None, stop_flag=None,
                   attempts=3, verify_names=("c_user", "xs")):
    """Robustly inject account cookies into a fresh Chrome and verify the session.

    * waits for a fully loaded facebook page first (no race with redirects / geo
      lookups - the cause of the intermittent injection failures)
    * sanitizes cookies (valid keys/domain/path/sameSite, drops expired/other-site)
    * retries the whole pass (re-navigating) while critical cookies are missing

    Returns {"ok": bool, "injected": int, "total": int, "missing": [...], "attempts": int}.
    """
    cookies = parse_cookies(raw)
    result = {"ok": False, "injected": 0, "total": len(cookies), "missing": [], "attempts": 0}
    checks = [n for n in (verify_names or ()) if n]
    if not cookies:
        result["missing"] = checks
        return result

    def _stopped():
        if stop_flag is None:
            return False
        try:
            return bool(stop_flag())
        except Exception:
            return False

    for attempt in range(max(1, int(attempts or 1))):
        if _stopped():
            break
        result["attempts"] = attempt + 1
        if attempt > 0 or not _on_facebook(driver):
            _open_cookie_page(driver, url)
        else:
            _fb_page_ready(driver, 6)
        injected = 0
        for c in cookies:
            if _stopped():
                break
            if _add_one_cookie(driver, c, log=log):
                injected += 1
        result["injected"] = injected
        if not checks:
            result["ok"] = injected > 0
            break
        present = set()
        try:
            present = {c.get("name") for c in (driver.get_cookies() or [])}
        except Exception:
            present = set()
        result["missing"] = [n for n in checks if n not in present]
        if not result["missing"]:
            result["ok"] = True
            break
    return result


class PageScraper:
    def __init__(self, entry, chrome_config=None, monitor_index=0, grid_index=0,
                 stop_flag=None, emit_status=None, on_driver=None):
        self.entry = entry or {}
        self.chrome_config = chrome_config or {}
        self.monitor_index = monitor_index
        self.grid_index = grid_index
        self._stop_flag = stop_flag if stop_flag is not None else (lambda: False)
        self._emit_status = emit_status or (lambda msg: None)
        self._on_driver = on_driver
        self.driver = None
        self.profile_dir = None

    def _stopped(self):
        return bool(self._stop_flag())

    def _status(self, msg):
        self._emit_status(msg)

    def _first_element(self, selectors, timeout=3):
        for sel in selectors:
            try:
                el = WebDriverWait(self.driver, timeout).until(
                    EC.presence_of_element_located((By.CSS_SELECTOR, sel))
                )
                if el:
                    return el
            except (TimeoutException, NoSuchElementException):
                continue
        return None

    def _first_clickable(self, selectors, timeout=3):
        for sel in selectors:
            try:
                el = WebDriverWait(self.driver, timeout).until(
                    EC.element_to_be_clickable((By.CSS_SELECTOR, sel))
                )
                if el:
                    return el
            except (TimeoutException, NoSuchElementException, ElementClickInterceptedException):
                continue
        return None

    def _click(self, el):
        try:
            el.click()
            return True
        except (WebDriverException, StaleElementReferenceException):
            try:
                self.driver.execute_script("arguments[0].click();", el)
                return True
            except WebDriverException:
                return False

    def _open_session(self):
        cookie_raw = str(self.entry.get("Cookie", "") or "").strip()
        if not cookie_raw:
            raise SessionError("No cookie data for this account.")

        self._status("Opening browser...")
        self.profile_dir = tempfile.mkdtemp(prefix="fb_getpage_")
        ua = str(self.entry.get("User-Agents", "") or "").strip() or random_line(
            os.path.join(DEVICE_DIR, "chrome_user-agents.txt")
        )
        device = str(self.entry.get("Device", "") or "").strip()
        ip_geo = get_ip_geo()
        lang = (ip_geo or {}).get("locale") or random_line(os.path.join(DEVICE_DIR, "languages.txt"))
        timezone = (ip_geo or {}).get("timezone") or random_line(os.path.join(DEVICE_DIR, "timezones.txt"))

        options = build_chrome_options(
            user_data_dir=self.profile_dir,
            ua=ua,
            lang=lang,
            timezone=timezone,
            scale_factor=self.chrome_config.get("scale_factor", "0.7"),
        )
        if device:
            try:
                options.add_argument(f"--device-name={device}")
            except Exception:
                pass

        service = Service(executable_path=DRIVER_PATH)
        self.driver = webdriver.Chrome(service=service, options=options)
        if callable(self._on_driver):
            try:
                self._on_driver(self.driver)
            except Exception:
                pass
        apply_ip_geo_cdp(self.driver, ip_geo)

        self._status("Injecting cookies...")
        inject_res = inject_cookies(
            self.driver, cookie_raw, log=self._status,
            stop_flag=self._stopped,
        )
        if not inject_res.get("ok"):
            self._status(
                f"Cookie inject incomplete: missing={inject_res.get('missing')} "
                f"injected={inject_res.get('injected')}/{inject_res.get('total')}"
            )

        self.driver.get("https://web.facebook.com")
        try:
            WebDriverWait(self.driver, 10).until(
                lambda d: d.execute_script("return document.readyState") == "complete"
            )
        except TimeoutException:
            pass
        time.sleep(2)

        self._check_session()

        try:
            position_window(
                self.driver,
                self.grid_index,
                grid_columns=int(self.chrome_config.get("grid_columns", 4)),
                monitor_index=self.monitor_index,
            )
        except Exception:
            pass

    def _check_session(self):
        url = (self.driver.current_url or "").lower()
        body = ""
        try:
            body = (self.driver.find_element(By.TAG_NAME, "body").text or "").lower()
        except WebDriverException:
            pass

        if any(marker in url for marker in AUTH_FAILURE_MARKERS):
            raise SessionError("Checkpoint / login required (session expired).")
        if "security check" in body or "confirm your identity" in body:
            raise SessionError("Checkpoint / security check required.")
        if self.driver.find_elements(By.CSS_SELECTOR, 'input[name="email"], input#email'):
            if not self._first_element(AVATAR_SELECTORS, timeout=2):
                raise SessionError("Unauthenticated session (login page).")
        if "log in to facebook" in body and not self._first_element(AVATAR_SELECTORS, timeout=2):
            raise SessionError("Unauthenticated session (expired cookie).")
        if not self._first_element(AVATAR_SELECTORS, timeout=2):
            raise SessionError("Could not find account switcher (session may be expired).")

    def _admin_names(self):
        names = set()
        name = _norm(self.entry.get("Name", ""))
        if name:
            names.add(name)
        uid = str(self.entry.get("UID", "") or "").strip()
        if uid:
            names.add(uid)
        try:
            cookies = self.driver.get_cookies()
        except WebDriverException:
            cookies = []
        for c in cookies:
            if c.get("name") in ("c_user", "uid"):
                names.add(str(c.get("value", "")))
        return {n for n in names if n}

    def _admin_ids(self):
        ids = set()
        uid = str(self.entry.get("UID", "") or "").strip()
        if uid.isdigit():
            ids.add(uid)
        try:
            for c in self.driver.get_cookies():
                if c.get("name") in ("c_user", "uid"):
                    val = str(c.get("value", "") or "")
                    if val.isdigit():
                        ids.add(val)
        except WebDriverException:
            pass
        return ids

    def _add_candidate(self, text, pid, collected, pid_map, admin_names, admin_ids):
        name = _clean_name(text)
        norm = _norm(name)
        if not norm or len(norm) > 120 or norm in UI_LABELS or norm in admin_names:
            return
        if any(label in norm for label in (
            "settings & privacy", "log out", "see all profiles",
            "page suggestions", "unread", "notification",
        )):
            return
        if re.search(r"\b\d+[smhdwy]$", norm):
            return
        if re.fullmatch(r"[\d\W_]+", norm) or "http" in norm or "@" in norm:
            return
        if pid in admin_ids:
            return
        if norm not in collected:
            collected[norm] = name
        if pid and not pid_map.get(norm):
            pid_map[norm] = pid

    def _element_text(self, el):
        try:
            text = self.driver.execute_script(
                "return arguments[0].innerText || arguments[0].textContent || '';", el
            )
        except WebDriverException:
            text = ""
        return _clean_name(text or el.text or el.get_attribute("aria-label") or "")

    def _collect_menu_entries(self, admin_names, admin_ids, collected, pid_map):
        try:
            body_text = self.driver.find_element(By.TAG_NAME, "body").text or ""
        except WebDriverException:
            body_text = ""
        saw_see_all = SEE_ALL_TEXT in _norm(body_text)

        try:
            switch_items = self.driver.find_elements(
                By.CSS_SELECTOR, '[aria-label^="Switch to "]'
            )
        except WebDriverException:
            switch_items = []
        for el in switch_items:
            if self._stopped():
                break
            try:
                name = _clean_name((el.get_attribute("aria-label") or "")[len("Switch to "):])
            except WebDriverException:
                continue
            self._add_candidate(name, "", collected, pid_map, admin_names, admin_ids)

        try:
            links = self.driver.find_elements(By.CSS_SELECTOR, "a[href]")
        except WebDriverException:
            links = []
        for el in links:
            if self._stopped():
                break
            try:
                href = el.get_attribute("href") or ""
                text = self._element_text(el)
            except WebDriverException:
                continue
            if any(tok in href.lower() for tok in ("notif_id=", "notif_t=", "ref=notif")):
                continue
            pid = extract_pid_from_url(href)
            if not pid:
                continue
            self._add_candidate(text, pid, collected, pid_map, admin_names, admin_ids)
        return saw_see_all

    def _expand_and_collect(self, admin_names, admin_ids, collected, pid_map):
        saw_see_all = self._collect_menu_entries(admin_names, admin_ids, collected, pid_map)
        if not saw_see_all or self._stopped():
            return
        see_all = self._first_clickable(['[aria-label="See all profiles"]'], timeout=3)
        if not see_all:
            try:
                see_all = WebDriverWait(self.driver, 2).until(
                    EC.element_to_be_clickable((
                        By.XPATH,
                        "//div[@role='button'][normalize-space(.)='See all profiles']",
                    ))
                )
            except (TimeoutException, NoSuchElementException, ElementClickInterceptedException):
                return
        self._status("Opening 'See all profiles'...")
        if not self._click(see_all):
            return
        time.sleep(2)
        self._collect_menu_entries(admin_names, admin_ids, collected, pid_map)

    def _resolve_missing_pids(self, names, pid_map):
        for name in names:
            if self._stopped():
                break
            key = _norm(name)
            if pid_map.get(key):
                continue
            pid = extract_pid_from_url(self.driver.current_url)
            if pid and len(names) == 1:
                pid_map[key] = pid
                continue
            try:
                link = WebDriverWait(self.driver, 2).until(
                    EC.presence_of_element_located((
                        By.XPATH,
                        f"//a[normalize-space(.)={json.dumps(name)}]",
                    ))
                )
            except (TimeoutException, NoSuchElementException):
                continue
            href = ""
            try:
                href = link.get_attribute("href") or ""
            except WebDriverException:
                pass
            pid = extract_pid_from_url(href)
            if not pid:
                before = self.driver.current_url
                if self._click(link):
                    time.sleep(1.5)
                    pid = extract_pid_from_url(self.driver.current_url)
                    if not pid:
                        try:
                            for c in self.driver.get_cookies():
                                pid = extract_pid_from_url(f"?pid={c.get('value')}") if c.get("name") in ("page_id", "pid") else ""
                                if pid:
                                    break
                        except WebDriverException:
                            pass
                    try:
                        if before and before != self.driver.current_url:
                            self.driver.back()
                            time.sleep(1.5)
                    except WebDriverException:
                        pass
            if pid:
                pid_map[key] = pid

    def scrape(self):
        self._open_session()
        self._status("Opening account switcher...")
        avatar = self._first_clickable(AVATAR_SELECTORS, timeout=4)
        if not avatar:
            raise PageScrapeError("Profile avatar not found.")
        if not self._click(avatar):
            raise PageScrapeError("Could not open account switcher.")
        time.sleep(1.5)

        admin_names = self._admin_names()
        admin_ids = self._admin_ids()
        collected = {}
        pid_map = {}

        self._collect_menu_entries(admin_names, admin_ids, collected, pid_map)
        self._expand_and_collect(admin_names, admin_ids, collected, pid_map)

        names = list(collected.values())
        self._resolve_missing_pids(names, pid_map)
        self._status(f"Found {len(names)} page(s)")
        return [{"Page Name": name, "PID": pid_map.get(_norm(name), "")} for name in names]

    def cleanup(self):
        if self.driver:
            try:
                self.driver.quit()
            except Exception:
                pass
            self.driver = None
        if self.profile_dir:
            try:
                shutil.rmtree(self.profile_dir, ignore_errors=True)
            except Exception:
                pass
            self.profile_dir = None


class GetPageWorker(QObject):
    finished = Signal()
    error = Signal(str)
    progress = Signal(str, int)
    pages_found = Signal(int, list)
    driver_ready = Signal(object)

    def __init__(self, entry, data_idx, visual_row, chrome_config=None,
                 monitor_index=0, grid_index=0):
        super().__init__()
        self.entry = entry
        self._data_idx = data_idx
        self._visual_row = visual_row
        self._chrome_config = chrome_config or {}
        self._monitor_index = monitor_index
        self._grid_index = grid_index
        self._stop_flag = False
        self.scraper = None

    def _emit_status(self, msg):
        self.progress.emit(msg, self._visual_row)

    def stop(self):
        self._stop_flag = True
        if self.scraper and self.scraper.driver:
            QMetaObject.invokeMethod(self, "_quit_driver", Qt.ConnectionType.QueuedConnection)

    @Slot()
    def _quit_driver(self):
        if self.scraper:
            self.scraper.cleanup()

    def run(self):
        self.scraper = PageScraper(
            self.entry,
            chrome_config=self._chrome_config,
            monitor_index=self._monitor_index,
            grid_index=self._grid_index,
            stop_flag=lambda: self._stop_flag,
            emit_status=self._emit_status,
            on_driver=lambda drv: self.driver_ready.emit(drv),
        )
        try:
            pages = self.scraper.scrape()
            if not self._stop_flag:
                self.pages_found.emit(self._data_idx, pages)
        except (SessionError, PageScrapeError) as e:
            if not self._stop_flag:
                self._emit_status(str(e))
                self.error.emit(str(e))
        except WebDriverException as e:
            if not self._stop_flag:
                msg = f"Browser error: {str(e).splitlines()[0]}"
                self._emit_status(msg)
                self.error.emit(msg)
        except Exception as e:
            if not self._stop_flag:
                msg = f"Get Page failed: {e}"
                self._emit_status(msg)
                self.error.emit(msg)
        finally:
            self.scraper.cleanup()
            self.finished.emit()
