import json
import os
import random
import re
import shutil
import tempfile
import time

from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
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

STATUS_TAG = "[POST REEL]"


def _tag_status(msg):
    text = str(msg or "").strip()
    if not text:
        return ""
    if text.startswith("["):
        end = text.find("]")
        if 0 < end <= 16:
            text = text[end + 1:].strip()
    return f"{STATUS_TAG} {text}" if text else ""


VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm", ".avi"}

AUTH_FAILURE_MARKERS = (
    "checkpoint", "/login", "login?", "recover", "disabled",
    "security check", "confirm your identity", "enter your password",
    "log in to facebook", "forgotten password", "account locked",
)

FILE_INPUT_SELECTORS = [
    'input[type="file"][accept*="video"]',
    'input[type="file"]',
]

CAPTION_SELECTORS = [
    'div[role="textbox"][contenteditable="true"][aria-label="Describe your reel..."]',
    'div[role="textbox"][contenteditable="true"]',
    'div[contenteditable="true"][aria-label*="Write"]',
    'textarea[placeholder*="caption"]',
    'textarea[placeholder*="Write"]',
    'div[aria-label*="caption"]',
    'div[aria-label*="Write"]',
]

POST_BUTTON_SELECTORS = [
    '//div[@role="button" and @aria-label="Post" and normalize-space(text())="Post"]',
    '//div[@role="button" and (normalize-space(text())="Post" or normalize-space(text())="Share" or normalize-space(text())="Share now")]',
    '//button[normalize-space(text())="Post" or normalize-space(text())="Share"]',
    '//div[@aria-label="Post" or @aria-label="Share"]',
    '//span[text()="Post" or text()="Share"]/ancestor::div[@role="button"]',
]

SWITCH_BUTTON_SELECTORS = [
    '//div[@role="button" and @aria-label="Switch Now"]',
    '//div[@role="button" and @aria-label="Switch into Pule Movie\'s Page to take more actions"]',
    '//*[normalize-space(text())="Switch Now"]/ancestor::div[@role="button"]',
]

NEXT_BUTTON_SELECTORS = [
    '//div[@role="button" and normalize-space(text())="Next"]',
    '//button[normalize-space(text())="Next"]',
    '//div[@aria-label="Next"]',
]


class PostReelError(Exception):
    pass


class SessionError(PostReelError):
    pass


def collect_videos(folder, count=1, randomize=False):
    folder = str(folder or "").strip()
    if not folder or not os.path.isdir(folder):
        return [], f"Video folder not found: {folder}"
    files = [
        os.path.join(folder, name)
        for name in os.listdir(folder)
        if os.path.splitext(name)[1].lower() in VIDEO_EXTS
        and os.path.isfile(os.path.join(folder, name))
    ]
    if not files:
        return [], f"No videos in folder: {folder}"
    files.sort()
    if randomize:
        random.shuffle(files)
    return files[:max(1, int(count))], ""


def move_to_used(video_path):
    src = str(video_path or "").strip()
    if not src or not os.path.exists(src):
        return src
    used_dir = os.path.join(os.path.dirname(src), "usedvideo")
    os.makedirs(used_dir, exist_ok=True)
    base = os.path.basename(src)
    name, ext = os.path.splitext(base)
    dest = os.path.join(used_dir, base)
    i = 1
    while os.path.exists(dest):
        dest = os.path.join(used_dir, f"{name}_{i}{ext}")
        i += 1
    shutil.move(src, dest)
    return dest


