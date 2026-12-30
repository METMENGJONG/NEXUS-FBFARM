import json
import os
import random
import re
import tempfile
import time
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.common.exceptions import NoSuchElementException, TimeoutException
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QGroupBox,
    QCheckBox, QPushButton, QLabel, QSpinBox, QComboBox, QMessageBox,
    QLineEdit, QFileDialog
)
from PySide6.QtCore import Qt, QObject, Signal, QMetaObject, Slot

from system.logic.browser import random_line, read_facebook_name, is_placeholder_facebook_name, extract_friend_count, DEVICE_DIR, DRIVER_PATH
from system.logic.chrome_option import build_chrome_options, position_window
from system.logic.ip_geo import get_ip_geo, apply_ip_geo_cdp, get_ip_geo_from_browser
from system.logic.setup_info import upload_profile_photo, upload_cover_photo
from system.logic.get_page import inject_cookies
from system.logic.primary_location import read_primary_location
from system.logic.chrome_manager import track_driver

STATUS_TAG = "[ACTIVE]"


def _tag_status(msg):
    text = str(msg or "").strip()
    if not text:
        return ""
    if text.startswith("["):
        end = text.find("]")
        if 0 < end <= 16:
            text = text[end + 1:].strip()
    return f"{STATUS_TAG} {text}" if text else ""


