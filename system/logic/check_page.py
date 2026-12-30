import os
import re
import shutil
import tempfile
import time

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
from system.logic.get_page import inject_cookies
from system.logic.ip_geo import get_ip_geo, apply_ip_geo_cdp

AUTH_FAILURE_MARKERS = (
    "checkpoint", "/login", "login?", "recover", "disabled",
    "security check", "confirm your identity", "enter your password",
    "log in to facebook", "forgotten password", "account locked",
)

SWITCH_BUTTON_SELECTORS = [
    '//div[@role="button" and @aria-label="Switch Now"]',
    '//*[normalize-space(text())="Switch Now"]/ancestor::div[@role="button"]',
]

MONETIZATION_URL = "https://www.facebook.com/professional_dashboard/monetization/"
CONTENT_MONETIZATION_URL = "https://www.facebook.com/professional_dashboard/monetization/content_monetization/"
INSIGHTS_VIEWS_URL = "https://www.facebook.com/professional_dashboard/profile_insights/views/"


class CheckPageError(Exception):
    pass


class SessionError(CheckPageError):
    pass


def _parse_monetization_status(body):
    low = (body or "").lower()
    if any(k in low for k in (
        "not yet eligible", "not eligible", "invite only",
        "only available by invitation", "get notified when you can join",
    )):
        return "Not Eligible"
    if any(k in low for k in ("restricted", "policy violation", "monetization restricted")):
        return "Restricted"
    if any(k in low for k in ("monetization is active", "currently active", "active earnings", "you're earning")):
        return "Active"
    if any(k in low for k in ("you're eligible", "eligible for content monetization", "apply now", "join now")):
        return "Eligible"
    return "Unknown"


def _parse_followers(body):
    text = (body or "").replace("\n", " ").replace("\xa0", " ")
    if re.search(r"\bno followers yet\b", text, re.I):
        return "0"
    patterns = [
        r"([\d][\d,]*(?:\.\d+)?\s*[KkMmBb]?)\s+followers?\b",
        r"followers?\s*[:\-]?\s*([\d][\d,]*(?:\.\d+)?\s*[KkMmBb]?)\b",
        r"([\d][\d,]*(?:\.\d+)?\s*[KkMmBb]?)\s+people follow this\b",
        r"([\d][\d,]*(?:\.\d+)?\s*[KkMmBb]?)\s+likes?\s*[•·|]\s*([\d][\d,]*(?:\.\d+)?\s*[KkMmBb]?)\s+followers?\b",
    ]
    for pat in patterns:
        m = re.search(pat, text, re.I)
        if m:
            val = m.group(m.lastindex or 1)
            return (val or "").strip().replace(" ", "")
    return ""


def _parse_views(body):
    text = (body or "").replace("\n", " ").replace("\xa0", " ")
    patterns = [
        r"\bviews?\b[^\d]{0,40}([\d][\d,]*(?:\.\d+)?\s*[KkMmBb]?)\b",
        r"([\d][\d,]*(?:\.\d+)?\s*[KkMmBb]?)\s+views?\b",
        r"\breach\b[^\d]{0,40}([\d][\d,]*(?:\.\d+)?\s*[KkMmBb]?)\b",
        r"([\d][\d,]*(?:\.\d+)?\s*[KkMmBb]?)\s+reach\b",
    ]
    for pat in patterns:
        m = re.search(pat, text, re.I)
        if m:
            return (m.group(1) or "").strip().replace(" ", "")
    return ""


