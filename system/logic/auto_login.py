import html as html_mod
import json
import os
import random
import re
import shutil
import tempfile
import time
import pyotp
import requests
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException, NoSuchElementException, StaleElementReferenceException, WebDriverException
from PySide6.QtWidgets import QDialog, QVBoxLayout, QHBoxLayout, QGroupBox, QLabel, QPushButton, QLayout, QCheckBox
from PySide6.QtCore import Qt, QObject, Signal, QMetaObject, Slot
from system.logic.browser import random_line, normalize_2fa_secret, DEVICE_DIR, DRIVER_PATH
from system.logic.chrome_option import build_chrome_options, position_window, get_chrome_option, DEFAULT_GRID_COLUMNS
from system.logic.ip_geo import get_ip_geo, apply_ip_geo_cdp, get_ip_geo_from_browser
from system.logic.checkuid import check_uid
STATUS_TAG = '[LOGIN]'


def _tag_status(msg):
    text = str(msg or '').strip()
    if not text:
        return ''
    if text.startswith('['):
        end = text.find(']')
        if 0 < end <= 16:
            text = text[end + 1:].strip()
    return f'{STATUS_TAG} {text}' if text else ''


MOBILE_FACEBOOK_URL = 'https://m.facebook.com/'
MOBILE_FACEBOOK_URL_EN = 'https://m.facebook.com/?locale=en_US'
ENGLISH_ACCEPT_LANGUAGE = 'en-US,en;q=0.9'
DEVICES = {'iPhone 16 Pro Max': {'width': 440, 'height': 956, 'pixelRatio': 3, 'userAgent': 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.0 Mobile/15E148 Safari/604.1'}, 'iPhone 15 Pro Max': {'width': 430, 'height': 932, 'pixelRatio': 3, 'userAgent': 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.5 Mobile/15E148 Safari/604.1'}, 'iPhone 15': {'width': 393, 'height': 852, 'pixelRatio': 3, 'userAgent': 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.5 Mobile/15E148 Safari/604.1'}, 'iPhone 14 Pro Max': {'width': 430, 'height': 932, 'pixelRatio': 3, 'userAgent': 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_3 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.3 Mobile/15E148 Safari/604.1'}, 'iPhone 14': {'width': 390, 'height': 844, 'pixelRatio': 3, 'userAgent': 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_3 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.3 Mobile/15E148 Safari/604.1'}}
RANDOM_DEVICE = 'Random'
CHROME_VERSIONS = ('120.0.0.0', '121.0.0.0', '122.0.0.0', '124.0.0.0', '126.0.0.0', '128.0.0.0', '129.0.0.0', '131.0.0.0')
TEXT_TAGS = ('button', "div[@role='button']", 'span', 'a', 'label', "input[@type='submit']")
SECURITY_CHECK_HOLD = 'Security Check / Hold'
SECURITY_CHECK_STALL_LIMIT = 0
SECURITY_CHECK_POST_RELOAD_LIMIT = 0
SECURITY_CHECK_RELOAD_ENABLED = False
SECURITY_CHECK_WAIT_MARKERS = ('running security checks', 'please wait while we verify', 'confirming', 'automatically redirected', 'automatically redirected in')
ENABLE_PRE_LOGIN_BROWSER_GEO = False
OVERWRITE_IMPORTED_UID = False
COOKIE_SEPARATOR = '; '

def _seed_chrome_preferences(profile_dir):
    try:
        default_dir = os.path.join(profile_dir, 'Default')
        os.makedirs(default_dir, exist_ok=True)
        prefs_path = os.path.join(default_dir, 'Preferences')
        prefs = {}
        if os.path.exists(prefs_path):
            try:
                with open(prefs_path, 'r', encoding='utf-8') as f:
                    prefs = (json.load(f) or {})
            except Exception:
                prefs = {}
        prefs.setdefault('credentials_enable_service', False)
        prefs.setdefault('profile', {})
        prefs['profile']['password_manager_enabled'] = False
        prefs['profile']['password_manager_leak_detection'] = False
        prefs.setdefault('autofill', {})
        prefs['autofill']['enabled'] = False
        prefs['autofill']['profile_enabled'] = False
        prefs['autofill']['credit_card_enabled'] = False
        prefs.setdefault('translate', {})
        prefs['translate']['enabled'] = False
        prefs['translate_blocked_languages'] = ['en']
        with open(prefs_path, 'w', encoding='utf-8') as f:
            json.dump(prefs, f)
    except Exception:
        return None

def _remove_dir_retry(path, attempts=5, delay=0.25):
    if (not path or not os.path.exists(path)):
        return None
    for _ in range(attempts):
        try:
            shutil.rmtree(path, ignore_errors=False)
        except Exception:
            time.sleep(delay)
            continue
        else:
            return None
    shutil.rmtree(path, ignore_errors=True)

class SecurityCheckStallTracker:
    def __init__(self, limit=SECURITY_CHECK_STALL_LIMIT, post_reload_limit=SECURITY_CHECK_POST_RELOAD_LIMIT, allow_reload=SECURITY_CHECK_RELOAD_ENABLED):
        self.limit = limit
        self.post_reload_limit = post_reload_limit
        self.allow_reload = allow_reload
        self.stalls = 0
        self.started_at = None
        self.reloaded = False

    def observe(self, waiting, now, url_label, emit_status, do_reload, has_iframe_challenge=False):
        if not waiting:
            self.stalls = 0
            self.started_at = None
            self.reloaded = False
            return 'continue'
        if self.started_at is None:
            self.started_at = now
        elapsed = now - self.started_at
        threshold = self.limit if not self.allow_reload else self.post_reload_limit
        emit_status(f"{SECURITY_CHECK_HOLD} - running security checks ({elapsed:.0f}s elapsed, url={url_label}, stall {(self.stalls + 1)}/{threshold})")
        self.stalls += 1
        if self.stalls < threshold:
            return 'continue'
        if self.allow_reload and not self.reloaded:
            self.reloaded = True
            self.stalls = 0
            emit_status(f"{SECURITY_CHECK_HOLD} - no redirect after {elapsed:.0f}s (url={url_label}); attempting controlled reload...")
            do_reload()
            return 'reload'
        emit_status(f"{SECURITY_CHECK_HOLD} - Stuck at security check ({elapsed:.0f}s, url={url_label})")
        return 'fail'

IPHONE_DEVICES = ('iPhone 16 Pro Max', 'iPhone 15 Pro Max', 'iPhone 15', 'iPhone 14 Pro Max', 'iPhone 14')

def random_device_profile(prefer_iphone=True):
    pool = list(DEVICES)
    if not pool:
        pool = list(DEVICES)
    if not pool:
        raise RuntimeError('DEVICES is empty — cannot build a random device profile')
    name = random.choice(pool)
    prof = dict(DEVICES[name])
    ua = prof.get('userAgent', '')
    if 'Chrome/' in ua:
        ver = random.choice(CHROME_VERSIONS)
        ua = re.sub('Chrome/[0-9.]+', f"Chrome/{ver}", ua)
    prof['userAgent'] = ua
    prof['name'] = name
    return prof

def _clean_profile_name(raw):
    try:
        txt = html_mod.unescape((raw or '')).strip()
    except Exception:
        if not raw:
            raw
        txt = ''.strip()
    if not txt:
        return ''
    txt = re.sub('^\\(\\d+\\+?\\)\\s*', '', txt)
    for sep in (' | ', ' – ', ' — ', ' · ', ' |', ' - '):
        if sep in txt:
            txt = txt.split(sep)[0].strip()
    if not txt or len(txt) < 2:
        return ''
    low = txt.lower()
    if low in ('facebook', 'meta', 'log in', 'log into facebook', 'login', 'home', 'profile', 'error', 'error page'):
        return ''
    if low.startswith(('log in', 'log into', 'sign up', 'see posts', 'view ', 'welcome to facebook')):
        return ''
    if 'not supported' in low or "isn't supported" in low or 'isn’t supported' in low or 'unsupported' in low or 'update your browser' in low:
        return ''
    if 'confirm your' in low or 'confirm email' in low or 'confirm phone' in low or 'verify your' in low or 'verification' in low or 'confirmation code' in low or 'check your email' in low or 'security check' in low:
        return ''
    return txt[:80]

def _name_from_html(html):
    if not html:
        return ''
    candidates = []
    m = re.search('<meta[^>]+property=["\\\']og:title["\\\'][^>]+content=["\\\']([^"\\\']+)["\\\']', html, re.I)
    if not m:
        m = re.search('<meta[^>]+content=["\\\']([^"\\\']+)["\\\'][^>]+property=["\\\']og:title["\\\']', html, re.I)
    if m:
        candidates.append(m.group(1))
    m = re.search('<title[^>]*>(.*?)</title>', html, (re.I | re.S))
    if m:
        candidates.append(m.group(1))
    m = re.search('"NAME":"((?:[^"\\\\]|\\\\.){2,80})"', html)
    if m:
        candidates.append(m.group(1))
    m = re.search('"user":\\{[^{}]*?"name":"((?:[^"\\\\]|\\\\.){2,80})"', html)
    if m:
        candidates.append(m.group(1))
    for raw in candidates:
        name = _clean_profile_name(raw)
        if not name:
            continue
        return name
    return ''

class AutoLoginWorker(QObject):
    finished = Signal()
    error = Signal(str)
    progress = Signal(str, int)
    step_done = Signal(int)
    driver_ready = Signal(object)
    META_POPUP_STUCK_LIMIT = 5
    OTP_INPUT_SELECTORS = ('input[name="approvals_code"]', 'input[autocomplete="one-time-code"]', 'input[type="text"][inputmode="numeric"]', 'input[type="tel"]', 'input[aria-label*="code" i]', 'input[placeholder*="code" i]')
    def __init__(self, entry, visual_row, monitor_index=0, chrome_config=None, grid_index=0, use_mail=False, use_uid=False, no_2fa=False):
        super().__init__()
        self.entry = entry
        self._visual_row = visual_row
        self._monitor_index = monitor_index
        self._chrome_config = chrome_config or {}
        self._grid_index = grid_index
        self._use_mail = bool(use_mail)
        self._use_uid = bool(use_uid)
        self._no_2fa = bool(no_2fa)
        self.driver = None
        self._profile_dir = None
        self._stop_flag = False

    def _emit_status(self, msg):
        self.progress.emit(_tag_status(msg), self._visual_row)

    def stop(self):
        self._stop_flag = True
        if self.driver:
            QMetaObject.invokeMethod(self, '_quit_driver', Qt.ConnectionType.QueuedConnection)
            return None

    @Slot()
    def _quit_driver(self):
        if self.driver:
            try:
                self.driver.quit()
            except Exception:
                pass
            self.driver = None
            return None

    def _cleanup_profile(self):
        if self._profile_dir:
            _remove_dir_retry(self._profile_dir)
            self._profile_dir = None
            return None

    def _pause(self, min_s=0.4, max_s=1.2):
        time.sleep(random.uniform(min_s, max_s))

    def _body_text(self):
        try:
            return (self.driver.execute_script("return document.body ? document.body.innerText : ''") or '').lower()
        except Exception:
            try:
                return (self.driver.find_element(By.TAG_NAME, 'body').text or '').lower()
            except Exception:
                return ''

    def _text_xpath(self, text, exact=True):
        if "'" in text:
            escaped = (('concat(' + ','.join((f"'{p}'" for p in text.split("'")))) + ')')
        else:
            escaped = f"'{text}'"
        parts = []
        for tag in TEXT_TAGS:
            if exact:
                parts.append(f".//{tag}[normalize-space()={escaped}]")
            else:
                parts.append(f".//{tag}[contains(., {escaped})]")
        return ' | '.join(parts)

    def _wait_for_any(self, selectors, timeout=15):
        return self._find_first(selectors, timeout=timeout)

    def _find_first(self, selectors, timeout=0):
        deadline = (time.time() + max(0, timeout))
        while True:
            for sel in selectors:
                try:
                    by = By.XPATH if sel.startswith('//') or sel.startswith('.//') else By.CSS_SELECTOR
                    for el in self.driver.find_elements(by, sel):
                        try:
                            if el.is_displayed():
                                return el
                        except StaleElementReferenceException:
                            continue
                        except Exception:
                            continue
                except Exception:
                    continue
            if (time.time() >= deadline or self._stop_flag):
                break
            time.sleep(0.3)

    def _click_el(self, el):
        try:
            el.click()
        except Exception:
            try:
                self.driver.execute_script('arguments[0].click();', el)
                return True
            except Exception:
                pass
            return False
        else:
            return True

    def _human_click(self, el):
        try:
            self.driver.execute_script("arguments[0].scrollIntoView({block:'center'});", el)
        except Exception:
            pass
        self._pause(0.15, 0.4)
        ok = self._click_el(el)
        if ok:
            self._pause(0.2, 0.5)
        return ok

    def _human_type(self, el, text):
        try:
            el.clear()
        except Exception:
            pass
        self._pause(0.15, 0.4)
        for ch in text:
            if self._stop_flag:
                return False
            try:
                el.send_keys(ch)
            except Exception:
                return False
            time.sleep(random.uniform(0.05, 0.16))
            if random.random() < 0.08:
                time.sleep(random.uniform(0.15, 0.45))
        return True

    def _human_pause_with_jitter(self, seconds=2.0, jitter=True):
        end = (time.time() + seconds)
        while time.time() < end and not self._stop_flag:
            if jitter:
                try:
                    ActionChains(self.driver).move_by_offset(random.randint(-120, 120), random.randint(-90, 90)).perform()
                except Exception:
                    pass
            time.sleep(random.uniform(0.3, 0.7))
        return None

    def _current_url(self):
        try:
            return self.driver.current_url or ''
        except Exception:
            return ''

    def _url_label(self):
        url = self._current_url().lower()
        for key in ('checkpoint', 'login', 'security', 'recover', 'about:blank'):
            if not key in url:
                continue
            return key
        try:
            host = self.driver.current_url.split('://', 1)[-1].split('/', 1)[0]
        except Exception:
            host = ''
        return (host or 'unknown')[:60]

    def _security_check_waiting(self):
        body = self._body_text()
        return any((marker in body for marker in SECURITY_CHECK_WAIT_MARKERS))

    def _controlled_security_check_reload(self):
        prev_timeout = 25
        try:
            prev_timeout = self.driver.timeouts.page_load
        except Exception:
            pass
        try:
            self.driver.set_page_load_timeout(15)
            self.driver.refresh()
        except Exception:
            pass
        finally:
            try:
                self.driver.set_page_load_timeout(prev_timeout or 25)
            except Exception:
                pass
            time.sleep(2)

    def _clear_cdp_storage(self):
        try:
            self.driver.execute_cdp_cmd('Network.clearBrowserCookies', {})
        except Exception:
            pass
        for origin in (MOBILE_FACEBOOK_URL,):
            try:
                self.driver.execute_cdp_cmd('Storage.clearDataForOrigin', {'origin': origin.rstrip('/'), 'storageTypes': 'cookies,local_storage,session_storage,indexeddb,cache_storage'})
            except Exception:
                continue

    def _click_any_texts(self, texts, exact=True, timeout=0):
        deadline = (time.time() + timeout)
        while (time.time() < deadline or timeout <= 0):
            for text in texts:
                el = self._find_first([self._text_xpath(text, exact=exact)])
                if el is not None:
                    if not self._human_click(el):
                        continue
                    return True
            if timeout <= 0 or self._stop_flag:
                return False
            time.sleep(0.3)
        return False

    def _click_any_selectors(self, selectors, timeout=0):
        deadline = (time.time() + timeout)
        while (time.time() < deadline or timeout <= 0):
            el = self._find_first(selectors)
            if el is not None and self._human_click(el):
                return True
            if timeout <= 0 or self._stop_flag:
                return False
            time.sleep(0.3)
        return False

    def _meta_popup_present(self):
        try:
            els = self.driver.find_elements(By.CSS_SELECTOR, '[aria-label="Already logged in on another Meta app?"]')
            for el in els:
                try:
                    if el.is_displayed():
                        return True
                except Exception:
                    continue
            body = self._body_text()
            return 'already logged in on another meta' in body or 'use your meta account to' in body
        except Exception:
            pass

    def _handle_meta_popup(self):
        if not self._meta_popup_present():
            return False
        self._emit_status('Meta popup detected - clearing it...')
        button_selectors = ('div[role="button"][aria-label="Cancel"]', '[role="button"][aria-label="Cancel"]', 'div[role="button"][aria-label="Close"]', '[role="button"][aria-label="Close"]')
        for _ in range(3):
            if self._click_any_selectors(button_selectors):
                self._pause(0.8, 1.4)
                if not self._meta_popup_present():
                    self._emit_status('Meta popup cleared.')
                    return True
            try:
                self.driver.execute_script("""
                    for (const label of ['Cancel', 'Close']) {
                        const els = document.querySelectorAll(
                            '[role="button"][aria-label="' + label + '"]');
                        for (const el of els) {
                            const r = el.getBoundingClientRect();
                            if (r.width > 0 && r.height > 0) {
                                el.click();
                                el.dispatchEvent(new MouseEvent(
                                    'click', {bubbles: true, cancelable: true}));
                            }
                        }
                    }
                """)
            except Exception:
                pass
            self._pause(0.6, 1.2)
            if not self._meta_popup_present():
                return True
            try:
                self.driver.execute_script("""
                    const heads = document.querySelectorAll(
                        '[aria-label="Already logged in on another Meta app?"]');
                    heads.forEach(el => {
                        let node = el;
                        for (let i = 0; i < 60 && node.parentElement; i++) {
                            node = node.parentElement;
                            const st = getComputedStyle(node);
                            if (st.position === 'fixed' || st.position === 'absolute') {
                                node.remove();
                                return;
                            }
                        }
                        el.remove();
                    });
                """)
            except Exception:
                pass
            self._pause(0.4, 0.8)
            if self._meta_popup_present():
                continue
            return True
        try:
            ActionChains(self.driver).send_keys(Keys.ESCAPE).perform()
        except Exception:
            pass
        return (not self._meta_popup_present())

    def _handle_save_login_info(self):
        body = self._body_text()
        if 'save your login info' not in body and "we'll save the login info" not in body and 'save the login info' not in body:
            return False
        self._emit_status("'Save your login info?' detected - clicking 'Not now'...")
        if self._click_any_texts(('Not now', 'Not Now'), exact=True):
            self._pause(0.8, 1.5)
            return True
        try:
            clicked = self.driver.execute_script("""
                const els = document.querySelectorAll('[role="button"], button');
                for (const el of els) {
                    const t = (el.innerText || '').trim().toLowerCase();
                    if (t === 'not now') {
                        const r = el.getBoundingClientRect();
                        if (r.width > 0 && r.height > 0) {
                            el.click();
                            el.dispatchEvent(new MouseEvent(
                                'click', {bubbles: true, cancelable: true}));
                            return true;
                        }
                    }
                }
                return false;
            }""")
            if clicked:
                self._pause(0.8, 1.5)
                return True
            return False
        except Exception:
            return False

    def _click_skip_button_once(self):
        if self._click_any_texts(('Not Now', 'Not now', 'Skip', 'SKIP'), exact=True):
            return True
        try:
            return bool(self.driver.execute_script("""
                const wanted = ['skip', 'not now'];
                const els = document.querySelectorAll(
                    'a, button, [role="button"], [role="link"], [tabindex]');
                for (const el of els) {
                    const txt = ((el.innerText || el.textContent || '') + '').trim().toLowerCase();
                    if (!wanted.includes(txt)) continue;
                    let r = el.getBoundingClientRect();
                    if (r.width === 0 || r.height === 0) continue;
                    const st = getComputedStyle(el);
                    if (st.visibility === 'hidden' || st.display === 'none' || st.opacity === '0') continue;
                    try { el.scrollIntoView({block: 'center'}); } catch (e) {}
                    r = el.getBoundingClientRect();
                    const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
                    const hit = document.elementFromPoint(cx, cy);
                    if (hit && hit !== el && !el.contains(hit)) continue;
                    try { el.click(); } catch (e) {}
                    try { el.dispatchEvent(new MouseEvent('click', {bubbles: true, cancelable: true})); } catch (e) {}
                    return true;
                }
                return false;
            }"""))
        except Exception:
            return False

    def _dismiss_not_now(self):
        clicked = False
        for _ in range(4):
            if not self._click_skip_button_once():
                break
            clicked = True
            self._pause(5.0, 5.0)
        if clicked:
            self._emit_status('Skipped popup (Not Now/Skip).')
        return clicked

    def _detect_captcha(self):
        body = self._body_text()
        return any((t in body for t in ('running security checks', 'security check', 'captcha', "i'm not a robot", 'not a robot', "confirm you're not a robot", 'help us confirm', 'complete the puzzle', 'select all')))

    def _collect_frame_paths(self, path=None, depth=0):
        results = []
        if path is None:
            path = []
        if depth > 4:
            return results
        try:
            self.driver.switch_to.default_content()
            for fr in path:
                self.driver.switch_to.frame(fr)
            frames = self.driver.find_elements(By.TAG_NAME, 'iframe')
        except Exception:
            frames = []
        for fr in frames:
            try:
                u = (((fr.get_attribute('src') or '') + ' ') + (fr.get_attribute('data-src') or '')).lower()
            except Exception:
                u = ''
            new_path = path + [fr]
            results.append((new_path, u))
            results.extend(self._collect_frame_paths(new_path, (depth + 1)))
        try:
            self.driver.switch_to.default_content()
        except Exception:
            pass
        return results

    def _handle_security_check(self):
        """Auto-confirm / skip Facebook security checks instead of just waiting."""
        body = self._body_text()
        frame_urls = self._collect_frame_paths()
        captcha_keywords = ('captcha', 'recaptcha', 'arkose', 'funcaptcha', 'hcaptcha', 'challenge')
        frame_captcha = any((any((k in u for k in captcha_keywords)) for _, u in frame_urls))
        challenge_markers = ("confirm you're not a robot", "i'm not a robot", 'not a robot', 'captcha', 'help us confirm', "confirm it's you", 'we need to confirm', 'complete the puzzle', 'complete the security', 'complete the captcha', "confirm you're a", 'select all', 'this was me', 'was this you', 'confirm your identity', 'suspicious activity', 'unusual activity')
        has_challenge = (frame_captcha or any((t in body for t in challenge_markers)))
        is_waiting = 'running security checks' in body or 'please wait while we verify' in body or 'confirming' in body
        if is_waiting and frame_urls:
            has_challenge = True
        if not has_challenge:
            if is_waiting:
                self._emit_status('Security check running — waiting for redirect...')
            return False
        self._emit_status('Security check detected — auto-confirming...')
        targeted = [(p, u) for p, u in frame_urls if any((k in u for k in captcha_keywords))]
        if not targeted:
            targeted = list(frame_urls)
        for path, u in targeted:
            try:
                self.driver.switch_to.default_content()
                for fr in path:
                    self.driver.switch_to.frame(fr)
                for sel in ('#recaptcha-anchor', '.recaptcha-checkbox', "[role='checkbox']", "input[type='checkbox']"):
                    el = self._find_first([sel])
                    if el is None:
                        continue
                    if not self._click_el(el):
                        continue
                    self._pause(1.0, 2.0)
                    try:
                        self.driver.switch_to.default_content()
                    except Exception:
                        pass
                    return True
                if self._click_any_texts(('Continue', 'Confirm', 'Next', 'Submit', 'OK', 'Yes', 'Allow', 'Done', 'Verify', 'I am human', "I'm human", 'Start'), exact=True):
                    self._pause(1.0, 2.0)
                    try:
                        self.driver.switch_to.default_content()
                    except Exception:
                        pass
                    return True
                try:
                    self.driver.switch_to.default_content()
                except Exception:
                    pass
                continue
            except Exception:
                pass
        try:
            boxes = self.driver.find_elements(By.CSS_SELECTOR, '[role="checkbox"], input[type="checkbox"]')
            shown = 0
            for cb in boxes:
                if shown >= 5:
                    break
                try:
                    if cb.is_displayed():
                        shown += 1
                        if self._click_el(cb):
                            self._pause(1.0, 2.0)
                            return True
                except Exception:
                    continue
        except Exception:
            pass
        confirm_texts = ('This was me', 'Yes, this was me', 'It was me', 'Yes, it was me', 'Confirm', 'Continue', 'Submit', 'Next', 'OK', 'Yes', 'Allow', 'Done')
        if self._click_any_texts(confirm_texts, exact=True):
            self._pause(1.0, 2.0)
            return True
        return False

    def _save_device_present(self):
        """Detect the 'Save and trust device / Save this browser' interstitial.

        Facebook may land on m.facebook.com/save-device/?... between login
        and the feed. _looks_logged_in intentionally rejects that URL, so
        without this branch the trust prompt is skipped (the flow would click
        'Not Now' instead via _click_continue_button).
        """
        try:
            if 'save-device' in (self._current_url() or '').lower():
                return True
        except Exception:
            pass
        body = self._body_text()
        return 'save and trust device' in body or 'trust this browser' in body or 'save this browser' in body or 'save browser and log in' in body or 'remember this browser' in body

    def _checkpoint_present(self):
        body = self._body_text()
        if 'running security checks' in body or 'please wait while we verify' in body or 'automatically redirected' in body:
            return False
        markers = ("confirm you're human", 'confirm you’re human', 'confirm you are human', "confirm that you're human", 'confirm that you’re human', "help us confirm it's you", 'help us confirm it’s you', "confirm it's you to use your account", 'confirm it’s you to use your account', 'confirm your identity to continue')
        return any((m in body for m in markers))

    def _account_disabled_present(self):
        body = self._body_text()
        markers = ("we've disabled your account", 'we’ve disabled your account', 'we have disabled your account', 'your account has been disabled', 'your account is disabled', 'account has been disabled', 'account integrity', "we've reviewed your account", 'we’ve reviewed your account', 'cannot request another review')
        return any((m in body for m in markers))

    def _confirm_contact_present(self):
        body = self._body_text()
        markers = ('confirm your email', 'confirm your phone', 'confirm your mobile', 'confirm your number', 'confirm email or phone', 'confirm your account', 'verify your email', 'verify your phone', 'verify your mobile', 'confirmation code', 'enter the confirmation code', 'check your email', 'check your text messages', 'check your messages', 'add a phone number', 'add your phone number', 'enter your phone number', 'enter your mobile number')
        return any((m in body for m in markers))

    def _incorrect_password_present(self):
        body = self._body_text()
        markers = ('incorrect password', "the password you've entered is incorrect", 'the password you’ve entered is incorrect', 'password you entered is incorrect', 'wrong password')
        return any((m in body for m in markers))

    def _identifier_invalid_present(self):
        body = self._body_text()
        markers = ("isn't connected to an account", 'isn’t connected to an account', "couldn't find your account", 'couldn’t find your account', 'no account found', 'find your account and log in', 'the email or mobile number you entered', 'the username you entered')
        return any((m in body for m in markers))

    def _login_error_present(self):
        body = self._body_text()
        markers = ("you can't use this feature right now", 'something went wrong. please try again', 'we think you may have entered an incorrect', "we've suspended your account", 'we have suspended your account', 'account is temporarily blocked', 'has been disabled', "you've tried too many times", 'you’ve tried too many times', 'too many attempts')
        return any((m in body for m in markers))

    def _handle_device_approval(self):
        body = self._body_text()
        is_device_screen = any((t in body for t in ('check your notifications', 'waiting for approval', 'approve from the other device', 'login on another device', 'from the other device')))
        if is_device_screen:
            self._emit_status("Device approval screen detected - clicking 'Try another way'...")
            try:
                cb = self._find_first(['input[type="checkbox"]'])
                if cb is not None and not cb.is_selected():
                    self._human_click(cb)
                    self._pause(0.4, 0.8)
            except Exception:
                pass
            self._click_try_another_way()
            self._pause(1.5, 2.8)
            return True
        btn_texts = ('Try another way', 'Try Another Way')
        for text in btn_texts:
            sel = self._text_xpath(text, exact=True)
            el = self._find_first([sel])
            if el is not None:
                body_has_auth = any((k in body for k in ('authentication app', 'authenticator app', 'authenticator', 'choose another way', 'how do you want to get the code')))
                if not body_has_auth and not self._otp_inputs_present():
                    self._emit_status("Clicking 'Try another way'...")
                    if self._human_click(el):
                        self._pause(1.5, 2.8)
                        return True
        return False

    def _click_try_another_way(self):
        for text in ('Try another way', 'Try Another Way', 'Need another way'):
            if not self._click_any_texts((text,), exact=True):
                continue
            return True
        return False

    def _select_authentication_app(self, timeout=12):
        texts = ('Authentication app', 'Authentication App', 'Use authentication app', 'Use Authentication App', 'Authenticator app', 'Code from authentication app', 'Authentication and confirmation codes')
        deadline = (time.time() + timeout)
        while time.time() < deadline and not self._stop_flag:
            for text in texts:
                if not self._click_any_texts((text,), exact=True):
                    continue
                self._pause(0.6, 1.2)
                return True
            time.sleep(0.5)
        return False

    def _wait_and_click_continue(self, timeout=10):
        return self._click_any_texts(('Continue', 'Next', 'Submit', 'Verify', 'Confirm'), exact=True, timeout=timeout)

    def _click_continue_button(self):
        return self._click_any_texts(('Continue', 'Next', 'Submit', 'Verify', 'Confirm', 'Done', 'Not Now', 'OK', 'Ok'), exact=True)

    def _confirm_trust_device(self):
        trust_texts = ('Save and trust device', 'Save and trust browser', 'Trust this device', 'Trust this browser', 'Save browser', 'Remember this browser', 'Save browser and log in', 'Save and continue', 'Trust device', 'Trust', 'Save')
        if self._click_any_texts(trust_texts, exact=True):
            self._emit_status("Clicked 'Save and trust device'.")
            self._pause(0.8, 1.6)
            return True
        return False

    def _compute_totp_or_code(self, two_fa_value):
        raw = (two_fa_value or '').strip().replace(' ', '')
        if raw.isdigit() and len(raw) == 6:
            return raw
        try:
            return pyotp.TOTP(normalize_2fa_secret(raw)).now()
        except Exception:
            try:
                return pyotp.TOTP(raw.upper()).now()
            except Exception:
                pass
            return ''

    def _otp_inputs_present(self):
        """True when the current page shows a 2FA code input."""
        try:
            for sel in self.OTP_INPUT_SELECTORS:
                if self._find_first([sel]) is not None:
                    return True
            inputs = self.driver.find_elements(By.CSS_SELECTOR, 'input[type="text"], input[inputmode="numeric"], input[maxlength="1"]')
            visible = [el for el in inputs if el.is_displayed()]
            return len(visible) >= 6
        except Exception:
            return False

    def _enter_otp(self, two_fa_value):
        if not two_fa_value:
            return False
        code = self._compute_totp_or_code(two_fa_value)
        if not code:
            self._emit_status('2FA code could not be generated from the saved 2FA secret.')
            return False
        for sel in self.OTP_INPUT_SELECTORS:
            el = self._find_first([sel])
            if el is not None:
                self._emit_status('OTP input detected. Typing code...')
                if self._human_type(el, code):
                    self._emit_status('OTP typed.')
                    return True
        try:
            inputs = self.driver.find_elements(By.CSS_SELECTOR, 'input[type="text"], input[inputmode="numeric"], input[maxlength="1"]')
            visible = [el for el in inputs if el.is_displayed()]
            if len(visible) >= 6:
                self._emit_status('Segmented OTP inputs detected. Typing...')
                for i in range(min(6, len(code))):
                    self._human_type(visible[i], code[i])
                self._emit_status('OTP typed into segmented boxes.')
                return True
            return False
        except Exception:
            return False

    def _looks_logged_in(self):
        try:
            url = (self.driver.current_url or '').lower()
            if 'facebook.com' not in url:
                return False
            if any((k in url for k in ('/login', 'checkpoint', 'unifi', 'save-device', 'security'))):
                return False
            if self._security_check_waiting() or self._checkpoint_present():
                return False
            for sel in ('[aria-label="Facebook"]', 'div[role="navigation"]', 'a[href*="/friends"]', '[data-testid="royal_feed"]', '[role="banner"]', '#m_news_feed_stream', 'div[data-testid="m_sidebar"]'):
                if self._find_first([sel]) is None:
                    continue
                return True
            body = self._body_text()
            markers = ("what's on your mind", 'what’s on your mind', 'create story', 'news feed', 'your story', 'create post')
            if any((m in body for m in markers)):
                return True
            names = {c['name'] for c in self.driver.get_cookies()}
            if 'c_user' in names and 'xs' in names:
                return True
            return False
        except Exception:
            return False

    def _reopen_login_form(self):
        if self._click_any_texts(('Try again', 'Try Again'), exact=True):
            self._pause(1.0, 2.0)
            return True
        try:
            self.driver.get(MOBILE_FACEBOOK_URL_EN)
            self._pause(1.0, 2.0)
            link = self._find_first(['a[href*="/login"]', self._text_xpath('Log in', exact=True)])
            if link is not None:
                self._human_click(link)
                self._pause(1.0, 2.0)
        except Exception:
            return False
        return False

    def _fill_login_form(self, login_id, password):
        email_field = self._find_first(['input[name="email"]', '#email', '#m_login_email', 'input[type="email"]', 'input[autocomplete="username"]', 'input[aria-label*="Email" i]', 'input[aria-label*="phone" i]'], timeout=15)
        if email_field is None:
            return None
        self._pause(0.4, 1.0)
        self._human_type(email_field, login_id)
        self._pause(0.5, 1.2)
        pass_field = self._find_first(['input[name="pass"]', '#pass', '#m_login_password', 'input[type="password"]'])
        if pass_field is not None:
            self._pause(0.3, 0.8)
            self._human_type(pass_field, password)
            self._pause(0.6, 1.4)
        self._emit_status('Clicking Log In (human-like)...')
        clicked = self._click_login_button()
        if not clicked and pass_field is not None:
            try:
                pass_field.send_keys(Keys.ENTER)
                clicked = True
            except Exception:
                pass
        return clicked

    def _click_login_button(self):
        selectors = ['#loginbutton', 'button[name="login"]', 'button[type="submit"]', 'input[type="submit"][value*="Log in" i]', 'input[type="submit"][value*="Log In" i]', '[data-testid="royal_login_button"]', self._text_xpath('Log in', exact=True), self._text_xpath('Log In', exact=True)]
        return self._click_any_selectors(selectors, timeout=15)

    def _auto_login_flow(self):
        identifiers = []
        id_keys = ('Mail', 'Email', 'Phone', 'Mobile', 'UID') if not self._use_uid else ('UID', 'Mail', 'Email', 'Phone', 'Mobile')
        for key in id_keys:
            val = (self.entry.get(key) or '').strip()
            if val:
                if val not in identifiers:
                    identifiers.append(val)
        if not identifiers:
            self._emit_status('No login identifier (UID/Mail)')
            return (False, 'No login identifier', False)
        id_idx = 0
        password = (self.entry.get('Password') or '').strip()
        two_fa_value = (self.entry.get('2FA') or '').strip()
        self._human_pause_with_jitter(seconds=random.uniform(2.0, 3.5))
        self._handle_meta_popup()
        self._click_any_texts(('Allow all cookies', 'Accept all', 'Accept', 'Only allow essential cookies'), exact=True)
        link = self._find_first(['a[href*="/login"]', self._text_xpath('Log in', exact=True), self._text_xpath('Log In', exact=True)])
        if link is not None and self._human_click(link):
            self._pause(1.0, 2.0)
        clicked = self._fill_login_form(identifiers[id_idx], password)
        if clicked is None:
            return (False, 'Login form not found', False)
        if not clicked:
            return (False, 'Could not click Log In', False)
        self._emit_status('Log In clicked. Waiting for next screen...')
        self._pause(3.0, 5.0)
        sec_tracker = SecurityCheckStallTracker()
        meta_stuck = 0
        for _ in range(45):
            if self._stop_flag:
                return (False, 'Stopped', False)
            self._human_pause_with_jitter(seconds=random.uniform(1.5, 2.8), jitter=(not self._security_check_waiting()))
            stall_action = sec_tracker.observe(self._security_check_waiting(), time.time(), self._url_label(), self._emit_status, self._controlled_security_check_reload)
            if stall_action == 'fail':
                return (False, 'Stuck at security check', False)
            if stall_action == 'reload':
                continue
            if self._account_disabled_present():
                self._emit_status('Account disabled - closing...')
                return (False, 'Account disabled', False)
            if self._looks_logged_in():
                self._confirm_trust_device()
                self._handle_meta_popup()
                self._dismiss_not_now()
                self._pause(1.0, 2.0)
                self._emit_status('Logged in successfully!')
                return (True, '', False)
            if self._save_device_present():
                if self._confirm_trust_device():
                    self._emit_status('Trusted device (save-device screen).')
                self._pause(1.0, 2.0)
                continue

            if self._checkpoint_present():
                return (False, "Checkpoint - confirm you're human", False)

            if self._confirm_contact_present():
                self._emit_status('Confirm email/phone screen - saving account (Novery Account)...')
                return (True, '', True)

            if self._identifier_invalid_present():
                if (id_idx + 1) < len(identifiers):
                    id_idx += 1
                    self._emit_status(f"Identifier '{identifiers[(id_idx - 1)]}' not found - retrying with '{identifiers[id_idx]}'...")
                    try:
                        retried = self._fill_login_form(identifiers[id_idx], password)
                        if retried:
                            self._pause(3.0, 5.0)
                            continue
                    except Exception:
                        pass
                return (False, 'Account not found (login identifier rejected)', False)

            if self._incorrect_password_present():
                if (id_idx + 1) < len(identifiers):
                    id_idx += 1
                    self._emit_status(f"Password for '{identifiers[(id_idx - 1)]}' incorrect - retrying with '{identifiers[id_idx]}'...")
                    try:
                        self._reopen_login_form()
                        retried = self._fill_login_form(identifiers[id_idx], password)
                        if retried:
                            self._pause(3.0, 5.0)
                            continue
                    except Exception:
                        pass
                return (False, 'Incorrect password', False)

            if self._login_error_present():
                return (False, 'Login blocked (account/rate limited)', False)

            if self._meta_popup_present():
                if self._handle_meta_popup():
                    meta_stuck = 0
                    continue
                meta_stuck += 1
                if meta_stuck >= self.META_POPUP_STUCK_LIMIT:
                    self._emit_status(f"Meta popup could not be cleared after {self.META_POPUP_STUCK_LIMIT} attempts.")
                    return (False, 'Meta popup could not be cleared', False)
                if self._security_check_waiting():
                    self._emit_status(f"{SECURITY_CHECK_HOLD} - running security checks (url={self._url_label()})")
                continue
            meta_stuck = 0

            if self._handle_save_login_info():
                continue
            # 2FA: type the OTP as soon as the code input is on screen - before
            # the 'Try another way' / 'Not now' handlers can navigate away.
            if not self._no_2fa and self._enter_otp(two_fa_value):
                self._emit_status('OTP entered. Submitting...')
                self._pause(0.8, 1.5)
                self._wait_and_click_continue()
                self._pause(2.5, 4.0)
                continue
            if self._dismiss_not_now():
                continue
            if self._handle_security_check():
                continue
            if self._handle_device_approval():
                continue
            if self._click_try_another_way():
                self._emit_status("Clicked 'Try another way'. Waiting for method list...")
                self._pause(2.0, 3.5)
                if self._select_authentication_app(timeout=12):
                    self._emit_status("Selected 'Authentication app'. Clicking Continue...")
                    self._pause(0.8, 1.6)
                    self._wait_and_click_continue()
                    self._pause(2.0, 3.5)
                continue
            if self._select_authentication_app(timeout=3):
                self._emit_status("Selected 'Authentication app'. Clicking Continue...")
                self._pause(0.8, 1.6)
                self._wait_and_click_continue()
                self._pause(2.0, 3.5)
                continue
            if self._click_continue_button():
                self._emit_status('Clicked Continue/Trust.')
                self._pause(1.5, 2.5)
                continue
            if self._security_check_waiting():
                self._emit_status(f"{SECURITY_CHECK_HOLD} - running security checks (url={self._url_label()})")
        return (False, 'Login timeout', False)

    def _save_session_data(self):
        self._emit_status('Saving cookies...')
        self._pause(1.0, 2.0)
        try:
            cookies = self.driver.get_cookies()
            if cookies:
                self.entry['Cookie'] = COOKIE_SEPARATOR.join((f"{c['name']}={c['value']}" for c in cookies))
                for c in cookies:
                    if not c['name'] == 'c_user':
                        continue
                    c_uid = str(c['value']).strip()
                    existing_uid = str((self.entry.get('UID', '') or '')).strip()
                    if not existing_uid or OVERWRITE_IMPORTED_UID:
                        self.entry['UID'] = c_uid
                    elif existing_uid != c_uid:
                        self._emit_status(f"Note: c_user={c_uid} differs from UID={existing_uid}")
                    break
        except Exception:
            pass
        try:
            ua = random_line(os.path.join(DEVICE_DIR, 'chrome_user-agents.txt'))
            if ua:
                self.entry['User-Agents'] = ua
                return None
        except Exception:
            return None
        else:
            return None

    def _name_from_page(self):
        try:
            name = _clean_profile_name((self.driver.title or ''))
            if name:
                return name
        except Exception:
            pass
        try:
            meta = self.driver.execute_script("""
                const og = document.querySelector('meta[property="og:title"]');
                return og ? (og.getAttribute('content') || '') : '';
            }""")
            name = _clean_profile_name(meta)
            if name:
                return name
        except Exception:
            pass
        return ''

    def _name_from_request(self):
        mobile_ua = (self.entry.get('User-Agents') or DEVICES['iPhone 16 Pro Max']['userAgent'])
        headers = {'User-Agent': mobile_ua, 'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8', 'Accept-Language': ENGLISH_ACCEPT_LANGUAGE, 'Sec-Fetch-Dest': 'document', 'Sec-Fetch-Mode': 'navigate', 'Sec-Fetch-Site': 'same-origin', 'Sec-Fetch-User': '?1', 'Upgrade-Insecure-Requests': '1'}
        cookies = {}
        try:
            cookies = {c['name']: c['value'] for c in self.driver.get_cookies()}
        except Exception:
            pass
        for _ in range(2):
            for url in ('https://m.facebook.com/me', 'https://m.facebook.com/profile.php'):
                try:
                    resp = requests.get(url, headers=headers, cookies=cookies, timeout=30)
                    if resp.status_code >= 400:
                        continue
                    name = _name_from_html(resp.text)
                    if name:
                        return name
                except Exception:
                    continue
            time.sleep(1.5)
        return ''

    def _fetch_profile_name(self):
        name = self._name_from_page()
        if name:
            return name
        return self._name_from_request()

    @staticmethod
    def _uid_from_html(html):
        if not html:
            return ''
        for pat in ('profile\\.php\\?id=(\\d{5,})', '/profile/(\\d{5,})', '"userID"\\s*:\\s*"(\\d{5,})"', '"USER_ID"\\s*:\\s*"(\\d{5,})"', '"user_id"\\s*:\\s*"(\\d{5,})"', '"entity_id"\\s*:\\s*"(\\d{5,})"'):
            m = re.search(pat, html)
            if not m:
                continue
            return m.group(1)
        return ''

    def _fetch_profile_identity(self):
        """Open the profile page and read the display name and UID.

        Called after login when the account has no UID and/or no Name, so the
        name and UID can be written back into the table.
        """
        name = ''
        uid = ''
        try:
            self.driver.get('https://m.facebook.com/profile.php')
            self._pause(1.5, 2.5)
        except Exception:
            pass
        try:
            name = self._name_from_page()
        except Exception:
            pass
        try:
            html = self.driver.page_source or ''
        except Exception:
            html = ''
        uid = self._uid_from_html(html)
        if not name:
            name = _name_from_html(html)
        if not uid:
            try:
                for c in self.driver.get_cookies():
                    if not c.get('name') == 'c_user':
                        continue
                    uid = str((c.get('value') or '')).strip()
                    break
            except Exception:
                pass
        if not name:
            name = self._fetch_profile_name()
        return (name, uid)

    def run(self):
        try:
            uid = self.entry.get('UID', '').strip()
            if not uid:
                m = re.search('(?:^|;\\s*)c_user=(\\d+)', (self.entry.get('Cookie', '') or ''))
                if m:
                    uid = m.group(1)
                    self.entry['UID'] = uid
                    self._emit_status(f"UID from cookie: {uid}")
            email = self.entry.get('Mail', '').strip()
            password = self.entry.get('Password', '').strip()
            if not uid and not email:
                self.entry['Status'] = 'Die'
                self._emit_status('No UID/Mail')
                self.finished.emit()
                return None
            if not password:
                self.entry['Status'] = 'Die'
                self._emit_status('No Password')
                self.finished.emit()
                return None
            self._emit_status('Opening browser...')
            profile_dir = tempfile.mkdtemp(prefix='fb_autologin_')
            self._profile_dir = profile_dir
            _seed_chrome_preferences(profile_dir)
            requested_device = (self.entry.get('Device') or '').strip()
            if requested_device in DEVICES:
                prof = dict(DEVICES[requested_device])
                prof['name'] = requested_device
            elif (not requested_device or requested_device.lower() == RANDOM_DEVICE.lower()):
                prof = random_device_profile()
                self._emit_status(f"Using random device: {prof['name']}")
            else:
                self._emit_status(f"Unknown device '{requested_device}' - using random device...")
                prof = random_device_profile()
            ua = prof['userAgent']
            ip_geo = get_ip_geo()
            lang = 'en-US'
            timezone = ((ip_geo or {}).get('timezone') or random_line(os.path.join(DEVICE_DIR, 'timezones.txt')))
            options = build_chrome_options(user_data_dir=profile_dir, ua=ua, lang=lang, timezone=timezone)
            options.add_argument(f"--window-size={prof['width']},{prof['height']}")
            options.add_argument(f"--user-agent={ua}")
            options.add_argument('--lang=en-US')
            options.add_argument(f"--accept-lang={ENGLISH_ACCEPT_LANGUAGE}")
            options.add_argument('--disable-features=Translate')
            service = Service(executable_path=DRIVER_PATH)
            self.driver = webdriver.Chrome(service=service, options=options)
            try:
                self.driver_ready.emit(self.driver)
            except Exception:
                pass
            self._clear_cdp_storage()
            try:
                self.driver.execute_cdp_cmd('Emulation.setUserAgentOverride', {'userAgent': ua, 'platform': 'iOS', 'acceptLanguage': ENGLISH_ACCEPT_LANGUAGE})
            except Exception:
                pass
            bgeo = get_ip_geo_from_browser(self.driver) if ENABLE_PRE_LOGIN_BROWSER_GEO else None
            geo = bgeo or ip_geo
            apply_ip_geo_cdp(self.driver, geo)
            try:
                position_window(self.driver, self._grid_index, grid_columns=int(self._chrome_config.get('grid_columns', get_chrome_option('grid_columns', DEFAULT_GRID_COLUMNS))), monitor_index=self._monitor_index, fit_mode=self._chrome_config.get('fit_mode'), min_window_width=self._chrome_config.get('min_window_width'))
            except Exception:
                pass
            try:
                self.driver.execute_cdp_cmd('Emulation.setDeviceMetricsOverride', {'width': prof['width'], 'height': prof['height'], 'deviceScaleFactor': prof['pixelRatio'], 'mobile': True})
                self.driver.execute_cdp_cmd('Emulation.setTouchEmulationEnabled', {'enabled': True, 'maxTouchPoints': 5})
            except Exception:
                pass
            if bgeo:
                self.entry['IP address'] = (bgeo.get('ip', '') or self.entry.get('IP address', ''))
                loc = ', '.join([x for x in (bgeo.get('city', ''), bgeo.get('country', '')) if x])
                self.entry['Location'] = (loc or self.entry.get('Location', ''))
                self.step_done.emit(self._visual_row)
            self._emit_status('Logging in...')
            try:
                self.driver.set_page_load_timeout(25)
                self.driver.get(MOBILE_FACEBOOK_URL_EN)
            except TimeoutException:
                pass
            time.sleep(3)
            if self._stop_flag:
                self.finished.emit()
                return None
            self._handle_meta_popup()
            success, reason, confirm_contact = self._auto_login_flow()
            if self._stop_flag:
                self.finished.emit()
                return None
            if not success:
                self.entry['Status'] = 'Die'
                self._emit_status((reason or 'Login Fail'))
                self.step_done.emit(self._visual_row)
                self._quit_driver()
                self.finished.emit()
                return None
            self._save_session_data()
            try:
                real_name = self._fetch_profile_name()
                if real_name:
                    self.entry['Name'] = real_name
            except Exception:
                pass
            try:
                need_uid = (not str((self.entry.get('UID', '') or '')).strip())
                need_name = (not str((self.entry.get('Name', '') or '')).strip())
                if need_uid or need_name:
                    self._emit_status('Reading UID/Name from profile page...')
                    p_name, p_uid = self._fetch_profile_identity()
                    if p_name and need_name:
                        self.entry['Name'] = p_name
                    if p_uid and need_uid:
                        self.entry['UID'] = p_uid
                    self.step_done.emit(self._visual_row)
            except Exception:
                pass
            uid_state = ''
            uid_val = str((self.entry.get('UID', '') or uid)).strip()
            if uid_val.isdigit():
                self._emit_status('Checking UID live status...')
                uid_state = check_uid(uid_val)
                if uid_state == 'Live':
                    self.entry['Status'] = 'Live'
                else:
                    self.entry['Status'] = 'Die'
            if confirm_contact:
                self.entry['Status'] = 'Novery Account'
                self._emit_status('Novery Account')
            elif self.entry.get('Status') != 'Live':
                self.entry['Status'] = 'Live' if not uid_state or uid_state == 'Live' else 'Die'
                self._emit_status(self.entry['Status'])
            self.step_done.emit(self._visual_row)
            self._quit_driver()
            self.finished.emit()
        except Exception:
            if not self._stop_flag:
                import traceback
                self.entry['Status'] = 'Die'
                self._emit_status('Login Fail')
                self.error.emit(traceback.format_exc())
            self._quit_driver()
            self.finished.emit()
        finally:
            self._cleanup_profile()

class AutoLoginDialog(QDialog):
    def __init__(self, parent=None, use_mail=False, use_uid=False, no_2fa=False):
        super().__init__(parent)
        self.use_mail = bool(use_mail)
        self.use_uid = bool(use_uid)
        self.no_2fa = bool(no_2fa)
        self.setWindowTitle('Auto Login')
        self.resize(540, 340)
        self.setStyleSheet('QGroupBox { padding: 6px 10px 8px; margin-top: 12px; }')
        layout = QVBoxLayout(self)
        layout.setSpacing(8)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        grp = QGroupBox('Auto Login')
        grp_layout = QVBoxLayout(grp)
        grp_layout.setSpacing(8)
        grp_layout.addWidget(QLabel('Login selected accounts using UID/Mail + Password.'))
        grp_layout.addWidget(QLabel('After login success, cookie and UID will be saved to the table.'))
        grp_layout.addWidget(QLabel('Use for imported accounts without cookie (supports 2FA).'))
        layout.addWidget(grp)
        type_grp = QGroupBox('Account type')
        type_layout = QVBoxLayout(type_grp)
        type_layout.setSpacing(6)
        self.mail_cb = QCheckBox('Mail + Pass (no 2FA) - login with Mail')
        self.mail_cb.setChecked(self.use_mail)
        self.mail_cb.toggled.connect(self._on_mail_toggled)
        type_layout.addWidget(self.mail_cb)
        self.uid_cb = QCheckBox('UID + Pass + 2FA - login with UID')
        self.uid_cb.setChecked(self.use_uid)
        self.uid_cb.toggled.connect(self._on_uid_toggled)
        type_layout.addWidget(self.uid_cb)
        self.no_2fa_cb = QCheckBox('No 2FA - account has no 2FA (skip OTP)')
        self.no_2fa_cb.setChecked(self.no_2fa)
        type_layout.addWidget(self.no_2fa_cb)
        layout.addWidget(type_grp)
        layout.addStretch()
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        cancel_btn = QPushButton('Cancel')
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)
        ok_btn = QPushButton('OK')
        ok_btn.clicked.connect(self._on_accept)
        btn_row.addWidget(ok_btn)
        layout.addLayout(btn_row)

    def _on_mail_toggled(self, checked):
        if checked and self.uid_cb.isChecked():
            self.uid_cb.setChecked(False)
            return None

    def _on_uid_toggled(self, checked):
        if checked and self.mail_cb.isChecked():
            self.mail_cb.setChecked(False)
            return None

    def _on_accept(self):
        self.use_mail = self.mail_cb.isChecked()
        self.use_uid = self.uid_cb.isChecked()
        self.no_2fa = self.no_2fa_cb.isChecked()
        self.accept()