class PostReelWorker(QObject):
    finished = Signal()
    error = Signal(str)
    progress = Signal(str, int)
    posted = Signal(str, str)
    driver_ready = Signal(object)

    def __init__(self, entry, page, cfg, visual_row, chrome_config=None,
                 monitor_index=0, grid_index=0):
        super().__init__()
        self.entry = entry or {}
        self.page = page or {}
        self.cfg = cfg or {}
        self._visual_row = visual_row
        self._chrome_config = chrome_config or {}
        self._monitor_index = monitor_index
        self._grid_index = grid_index
        self._stop_flag = False
        self.driver = None
        self.profile_dir = None

    def _emit_status(self, msg):
        self.progress.emit(_tag_status(msg), self._visual_row)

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

    def _first_element(self, selectors, timeout=3, by=By.CSS_SELECTOR):
        for sel in selectors:
            try:
                el = WebDriverWait(self.driver, timeout).until(
                    EC.presence_of_element_located((by, sel))
                )
                if el:
                    return el
            except (TimeoutException, NoSuchElementException):
                continue
        return None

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
        self.profile_dir = tempfile.mkdtemp(prefix="fb_reel_")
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

    def _open_reel_composer(self):
        url = self._page_url()
        self._emit_status(f"Opening page: {self.page.get('Page Name', '') or self.page.get('PID', '')}")
        self.driver.get(url)
        time.sleep(4)
        switch_btn = self._first_clickable(SWITCH_BUTTON_SELECTORS, timeout=3, by=By.XPATH)
        if switch_btn and self._click(switch_btn):
            self._emit_status(f"Switching into Page: {self.page.get('Page Name', '') or self.page.get('PID', '')}")
            time.sleep(5)
        self._check_session()

    def _video_file_input(self, timeout=8):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self._stop_flag:
                return None
            inputs = self.driver.find_elements(By.CSS_SELECTOR, "input[type='file']")
            for el in inputs:
                accept = (el.get_attribute("accept") or "").lower()
                if "video" in accept:
                    return el
            time.sleep(0.5)
        return None

    def _upload_video(self, video_path):
        file_input = self._video_file_input(timeout=8)
        if not file_input:
            raise PostReelError("Could not find reel file upload input.")
        self._emit_status("Uploading video...")
        try:
            file_input.send_keys(os.path.abspath(video_path))
        except WebDriverException:
            self.driver.execute_script(
                "arguments[0].style.display='block';arguments[0].style.opacity='1';", file_input
            )
            file_input.send_keys(os.path.abspath(video_path))
        try:
            WebDriverWait(self.driver, 40).until(
                lambda d: "post/create" in (d.current_url or "")
                and bool(d.find_elements(By.CSS_SELECTOR, 'div[role="textbox"][contenteditable="true"]'))
            )
        except TimeoutException:
            raise PostReelError("Reel composer did not open after upload.")
        try:
            WebDriverWait(self.driver, 20).until(
                lambda d: bool(d.find_elements(By.XPATH, POST_BUTTON_SELECTORS[0]))
            )
        except TimeoutException:
            pass
        time.sleep(2)

    def _fill_caption(self):
        text = str(self.page.get("hashtag", "") or self.cfg.get("hashtag", "") or "").strip()
        if not text:
            return
        box = self._first_clickable(CAPTION_SELECTORS, timeout=15, by=By.CSS_SELECTOR)
        if not box:
            self._emit_status("Caption box not found; skipping caption.")
            return
        try:
            box.click()
            time.sleep(0.5)
            box.send_keys(text)
            time.sleep(1)
        except Exception:
            pass

    def _click_post(self):
        next_btn = self._first_clickable(NEXT_BUTTON_SELECTORS, timeout=2, by=By.XPATH)
        if next_btn and self._click(next_btn):
            time.sleep(3)
        post_btn = None
        for _ in range(3):
            post_btn = self._first_clickable(POST_BUTTON_SELECTORS, timeout=10, by=By.XPATH)
            if post_btn:
                break
            time.sleep(2)
        if not post_btn or not self._click(post_btn):
            raise PostReelError("Could not find Post / Share button.")
        try:
            WebDriverWait(self.driver, 25).until(
                lambda d: "post/create" not in (d.current_url or "")
            )
        except TimeoutException:
            pass
        time.sleep(3)

    def run(self):
        try:
            folder = str(self.page.get("path video", "") or self.cfg.get("path_video", "")).strip()
            count = int(self.cfg.get("post_reel_count", 1) or 1)
            randomize = bool(self.cfg.get("random_video", False))
            move_used = bool(self.cfg.get("move_to_used", False))
            wait_s = max(1, min(10, int(self.cfg.get("post_wait", 1) or 1)))

            videos, err = collect_videos(folder, count, randomize)
            if err:
                raise PostReelError(err)

            self._open_session()
            self._open_reel_composer()

            posted_count = 0
            for idx, video in enumerate(videos, 1):
                if self._stop_flag:
                    break
                self._emit_status(f"Posting reel {idx}/{len(videos)}: {os.path.basename(video)}")
                posted = False
                try:
                    if idx > 1:
                        self._open_reel_composer()
                    self._upload_video(video)
                    self._fill_caption()
                    self._click_post()
                    posted = True
                    posted_count += 1
                    self.posted.emit(video, os.path.basename(video))
                    self._emit_status(f"Posted reel {idx}/{len(videos)}")
                except Exception as e:
                    self._emit_status(f"Failed reel {idx}: {e}")
                    if idx == 1:
                        raise
                if posted and move_used:
                    try:
                        move_to_used(video)
                    except Exception as e:
                        self._emit_status(f"Move to usedvideo failed: {e}")
                if idx < len(videos) and not self._stop_flag:
                    time.sleep(wait_s)

            self._emit_status(f"Completed: {posted_count}/{len(videos)} reel(s) posted")
        except (SessionError, PostReelError) as e:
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
                msg = f"Post Reel failed: {e}"
                self._emit_status(msg)
                self.error.emit(msg)
        finally:
            self._quit_driver()
            self.finished.emit()