class CheckPageWorker(QObject):
    finished = Signal()
    error = Signal(str)
    progress = Signal(str, int)
    result = Signal(int, str, dict, str)
    failed = Signal(int, str, str)
    driver_ready = Signal(object)

    def __init__(self, entry, page, data_idx, action, cat_name, visual_row,
                 chrome_config=None, monitor_index=0, grid_index=0):
        super().__init__()
        self.entry = entry or {}
        self.page = page or {}
        self.data_idx = int(data_idx)
        self.action = str(action or "")
        self.cat_name = str(cat_name or "")
        self._visual_row = visual_row
        self._chrome_config = chrome_config or {}
        self._monitor_index = monitor_index
        self._grid_index = grid_index
        self._stop_flag = False
        self.driver = None
        self.profile_dir = None

    def _emit_status(self, msg):
        self.progress.emit(msg, self.data_idx)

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
        if self.profile_dir:
            try:
                shutil.rmtree(self.profile_dir, ignore_errors=True)
            except Exception:
                pass
            self.profile_dir = None

    def _first_clickable(self, selectors, timeout=3, by=By.XPATH):
        for sel in selectors:
            try:
                el = WebDriverWait(self.driver, timeout).until(
                    EC.element_to_be_clickable((by, sel))
                )
                if el:
                    return el
            except (TimeoutException, NoSuchElementException, ElementClickInterceptedException, WebDriverException):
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
            raise SessionError("No cookie data for admin account.")

        self._emit_status("Opening browser...")
        self.profile_dir = tempfile.mkdtemp(prefix="fb_check_")
        ua = str(self.entry.get("User-Agents", "") or "").strip() or random_line(
            os.path.join(DEVICE_DIR, "chrome_user-agents.txt")
        )
        ip_geo = get_ip_geo()
        lang = (ip_geo or {}).get("locale") or random_line(os.path.join(DEVICE_DIR, "languages.txt"))
        timezone = (ip_geo or {}).get("timezone") or random_line(os.path.join(DEVICE_DIR, "timezones.txt"))

        options = build_chrome_options(
            user_data_dir=self.profile_dir,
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
        apply_ip_geo_cdp(self.driver, ip_geo)

        self._emit_status("Injecting cookies...")
        self.driver.get("https://web.facebook.com")
        time.sleep(1.5)
        inject_res = inject_cookies(
            self.driver, cookie_raw, log=self._emit_status,
            stop_flag=lambda: self._stop_flag,
        )
        if not inject_res.get("ok"):
            self._emit_status(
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
                self._grid_index,
                grid_columns=int(self._chrome_config.get("grid_columns", 4)),
                monitor_index=self._monitor_index,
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
        if "log in to facebook" in body and not self.driver.find_elements(
            By.CSS_SELECTOR, '[aria-label="Account"], [aria-label="Account, your profile"]'
        ):
            raise SessionError("Unauthenticated session (expired cookie).")

    def _page_url(self):
        pid = re.sub(r"\D", "", str(self.page.get("PID", "") or ""))
        if pid.isdigit():
            return f"https://web.facebook.com/{pid}/"
        name = str(self.page.get("Page Name", "") or "").strip()
        if name:
            from urllib.parse import quote
            return f"https://web.facebook.com/search/top?q={quote(name)}"
        return "https://web.facebook.com/"

    def _switch_into_page(self):
        page_name = str(self.page.get("Page Name", "") or self.page.get("PID", ""))
        self._emit_status(f"Opening page: {page_name}")
        self.driver.get(self._page_url())
        time.sleep(4)
        switch_btn = self._first_clickable(SWITCH_BUTTON_SELECTORS, timeout=3, by=By.XPATH)
        if switch_btn and self._click(switch_btn):
            self._emit_status(f"Switching into Page: {page_name}")
            time.sleep(5)
        self._check_session()

    def _body_text(self):
        return self.driver.find_element(By.TAG_NAME, "body").text or ""

    def _check_monetization(self):
        self._emit_status("Checking Content Monetization...")
        self.driver.get(MONETIZATION_URL)
        time.sleep(5)
        body = self._body_text()
        if "this page isn't available" in body.lower() or "checkpoint" in (self.driver.current_url or "").lower():
            self.driver.get(CONTENT_MONETIZATION_URL)
            time.sleep(5)
            body = self._body_text()
        elif "content monetization" in body:
            links = [a for a in self.driver.find_elements(By.TAG_NAME, "a")
                     if (a.text or "").strip().lower() == "content monetization"]
            if links and self._click(links[0]):
                time.sleep(5)
                body = self._body_text()
        self._check_session()
        status = _parse_monetization_status(body)
        if status == "Unknown" and "not yet eligible" in body.lower():
            status = "Not Eligible"
        return {"monetization": status}

    def _followers_from_dom(self):
        try:
            data = self.driver.execute_script(r"""
                const texts = [];
                const seen = new Set();
                const push = (s) => {
                    s = (s || '').replace(/\s+/g, ' ').trim();
                    if (s && !seen.has(s) && s.length < 200) { seen.add(s); texts.push(s); }
                };
                const followerLinks = [];
                const anchors = Array.from(document.querySelectorAll('a[href], [role="link"]'));
                for (const a of anchors) {
                    const href = (a.getAttribute('href') || '').toLowerCase();
                    const txt = (a.innerText || a.textContent || '').trim();
                    const aria = (a.getAttribute('aria-label') || '').trim();
                    const isFollower = href.includes('sk=followers') || /\/followers\b/.test(href) || /follower/i.test(txt) || /follower/i.test(aria);
                    if (isFollower) {
                        push(txt); push(aria);
                        followerLinks.push({txt, aria, href});
                        let p = a.parentElement;
                        for (let i=0; i<4 && p; i++) {
                            const pt = (p.innerText || '').trim();
                            if (pt.length < 200) push(pt);
                            p = p.parentElement;
                        }
                    }
                }
                for (const el of document.querySelectorAll('span,div,strong,h2,h3,a')) {
                    const txt = (el.innerText || el.textContent || '').replace(/\s+/g,' ').trim();
                    if (txt && txt.length < 140 && (/follower/i.test(txt) || /people follow this/i.test(txt))) push(txt);
                    const aria = (el.getAttribute && (el.getAttribute('aria-label') || '')) || '';
                    if (aria && /follower/i.test(aria)) push(aria);
                    if (/^followers?$/i.test(txt)) {
                        const p = el.parentElement;
                        if (p) push((p.innerText || '').trim());
                        let sib = el.previousElementSibling;
                        for (let i=0; i<3 && sib; i++) {
                            const st = (sib.innerText || sib.textContent || '').replace(/\s+/g,' ').trim();
                            if (st) push(st + ' followers');
                            sib = sib.previousElementSibling;
                        }
                        if (p) {
                            let ps = p.previousElementSibling;
                            for (let i=0; i<2 && ps; i++) {
                                const st = (ps.innerText || ps.textContent || '').replace(/\s+/g,' ').trim();
                                if (st) push(st + ' followers');
                                ps = ps.previousElementSibling;
                            }
                        }
                    }
                }
                const meta = document.querySelector('meta[name="description"]');
                if (meta) push(meta.getAttribute('content') || '');
                const body = (document.body && (document.body.innerText || document.body.textContent) || '').replace(/\s+/g,' ').trim();
                if (body) {
                    const m = body.match(/([\d][\d,]*(?:\.\d+)?\s*[KkMmBb]?)\s+followers?\b/i);
                    if (m) push(m[0]);
                    const m2 = body.match(/followers?\s*[:\-]?\s*([\d][\d,]*(?:\.\d+)?\s*[KkMmBb]?)/i);
                    if (m2) push(m2[0]);
                }
                return {texts: texts.slice(0, 120), followerLinks: followerLinks.slice(0, 30), body: body.slice(0, 8000)};
            """) or {}
        except WebDriverException:
            data = {}
        texts = (data.get("texts") or []) if isinstance(data, dict) else []
        links = (data.get("followerLinks") or []) if isinstance(data, dict) else []
        body = str(data.get("body") or "") if isinstance(data, dict) else ""

        for txt in texts:
            v = _parse_followers(txt)
            if v:
                return v

        # Follower link exists but text may be just a number or formatted oddly
        for link in links:
            if not isinstance(link, dict):
                continue
            txt = str(link.get("txt") or "").strip()
            aria = str(link.get("aria") or "").strip()
            href = str(link.get("href") or "").lower()
            for candidate in (txt, aria):
                if not candidate:
                    continue
                v = _parse_followers(candidate)
                if v:
                    return v
                m = re.search(r"([\d][\d,]*(?:\.\d+)?\s*[KkMmBb]?)", candidate)
                if m and ("follower" in href or "follower" in candidate.lower()):
                    return m.group(1).strip().replace(" ", "")
            # href indicates followers but text empty/odd; try number-only
            if "follower" in href:
                m = re.search(r"([\d][\d,]*(?:\.\d+)?\s*[KkMmBb]?)", txt)
                if m:
                    return m.group(1).strip().replace(" ", "")

        if body:
            v = _parse_followers(body)
            if v:
                return v
        return ""

    def _check_reach(self):
        self._emit_status("Checking Reach / Follower...")
        self.driver.get(self._page_url())
        time.sleep(4)
        body = self._body_text()
        followers = _parse_followers(body) or self._followers_from_dom()
        if not followers:
            for a in self.driver.find_elements(By.TAG_NAME, "a"):
                try:
                    href = (a.get_attribute("href") or "").lower()
                    txt = (a.text or "").strip()
                    aria = (a.get_attribute("aria-label") or "").strip()
                    hay = f"{txt} {aria}"
                    if "sk=followers" in href or "/followers" in href or "follower" in hay.lower():
                        followers = _parse_followers(txt) or _parse_followers(aria)
                        if followers:
                            break
                except WebDriverException:
                    continue
        if not followers:
            pid = re.sub(r"\D", "", str(self.page.get("PID", "") or ""))
            urls = []
            if pid.isdigit():
                urls = [
                    f"https://web.facebook.com/profile.php?id={pid}&sk=followers",
                    f"https://web.facebook.com/{pid}/followers/",
                ]
            for url in urls:
                try:
                    self._emit_status("Checking followers page...")
                    self.driver.get(url)
                    time.sleep(4)
                    body = self._body_text()
                    followers = _parse_followers(body) or self._followers_from_dom()
                    if followers:
                        break
                except WebDriverException:
                    continue
        self._check_session()

        self._emit_status("Checking Reach analytics...")
        self.driver.get(INSIGHTS_VIEWS_URL)
        time.sleep(6)
        body = self._body_text()
        self._check_session()
        views = _parse_views(body)
        if not views:
            try:
                data = self.driver.execute_script(r"""
                    const texts = [];
                    const push = (s) => { s=(s||'').replace(/\s+/g,' ').trim(); if(s && s.length<180) texts.push(s); };
                    for (const el of document.querySelectorAll('span,div,strong,h1,h2,h3')) {
                        const t=(el.innerText||el.textContent||'').replace(/\s+/g,' ').trim();
                        if(t && (/view/i.test(t) || /reach/i.test(t))) push(t);
                    }
                    return texts.slice(0,120);
                """) or []
                for t in data:
                    views = _parse_views(t)
                    if views:
                        break
            except WebDriverException:
                pass
        if not views:
            try:
                src = (self.driver.page_source or "")
                m = re.search(r'"(views|reach)"[^0-9]{0,40}([0-9][0-9,]*(?:\.[0-9]+)?[KkMmBb]?)', src, re.I)
                if m:
                    views = (m.group(2) or "").strip().replace(" ", "")
            except WebDriverException:
                pass

        if not followers and not views:
            raise CheckPageError("Follower/Reach not found.")
        reach_text = f"Reach: {views or 'N/A'} | Followers: {followers or 'N/A'}"
        return {"reach": reach_text}

    def run(self):
        try:
            self._open_session()
            self._switch_into_page()
            if self.action == "check_monetization":
                updates = self._check_monetization()
                description = "Check Monetization done"
            elif self.action == "check_reach":
                updates = self._check_reach()
                description = "Check Reach/Follower done"
            else:
                raise CheckPageError(f"Unknown action: {self.action}")
            self.result.emit(self.data_idx, description, dict(updates), self.cat_name)
            self._emit_status(f"{description}: {', '.join(f'{k}={v}' for k, v in updates.items())}")
        except (SessionError, CheckPageError) as e:
            if not self._stop_flag:
                msg = str(e)
                self._emit_status(msg)
                self.error.emit(msg)
                self.failed.emit(self.data_idx, msg, self.cat_name)
        except WebDriverException as e:
            if not self._stop_flag:
                msg = f"Browser error: {str(e).splitlines()[0]}"
                self._emit_status(msg)
                self.error.emit(msg)
                self.failed.emit(self.data_idx, msg, self.cat_name)
        except Exception as e:
            if not self._stop_flag:
                msg = f"Check Page failed: {e}"
                self._emit_status(msg)
                self.error.emit(msg)
                self.failed.emit(self.data_idx, msg, self.cat_name)
        finally:
            self._quit_driver()
            self.finished.emit()