class ActiveAccountWorker(QObject):
    finished = Signal()
    error = Signal(str)
    progress = Signal(str, int)
    step_done = Signal(int)
    driver_ready = Signal(object)

    def __init__(self, entry, visual_row, config, monitor_index=0, grid_index=0):
        super().__init__()
        self.entry = entry
        self._visual_row = visual_row
        self._config = config
        self._monitor_index = monitor_index
        self._grid_index = grid_index
        self.driver = None
        self._stop_flag = False

    def _emit_status(self, msg):
        self.progress.emit(_tag_status(msg), self._visual_row)

    def _stop_pending_load(self):
        try:
            self.driver.execute_script("window.stop();")
        except Exception:
            pass

    def _dom_usable(self):
        try:
            return bool(self.driver.execute_script(
                "return !!(document.body && document.body.innerText && document.body.innerText.trim().length > 0);"
            ))
        except Exception:
            return False

    def _safe_get(self, url, retries=1, wait_after=0):
        for attempt in range(retries + 1):
            try:
                self.driver.get(url)
                if wait_after:
                    time.sleep(wait_after)
                return True
            except TimeoutException:
                self._emit_status("Page load timed out; stopping pending resources...")
                self._stop_pending_load()
                time.sleep(1)
                if self._dom_usable():
                    if wait_after:
                        time.sleep(wait_after)
                    return True
                if attempt < retries and not self._stop_flag:
                    continue
                return False
        return False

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

            self._emit_status("Opening browser...")
            profile_dir = tempfile.mkdtemp(prefix="fb_active_")

            ua = self.entry.get("User-Agents", "").strip() or random_line(
                os.path.join(DEVICE_DIR, "chrome_user-agents.txt")
            )
            if not str(self.entry.get("User-Agents", "") or "").strip() and ua:
                self.entry["User-Agents"] = ua
                self.step_done.emit(self._visual_row)
            ip_geo = get_ip_geo()
            lang = (ip_geo or {}).get("locale") or random_line(os.path.join(DEVICE_DIR, "languages.txt"))
            timezone = (ip_geo or {}).get("timezone") or random_line(os.path.join(DEVICE_DIR, "timezones.txt"))

            chrome_options = build_chrome_options(
                user_data_dir=profile_dir,
                ua=ua,
                lang=lang,
                timezone=timezone,
                scale_factor=self._config.get("scale_factor", "0.7"),
            )

            service = Service(executable_path=DRIVER_PATH)
            self.driver = webdriver.Chrome(service=service, options=chrome_options)
            track_driver(self.driver)
            self.driver.set_page_load_timeout(45)
            apply_ip_geo_cdp(self.driver, ip_geo)

            self._emit_status("Injecting cookies...")
            if not self._safe_get("https://facebook.com", wait_after=2):
                raise TimeoutException("Timed out receiving message from renderer (https://facebook.com).")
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
                    f"injected={inject_res.get('injected')}/{inject_res.get('total')}"
                )

            try:
                self.driver.get("https://www.facebook.com/")
            except TimeoutException:
                self._emit_status("Page load timed out; stopping pending resources...")
                self._stop_pending_load()
                time.sleep(1)
                if not self._dom_usable() and not self._stop_flag:
                    if not self._safe_get("https://www.facebook.com/", wait_after=5):
                        raise TimeoutException("Timed out receiving message from renderer (https://www.facebook.com/).")
            else:
                time.sleep(5)

            self._backfill_identity(cookie_raw)

            if not self._stop_flag:
                try:
                    friend_count = extract_friend_count(self.driver)
                    if friend_count is not None and str(friend_count).strip():
                        fc = str(friend_count).strip()
                        self.entry["Friend Count"] = fc
                        self.entry["Friend"] = fc
                        self.step_done.emit(self._visual_row)
                except Exception:
                    pass

            position_window(
                self.driver,
                self._grid_index,
                grid_columns=int(self._config.get("grid_columns", 4)),
                monitor_index=self._monitor_index,
            )
            try:
                self.driver_ready.emit(self.driver)
            except Exception:
                pass

            if not self._stop_flag:
                self._run_upload_profile()
            if not self._stop_flag:
                self._run_upload_cover()

            tasks = [
                ("readnotification", self._read_notification),
                ("watchreel", self._watch_reel),
                ("newfeed", self._scroll_newfeed),
                ("sharepost", self._share_post),
                ("videofeed", self._scroll_videofeed),
                ("marketplace", self._scroll_marketplace),
                ("addfriend", self._add_friend),
                ("confirmfriend", self._confirm_friend),
                ("gamefeed", self._scroll_gamefeed),
                ("viewprofile", self._scroll_viewprofile),
                ("checkin", self._check_in),
                ("check_primary_location", self._check_primary_location),
            ]

            loop_count = int(self._config.get("loop_count", 1))
            for loop in range(loop_count):
                if self._stop_flag:
                    break
                self._emit_status(f"Loop {loop + 1}/{loop_count}...")
                for task_key, task_fn in tasks:
                    if self._stop_flag:
                        break
                    if self._config.get(task_key):
                        try:
                            self._emit_status(f"Loop {loop + 1} - {task_key}...")
                            time.sleep(2)
                            task_fn()
                            self._emit_status(f"Loop {loop + 1} - {task_key} Done")
                        except Exception as e:
                            self._emit_status(f"Error in {task_key}: {e}")

            self._emit_status("Completed")
            self._quit_driver()
            self.finished.emit()
        except TimeoutException as e:
            if not self._stop_flag:
                msg = str(e).splitlines()[0] if str(e) else "Page load timed out."
                self._emit_status(f"Error: {msg}")
                self.error.emit(f"Page load timeout: {msg}")
            self._quit_driver()
            self.finished.emit()
        except Exception:
            if not self._stop_flag:
                import traceback
                self.error.emit(traceback.format_exc())
            self._quit_driver()
            self.finished.emit()

    def _run_upload_profile(self):
        """Upload a profile picture if the account has none (skips if one exists)."""
        folder = str(self._config.get("profile_folder", "") or "").strip()
        if not self._config.get("upload_profile") or not folder:
            return
        try:
            self._emit_status("Profile picture: checking...")
            upload_profile_photo(self.driver, self._emit_status, lambda: self._stop_flag, folder)
            self.step_done.emit(self._visual_row)
        except Exception as e:
            self._emit_status(f"Profile upload error: {e}")

    def _run_upload_cover(self):
        """Upload a cover photo if the account has none (skips if one exists)."""
        folder = str(self._config.get("cover_folder", "") or "").strip()
        if not self._config.get("upload_cover") or not folder:
            return
        try:
            self._emit_status("Cover photo: checking...")
            upload_cover_photo(self.driver, self._emit_status, lambda: self._stop_flag, folder)
            self.step_done.emit(self._visual_row)
        except Exception as e:
            self._emit_status(f"Cover upload error: {e}")

    def _backfill_identity(self, cookie_raw):
        """Fill missing UID and Name from the cookie / profile page.

        The account may have no UID and Name in the table (e.g. imported with
        only Mail + Password + Cookie). c_user in the cookie gives the UID,
        and the profile page gives the display name.
        """
        try:
            if not str(self.entry.get("UID", "") or "").strip():
                m = re.search(r'(?:^|;\s*)c_user=(\d+)', cookie_raw or "")
                if m:
                    self.entry["UID"] = m.group(1)
                    self.step_done.emit(self._visual_row)
        except Exception:
            pass
        try:
            need_uid = not str(self.entry.get("UID", "") or "").strip()
            need_name = is_placeholder_facebook_name(self.entry.get("Name", ""))
            if not (need_uid or need_name):
                return
            self._emit_status("Reading UID/Name from profile...")
            if not self._safe_get("https://www.facebook.com/me", wait_after=3):
                return
            html_src = self.driver.page_source or ""
            name = read_facebook_name(self.driver) if need_name else ""
            uid = ""
            for pat in (
                r'profile\.php\?id=(\d{5,})',
                r'/profile/(\d{5,})',
                r'"userID"\s*:\s*"(\d{5,})"',
                r'"USER_ID"\s*:\s*"(\d{5,})"',
                r'"user_id"\s*:\s*"(\d{5,})"',
                r'"entity_id"\s*:\s*"(\d{5,})"',
            ):
                mm = re.search(pat, html_src)
                if mm:
                    uid = mm.group(1)
                    break
            if not uid:
                try:
                    for c in self.driver.get_cookies():
                        if c.get("name") == "c_user":
                            uid = str(c.get("value") or "").strip()
                            break
                except Exception:
                    pass
            if name and need_name:
                self.entry["Name"] = name
            if uid and need_uid:
                self.entry["UID"] = uid
            self.step_done.emit(self._visual_row)
        except Exception:
            pass

    def _scroll_page(self, url, num_scrolls):
        if not self._safe_get(url, wait_after=5):
            return
        scroll_min = int(self._config.get("delay_scroll_min", 1))
        scroll_max = int(self._config.get("delay_scroll_max", 3))
        for _ in range(num_scrolls):
            if self._stop_flag:
                break
            self.driver.execute_script("window.scrollBy({top: 500, behavior: 'smooth'});")
            time.sleep(random.uniform(scroll_min, scroll_max))
        time.sleep(3)

    def _scroll_newfeed(self):
        num = int(self._config.get("newfeed_count", 10))
        if not self._safe_get("https://www.facebook.com/", wait_after=5):
            return
        scroll_min = int(self._config.get("delay_scroll_min", 1))
        scroll_max = int(self._config.get("delay_scroll_max", 3))
        like_attempts = 0
        max_likes = 2

        for _ in range(num):
            if self._stop_flag:
                break
            self.driver.execute_script("window.scrollBy({top: 500, behavior: 'smooth'});")
            time.sleep(random.uniform(scroll_min, scroll_max))

            if self._config.get("likepost") and like_attempts < max_likes:
                try:
                    like_buttons = self.driver.find_elements(By.XPATH, "//div[@aria-label='Like']")
                    if like_buttons:
                        time.sleep(2)
                        random.choice(like_buttons).click()
                        like_attempts += 1
                        time.sleep(2)
                except (NoSuchElementException, Exception):
                    pass
        time.sleep(3)

    def _scroll_videofeed(self):
        num = int(self._config.get("videofeed_count", 10))
        self._scroll_page("https://www.facebook.com/watch/?ref=tab", num)

    def _scroll_marketplace(self):
        num = int(self._config.get("marketplace_count", 10))
        self._scroll_page("https://www.facebook.com/marketplace/?ref=app_tab", num)

    def _scroll_gamefeed(self):
        num = int(self._config.get("gamefeed_count", 10))
        self._scroll_page("https://www.facebook.com/gaming/play/", num)

    def _scroll_viewprofile(self):
        num = int(self._config.get("viewprofile_count", 10))
        self._scroll_page("https://www.facebook.com/me/", num)

    def _add_friend(self):
        num = int(self._config.get("addfriend_count", 2))
        delay_min = int(self._config.get("delay_addconfirm_min", 2))
        delay_max = int(self._config.get("delay_addconfirm_max", 5))
        if not self._safe_get("https://www.facebook.com/friends/suggestions", wait_after=5):
            return
        for _ in range(num):
            if self._stop_flag:
                break
            try:
                btn = self.driver.find_element(
                    By.XPATH,
                    "//div[@role='none' and contains(@class, 'x1n2onr6')]"
                    "/div[contains(@class, 'x6s0dn4')]"
                    "/div[@role='none']"
                    "/span[contains(@class, 'x193iq5w')]"
                    "/span[contains(@class, 'x1lliihq')]"
                )
                btn.click()
                time.sleep(random.uniform(delay_min, delay_max))
                self.driver.refresh()
                time.sleep(7)
            except Exception:
                continue

    def _confirm_friend(self):
        num = int(self._config.get("confirmfriend_count", 2))
        delay_min = int(self._config.get("delay_addconfirm_min", 2))
        delay_max = int(self._config.get("delay_addconfirm_max", 5))
        if not self._safe_get("https://www.facebook.com/friends/requests", wait_after=5):
            return
        for _ in range(num):
            if self._stop_flag:
                break
            try:
                btn = self.driver.find_element(By.XPATH, '//span[text()="Confirm"]')
                btn.click()
                time.sleep(random.uniform(delay_min, delay_max))
                self.driver.refresh()
                time.sleep(7)
            except Exception:
                continue

    def _read_notification(self):
        try:
            btn = WebDriverWait(self.driver, 10).until(
                EC.element_to_be_clickable(
                    (By.XPATH, "//a[contains(@aria-label, 'Notifications') and @role='link']")
                )
            )
            btn.click()
            time.sleep(3)
        except (TimeoutException, NoSuchElementException):
            pass

    def _watch_reel(self):
        num = int(self._config.get("watchreel_count", 5))
        if not self._safe_get("https://www.facebook.com/reel/", wait_after=5):
            return
        for i in range(num):
            if self._stop_flag:
                break
            time.sleep(5)
            self.driver.refresh()
            time.sleep(5)
        time.sleep(3)

    def _share_post(self):
        num = int(self._config.get("sharepost_count", 1))
        delay_min = int(self._config.get("delay_scroll_min", 1))
        delay_max = int(self._config.get("delay_scroll_max", 3))
        if not self._safe_get("https://www.facebook.com/watch/?ref=tab", wait_after=5):
            return
        shared = 0
        while shared < num:
            if self._stop_flag:
                break
            try:
                share_btns = self.driver.find_elements(
                    By.XPATH, "//div[@aria-label='Send this to friends or post it on your profile.']"
                )
                if share_btns:
                    share_btns[0].click()
                    time.sleep(4)
                    self.driver.find_element(By.XPATH, "//span[contains(text(), 'Share now')]").click()
                    time.sleep(4)
                    shared += 1
                    for _ in range(3):
                        self.driver.execute_script("window.scrollBy({top: 500, behavior: 'smooth'});")
                        time.sleep(random.uniform(delay_min, delay_max))
                else:
                    self.driver.execute_script("window.scrollBy({top: 500, behavior: 'smooth'});")
                    time.sleep(random.uniform(delay_min, delay_max))
            except NoSuchElementException:
                self.driver.execute_script("window.scrollBy({top: 500, behavior: 'smooth'});")
                time.sleep(random.uniform(delay_min, delay_max))
            except Exception:
                break
        time.sleep(3)

    def _click_el(self, el):
        try:
            el.click()
            return True
        except Exception:
            try:
                self.driver.execute_script("arguments[0].click();", el)
                return True
            except Exception:
                return False

    def _first_el(self, by, selector, timeout=0):
        end = time.time() + timeout
        while True:
            try:
                els = self.driver.find_elements(by, selector)
                if els:
                    return els[0]
            except Exception:
                pass
            if time.time() >= end or self._stop_flag:
                return None
            time.sleep(0.5)

    def _check_primary_location(self):
        """Read 'Your primary location' from the Privacy Center location page."""
        value = read_primary_location(
            self.driver, emit=self._emit_status, stop_flag=lambda: self._stop_flag
        )
        if value:
            self.entry["Primary location"] = value
            self._emit_status(f"Primary location: {value}")
            self.step_done.emit(self._visual_row)
        else:
            self._emit_status("Primary location not found")

    def _check_in(self):
        place = str(self._config.get("checkin_place", "los angeles") or "").strip()
        if not place:
            return
        if not self._safe_get("https://www.facebook.com/", wait_after=5):
            return
        try:
            composer = None
            for _ in range(4):
                if self._stop_flag:
                    return
                cands = self.driver.find_elements(
                    By.XPATH,
                    "//*[contains(@aria-label,\"What's on your mind\") "
                    "or contains(.,\"What's on your mind,\") or normalize-space(text())='Create a post']",
                )
                for el in reversed(cands):
                    txt = (el.text or "").strip()
                    if el.tag_name in ("div", "span", "h3") and len(txt) < 90:
                        self._click_el(el)
                        break
                composer = self._first_el(By.XPATH, '//div[@aria-label="Check in"]', timeout=3)
                if composer:
                    break
            if not composer:
                return
            self._click_el(composer)
            input_box = self._first_el(
                By.CSS_SELECTOR, 'input[placeholder="Where are you?"], input[aria-label="Where are you?"]', timeout=6
            )
            if not input_box:
                input_box = self._first_el(By.XPATH, '//*[@placeholder="Where are you?" or @aria-label="Where are you?"]', timeout=3)
            if not input_box:
                return
            input_box.clear()
            input_box.send_keys(place)
            time.sleep(4)

            keyword = place.split(",")[0].strip().lower()
            result = None
            for btn in self.driver.find_elements(By.XPATH, '//div[@role="button"]'):
                txt = (btn.text or "").strip()
                if txt and len(txt) < 120 and (keyword in txt.lower() or place.lower() in txt.lower()):
                    result = btn
                    break
            if not result:
                for sp in self.driver.find_elements(By.XPATH, '//span'):
                    txt = (sp.text or "").strip()
                    if txt and len(txt) < 90 and (keyword in txt.lower() or place.lower() in txt.lower()):
                        result = sp
                        break
            if not result:
                for btn in self.driver.find_elements(By.XPATH, '//div[@role="button"]'):
                    txt = (btn.text or "").strip()
                    if txt and len(txt) < 120:
                        result = btn
                        break
            if not result:
                for sp in self.driver.find_elements(By.XPATH, '//span'):
                    txt = (sp.text or "").strip()
                    if txt and len(txt) < 90:
                        result = sp
                        break
            if not result:
                return
            self._click_el(result)
            time.sleep(3)

            next_btn = self._first_el(By.XPATH, "//*[@aria-label='Next' and (@role='button' or self::div)]", timeout=2)
            if next_btn:
                self._click_el(next_btn)
                time.sleep(2)

            post_btn = self._first_el(By.XPATH, "//div[@aria-label='Post' and @role='button']", timeout=4)
            if post_btn:
                self._click_el(post_btn)
                time.sleep(5)
        except Exception:
            pass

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


class ActiveAccountDialog(QDialog):
    def __init__(self, parent=None, config=None, selected_monitor=0):
        super().__init__(parent)
        self._config = config or {}
        self.setWindowTitle("Active Account")
        self.resize(1180, 520)
        self.setStyleSheet("QGroupBox { padding: 4px 8px 6px; margin-top: 10px; }")
        layout = QVBoxLayout(self)
        layout.setSpacing(6)
        layout.setContentsMargins(6, 6, 6, 6)

        feed_grp = QGroupBox("Feed Tasks")
        feed_layout = QVBoxLayout(feed_grp)

        feed_layout.setSpacing(6)

        # Row 1 (5 items): New Feed, Video Feed, Marketplace, Game Feed, View Profile
        row1 = QHBoxLayout()
        row1.setSpacing(6)
        self._newfeed_cb = QCheckBox("New Feed")
        self._newfeed_cb.setChecked(self._config.get("newfeed", False))
        row1.addWidget(self._newfeed_cb)
        row1.addWidget(QLabel("Scrolls:"))
        self._newfeed_count = QSpinBox()
        self._newfeed_count.setRange(1, 100)
        self._newfeed_count.setValue(int(self._config.get("newfeed_count", 10)))
        self._newfeed_count.setFixedWidth(52)
        row1.addWidget(self._newfeed_count)
        row1.addSpacing(10)
        self._videofeed_cb = QCheckBox("Video Feed")
        self._videofeed_cb.setChecked(self._config.get("videofeed", False))
        row1.addWidget(self._videofeed_cb)
        row1.addWidget(QLabel("Scrolls:"))
        self._videofeed_count = QSpinBox()
        self._videofeed_count.setRange(1, 100)
        self._videofeed_count.setValue(int(self._config.get("videofeed_count", 10)))
        self._videofeed_count.setFixedWidth(52)
        row1.addWidget(self._videofeed_count)
        row1.addSpacing(10)
        self._marketplace_cb = QCheckBox("Marketplace")
        self._marketplace_cb.setChecked(self._config.get("marketplace", False))
        row1.addWidget(self._marketplace_cb)
        row1.addWidget(QLabel("Scrolls:"))
        self._marketplace_count = QSpinBox()
        self._marketplace_count.setRange(1, 100)
        self._marketplace_count.setValue(int(self._config.get("marketplace_count", 10)))
        self._marketplace_count.setFixedWidth(52)
        row1.addWidget(self._marketplace_count)
        row1.addSpacing(10)
        self._gamefeed_cb = QCheckBox("Game Feed")
        self._gamefeed_cb.setChecked(self._config.get("gamefeed", False))
        row1.addWidget(self._gamefeed_cb)
        row1.addWidget(QLabel("Scrolls:"))
        self._gamefeed_count = QSpinBox()
        self._gamefeed_count.setRange(1, 100)
        self._gamefeed_count.setValue(int(self._config.get("gamefeed_count", 10)))
        self._gamefeed_count.setFixedWidth(52)
        row1.addWidget(self._gamefeed_count)
        row1.addSpacing(10)
        self._viewprofile_cb = QCheckBox("View Profile")
        self._viewprofile_cb.setChecked(self._config.get("viewprofile", False))
        row1.addWidget(self._viewprofile_cb)
        row1.addWidget(QLabel("Scrolls:"))
        self._viewprofile_count = QSpinBox()
        self._viewprofile_count.setRange(1, 100)
        self._viewprofile_count.setValue(int(self._config.get("viewprofile_count", 10)))
        self._viewprofile_count.setFixedWidth(52)
        row1.addWidget(self._viewprofile_count)
        row1.addStretch()
        feed_layout.addLayout(row1)

        # Row 2 (3 items): Watch Reel, Share Post, Like Post
        row2 = QHBoxLayout()
        row2.setSpacing(6)
        self._watchreel_cb = QCheckBox("Watch Reel")
        self._watchreel_cb.setChecked(self._config.get("watchreel", False))
        row2.addWidget(self._watchreel_cb)
        row2.addWidget(QLabel("Count:"))
        self._watchreel_count = QSpinBox()
        self._watchreel_count.setRange(1, 100)
        self._watchreel_count.setValue(int(self._config.get("watchreel_count", 5)))
        self._watchreel_count.setFixedWidth(52)
        row2.addWidget(self._watchreel_count)
        row2.addSpacing(10)
        self._sharepost_cb = QCheckBox("Share Post")
        self._sharepost_cb.setChecked(self._config.get("sharepost", False))
        row2.addWidget(self._sharepost_cb)
        row2.addWidget(QLabel("Count:"))
        self._sharepost_count = QSpinBox()
        self._sharepost_count.setRange(1, 100)
        self._sharepost_count.setValue(int(self._config.get("sharepost_count", 1)))
        self._sharepost_count.setFixedWidth(52)
        row2.addWidget(self._sharepost_count)
        row2.addSpacing(10)
        self._likepost_cb = QCheckBox("Like Post")
        self._likepost_cb.setChecked(self._config.get("likepost", False))
        row2.addWidget(self._likepost_cb)
        row2.addStretch()
        feed_layout.addLayout(row2)

        layout.addWidget(feed_grp)

        social_grp = QGroupBox("Social Tasks")
        social_layout = QVBoxLayout(social_grp)

        # One row (4 items): Read Notification, Add Friend, Confirm Friend, Check In
        srow1 = QHBoxLayout()
        srow1.setSpacing(6)
        self._readnotification_cb = QCheckBox("Read Notification")
        self._readnotification_cb.setChecked(self._config.get("readnotification", False))
        srow1.addWidget(self._readnotification_cb)
        srow1.addSpacing(10)
        self._addfriend_cb = QCheckBox("Add Friend")
        self._addfriend_cb.setChecked(self._config.get("addfriend", False))
        srow1.addWidget(self._addfriend_cb)
        srow1.addWidget(QLabel("Count:"))
        self._addfriend_count = QSpinBox()
        self._addfriend_count.setRange(1, 100)
        self._addfriend_count.setValue(int(self._config.get("addfriend_count", 2)))
        self._addfriend_count.setFixedWidth(52)
        srow1.addWidget(self._addfriend_count)
        srow1.addSpacing(10)
        self._confirmfriend_cb = QCheckBox("Confirm Friend")
        self._confirmfriend_cb.setChecked(self._config.get("confirmfriend", False))
        srow1.addWidget(self._confirmfriend_cb)
        srow1.addWidget(QLabel("Count:"))
        self._confirmfriend_count = QSpinBox()
        self._confirmfriend_count.setRange(1, 100)
        self._confirmfriend_count.setValue(int(self._config.get("confirmfriend_count", 2)))
        self._confirmfriend_count.setFixedWidth(52)
        srow1.addWidget(self._confirmfriend_count)
        srow1.addSpacing(10)
        self._checkin_cb = QCheckBox("Check In")
        self._checkin_cb.setChecked(self._config.get("checkin", False))
        srow1.addWidget(self._checkin_cb)
        srow1.addWidget(QLabel("Place:"))
        self._checkin_place = QLineEdit(self._config.get("checkin_place", "los angeles"))
        self._checkin_place.setFixedWidth(110)
        srow1.addWidget(self._checkin_place)
        srow1.addStretch()
        social_layout.addLayout(srow1)

        # Row 2: Check Primary Location (Privacy Center -> Location)
        srow2 = QHBoxLayout()
        srow2.setSpacing(6)
        self._primary_location_cb = QCheckBox("Check Primary Location")
        self._primary_location_cb.setChecked(bool(self._config.get("check_primary_location", False)))
        self._primary_location_cb.setToolTip(
            "Reads 'Your primary location' from "
            "https://www.facebook.com/privacy/guide/location/?entry_point=privacy_center_home"
        )
        srow2.addWidget(self._primary_location_cb)
        srow2.addSpacing(10)
        primary_location_hint = QLabel(
            "Privacy Center \u2192 Location \u2192 'Your primary location' "
            "(saved to the Primary location column)"
        )
        primary_location_hint.setEnabled(False)
        srow2.addWidget(primary_location_hint)
        srow2.addStretch()
        social_layout.addLayout(srow2)

        layout.addWidget(social_grp)

        delay_grp = QGroupBox("Delays (seconds)")
        delay_layout = QHBoxLayout(delay_grp)
        delay_layout.setSpacing(6)

        delay_layout.addWidget(QLabel("Scroll:"))
        self._delay_scroll_min = QSpinBox()
        self._delay_scroll_min.setRange(1, 60)
        self._delay_scroll_min.setValue(int(self._config.get("delay_scroll_min", 1)))
        self._delay_scroll_min.setFixedWidth(50)
        delay_layout.addWidget(self._delay_scroll_min)
        delay_layout.addWidget(QLabel("to"))
        self._delay_scroll_max = QSpinBox()
        self._delay_scroll_max.setRange(1, 60)
        self._delay_scroll_max.setValue(int(self._config.get("delay_scroll_max", 3)))
        self._delay_scroll_max.setFixedWidth(50)
        delay_layout.addWidget(self._delay_scroll_max)

        delay_layout.addSpacing(12)
        delay_layout.addWidget(QLabel("Add/Confirm:"))
        self._delay_addconfirm_min = QSpinBox()
        self._delay_addconfirm_min.setRange(1, 60)
        self._delay_addconfirm_min.setValue(int(self._config.get("delay_addconfirm_min", 2)))
        self._delay_addconfirm_min.setFixedWidth(50)
        delay_layout.addWidget(self._delay_addconfirm_min)
        delay_layout.addWidget(QLabel("to"))
        self._delay_addconfirm_max = QSpinBox()
        self._delay_addconfirm_max.setRange(1, 60)
        self._delay_addconfirm_max.setValue(int(self._config.get("delay_addconfirm_max", 5)))
        self._delay_addconfirm_max.setFixedWidth(50)
        delay_layout.addWidget(self._delay_addconfirm_max)
        delay_layout.addStretch()
        layout.addWidget(delay_grp)

        general_grp = QGroupBox("General")
        general_layout = QVBoxLayout(general_grp)
        general_layout.setSpacing(6)

        general_row1 = QHBoxLayout()
        general_row1.setSpacing(6)
        general_row1.addWidget(QLabel("Monitor:"))
        self._monitor_combo = QComboBox()
        from PySide6.QtWidgets import QApplication
        screens = QApplication.screens()
        for i, screen in enumerate(screens):
            name = screen.name()
            geom = screen.geometry()
            self._monitor_combo.addItem(f"Monitor {i + 1}: {name} ({geom.width()}x{geom.height()})")
        if 0 <= selected_monitor < self._monitor_combo.count():
            self._monitor_combo.setCurrentIndex(selected_monitor)
        self._monitor_combo.setFixedWidth(270)
        general_row1.addWidget(self._monitor_combo)
        general_row1.addSpacing(10)
        general_row1.addWidget(QLabel("Grid Columns:"))
        self._grid_columns_combo = QComboBox()
        self._grid_columns_combo.addItems([str(i) for i in range(1, 21)])
        self._grid_columns_combo.setCurrentText(str(self._config.get("grid_columns", 4)))
        self._grid_columns_combo.setFixedWidth(56)
        general_row1.addWidget(self._grid_columns_combo)
        general_row1.addSpacing(10)
        general_row1.addWidget(QLabel("Size:"))
        self._scale_factor_combo = QComboBox()
        self._scale_factor_combo.addItems([f"{x / 10:.1f}" for x in range(1, 21)])
        self._scale_factor_combo.setCurrentText(self._config.get("scale_factor", "0.7"))
        self._scale_factor_combo.setFixedWidth(56)
        general_row1.addWidget(self._scale_factor_combo)
        general_row1.addSpacing(10)
        general_row1.addWidget(QLabel("Loop:"))
        self._loop_count = QSpinBox()
        self._loop_count.setRange(1, 100)
        self._loop_count.setValue(int(self._config.get("loop_count", 1)))
        self._loop_count.setFixedWidth(52)
        general_row1.addWidget(self._loop_count)
        general_row1.addStretch()
        general_layout.addLayout(general_row1)

        layout.addWidget(general_grp)

        media_grp = QGroupBox("Profile & Cover (skipped when already set)")
        media_layout = QVBoxLayout(media_grp)
        media_layout.setSpacing(6)

        profile_row = QHBoxLayout()
        self._upload_profile_cb = QCheckBox("Upload Profile Picture")
        self._upload_profile_cb.setChecked(bool(self._config.get("upload_profile", False)))
        self._upload_profile_cb.toggled.connect(self._on_upload_profile_toggled)
        profile_row.addWidget(self._upload_profile_cb)
        profile_row.addSpacing(6)
        profile_row.addWidget(QLabel("Profile Folder:"))
        self._profile_folder_input = QLineEdit(str(self._config.get("profile_folder", "") or ""))
        self._profile_folder_input.setPlaceholderText("Folder with profile images...")
        self._profile_folder_input.setEnabled(self._upload_profile_cb.isChecked())
        self._profile_folder_input.setMinimumWidth(200)
        profile_row.addWidget(self._profile_folder_input)
        self._browse_profile_btn = QPushButton("Browse...")
        self._browse_profile_btn.setEnabled(self._upload_profile_cb.isChecked())
        self._browse_profile_btn.clicked.connect(
            lambda: self._browse_folder(self._profile_folder_input)
        )
        profile_row.addWidget(self._browse_profile_btn)
        profile_row.addStretch()
        media_layout.addLayout(profile_row)

        cover_row = QHBoxLayout()
        self._upload_cover_cb = QCheckBox("Upload Cover Photo")
        self._upload_cover_cb.setChecked(bool(self._config.get("upload_cover", False)))
        self._upload_cover_cb.toggled.connect(self._on_upload_cover_toggled)
        cover_row.addWidget(self._upload_cover_cb)
        cover_row.addSpacing(6)
        cover_row.addWidget(QLabel("Cover Folder:"))
        self._cover_folder_input = QLineEdit(str(self._config.get("cover_folder", "") or ""))
        self._cover_folder_input.setPlaceholderText("Folder with cover images...")
        self._cover_folder_input.setEnabled(self._upload_cover_cb.isChecked())
        self._cover_folder_input.setMinimumWidth(200)
        cover_row.addWidget(self._cover_folder_input)
        self._browse_cover_btn = QPushButton("Browse...")
        self._browse_cover_btn.setEnabled(self._upload_cover_cb.isChecked())
        self._browse_cover_btn.clicked.connect(
            lambda: self._browse_folder(self._cover_folder_input)
        )
        cover_row.addWidget(self._browse_cover_btn)
        cover_row.addStretch()
        media_layout.addLayout(cover_row)

        media_layout.addWidget(QLabel(
            "An existing profile picture / cover photo is kept; the upload only runs when it is missing."
        ))

        layout.addWidget(media_grp)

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

        # Grow (never shrink below 1180x520) to fit the content so the bottom
        # buttons/labels are never clipped.
        hint = self.sizeHint()
        self.resize(max(1180, hint.width()), max(520, hint.height()))

    def _on_upload_profile_toggled(self, checked):
        self._profile_folder_input.setEnabled(checked)
        self._browse_profile_btn.setEnabled(checked)

    def _on_upload_cover_toggled(self, checked):
        self._cover_folder_input.setEnabled(checked)
        self._browse_cover_btn.setEnabled(checked)

    def _browse_folder(self, input_widget):
        folder = QFileDialog.getExistingDirectory(
            self, "Select Images Folder", input_widget.text().strip()
        )
        if folder:
            input_widget.setText(folder)

    def _on_save(self):
        self.config = {
            "newfeed": self._newfeed_cb.isChecked(),
            "newfeed_count": self._newfeed_count.value(),
            "likepost": self._likepost_cb.isChecked(),
            "videofeed": self._videofeed_cb.isChecked(),
            "videofeed_count": self._videofeed_count.value(),
            "marketplace": self._marketplace_cb.isChecked(),
            "marketplace_count": self._marketplace_count.value(),
            "gamefeed": self._gamefeed_cb.isChecked(),
            "gamefeed_count": self._gamefeed_count.value(),
            "viewprofile": self._viewprofile_cb.isChecked(),
            "viewprofile_count": self._viewprofile_count.value(),
            "watchreel": self._watchreel_cb.isChecked(),
            "watchreel_count": self._watchreel_count.value(),
            "sharepost": self._sharepost_cb.isChecked(),
            "sharepost_count": self._sharepost_count.value(),
            "readnotification": self._readnotification_cb.isChecked(),
            "addfriend": self._addfriend_cb.isChecked(),
            "addfriend_count": self._addfriend_count.value(),
            "confirmfriend": self._confirmfriend_cb.isChecked(),
            "confirmfriend_count": self._confirmfriend_count.value(),
            "checkin": self._checkin_cb.isChecked(),
            "checkin_place": self._checkin_place.text().strip(),
            "check_primary_location": self._primary_location_cb.isChecked(),
            "delay_scroll_min": self._delay_scroll_min.value(),
            "delay_scroll_max": self._delay_scroll_max.value(),
            "delay_addconfirm_min": self._delay_addconfirm_min.value(),
            "delay_addconfirm_max": self._delay_addconfirm_max.value(),
            "upload_profile": self._upload_profile_cb.isChecked(),
            "profile_folder": self._profile_folder_input.text().strip(),
            "upload_cover": self._upload_cover_cb.isChecked(),
            "cover_folder": self._cover_folder_input.text().strip(),
            "monitor_index": self._monitor_combo.currentIndex(),
            "grid_columns": int(self._grid_columns_combo.currentText()),
            "scale_factor": self._scale_factor_combo.currentText(),
            "loop_count": self._loop_count.value(),
        }
        self.monitor_index = self._monitor_combo.currentIndex()
        self.accept()
