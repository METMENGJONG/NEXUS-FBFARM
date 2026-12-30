import os
import random
import re
import shutil
import tempfile
import threading
import time

from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.common.exceptions import (
    ElementClickInterceptedException,
    NoSuchElementException,
    StaleElementReferenceException,
    TimeoutException,
    WebDriverException,
)
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from PySide6.QtCore import Qt, QObject, Signal, Slot, QMetaObject
from PySide6.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QGridLayout,
    QGroupBox,
    QCheckBox,
    QComboBox,
    QLineEdit,
    QLabel,
    QSpinBox,
    QPushButton,
    QFileDialog,
    QMessageBox,
    QPlainTextEdit,
)

from system.logic.browser import random_line, DEVICE_DIR, DRIVER_PATH, resolve_driver_path
from system.logic.chrome_option import build_chrome_options, position_window
from system.logic.get_page import inject_cookies, extract_pid_from_url
from system.logic.ip_geo import get_ip_geo, apply_ip_geo_cdp

def get_driver_path():
    try:
        return resolve_driver_path()
    except Exception:
        return DRIVER_PATH


STATUS_TAG = "[CREATE PAGE]"


def _tag_status(msg):
    text = str(msg or "").strip()
    if not text:
        return ""
    if text.startswith("["):
        end = text.find("]")
        if 0 < end <= 16:
            text = text[end + 1:].strip()
    return f"{STATUS_TAG} {text}" if text else ""


CREATE_PAGE_URL = "https://www.facebook.com/pages/create"
YOUR_PAGES_URL = "https://www.facebook.com/pages/?category=your_pages"

PAGE_TABLE_COLUMNS = [
    "#", "facebook (admin)", "PID", "Page Name", "path video",
    "path image", "hashtag", "note", "monetization", "last avtivity",
    "reach", "description",
]

DEFAULT_PAGE_CATEGORIES = [
    "Digital Creator",
    "Gaming Video Creator",
    "Entertainment",
    "Business",
    "Shopping & Retail",
    "Music",
    "Artist",
    "Sports",
]

DEFAULT_CREATE_PAGE_CONFIG = {
    "pages_per_account": 1,
    "page_category": "Digital Creator",
    "category_list": ["Digital Creator", "Gaming Video Creator", "Entertainment"],
    "names_list": [],
    "keyword": "",
    "bio": "",
    "bios": [],
    "profile_image": "",
    "profile_image_random": True,
    "profile_image_delete_used": False,
    "cover_image": "",
    "cover_image_random": True,
    "cover_image_delete_used": False,
    "delay_min": 5,
    "delay_max": 15,
    "dry_run": False,
}

AUTH_FAILURE_MARKERS = (
    "checkpoint", "/login", "login?", "login.php", "recover", "disabled",
    "security check", "confirm your identity",
)

SESSION_FAILURE_MARKERS = (
    "log in to facebook", "forgotten password", "enter your password",
    "your account has been disabled",
)

CREATE_ERROR_MARKERS = (
    ("you've reached the limit", "Facebook page creation limit reached"),
    ("you can’t create more pages", "Facebook page creation limit reached"),
    ("you can't create more pages", "Facebook page creation limit reached"),
    ("limit on how many pages", "Facebook page creation limit reached"),
    ("temporarily blocked from creating", "Temporarily blocked from creating pages"),
    ("temporarily blocked", "Temporarily blocked by Facebook"),
    ("something went wrong", ""),
)

_PAGE_SOURCE_ID_PATTERNS = [
    re.compile(r'"pageID"\s*:\s*"(\d{5,})"'),
    re.compile(r'"pageID"\s*:\s*(\d{5,})'),
    re.compile(r'"page_id"\s*:\s*"(\d{5,})"'),
    re.compile(r'"page_id"\s*:\s*(\d{5,})'),
    re.compile(r'"pageid"\s*:\s*"?(\d{5,})"?'),
    re.compile(r'profile\.php\?id=(\d{5,})'),
    re.compile(r'href="[^"]*[?&](?:id|page_id|pid)=(\d{5,})"'),
    re.compile(r'/pages/[^"\'/?#\s]+/(\d{5,})'),
]

_IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".bmp")

_GLOBAL_NAME_LOCK = threading.RLock()
_GLOBAL_USED_NAMES = set()

NAME_INPUT_SELECTORS = [
    (By.XPATH, "//label[.//span[normalize-space()='Page name'] or normalize-space()='Page name']//input"),
    (By.XPATH, "//input[@placeholder='Page name' or @aria-label='Page name' or @name='page_name']"),
    (By.XPATH, "//input[starts-with(@aria-label, 'Page name')]"),
    (By.CSS_SELECTOR, "input[placeholder='Page name']"),
    (By.CSS_SELECTOR, "input[aria-label='Page name']"),
    (By.CSS_SELECTOR, "input[name='page_name']"),
    (By.XPATH, "//label[contains(normalize-space(.), 'Page name') or contains(normalize-space(.), 'Page Name')]//input[not(@type='hidden')]"),
    (By.XPATH, "//input[@type='text' and not(@role='combobox') and not(contains(translate(@aria-label, 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'search')) and not(contains(translate(@placeholder, 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'search'))]"),
    (By.XPATH, "//div[@role='dialog']//input[@type='text' and not(@role='combobox')][1]"),
]

CATEGORY_INPUT_SELECTORS = [
    (By.XPATH, "//input[@aria-label='Search category' or starts-with(@aria-label, 'Search category')]"),
    (By.XPATH, "//label[.//span[contains(translate(normalize-space(.), 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'category')]]//input[@role='combobox' or @type='search' or @type='text']"),
    (By.XPATH, "//input[@placeholder='Category (required)' or @placeholder='Category' or @placeholder='Search category' or @name='category_name']"),
    (By.CSS_SELECTOR, "input[aria-label='Search category']"),
    (By.CSS_SELECTOR, "input[role='combobox'][placeholder*='Category']"),
    (By.XPATH, "//input[@role='combobox' and contains(translate(@aria-label, 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'category')]"),
    (By.XPATH, "//input[contains(translate(@placeholder, 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'category') and not(contains(translate(@aria-label, 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'facebook'))]"),
    (By.XPATH, "//label[contains(translate(normalize-space(.), 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'category')]//input[not(@type='hidden')]"),
]

BIO_INPUT_SELECTORS = [
    (By.XPATH, "//textarea[@placeholder='Bio' or starts-with(@placeholder, 'Bio') or @aria-label='Bio']"),
    (By.XPATH, "//input[@placeholder='Bio' or starts-with(@aria-label, 'Bio') or @aria-label='Bio']"),
    (By.CSS_SELECTOR, "textarea[placeholder*='Bio'], textarea[aria-label*='Bio']"),
    (By.XPATH, "//textarea[contains(@placeholder, 'Describe your Page') or contains(@aria-label, 'Bio')]"),
    (By.XPATH, "//label[contains(normalize-space(.), 'Bio')]/following::textarea[1]"),
]

BIO_DIALOG_INPUT_SELECTORS = [
    (By.XPATH, "//div[@role='dialog']//textarea"),
    (By.XPATH, "//div[@role='dialog']//input[@type='text']"),
    (By.XPATH, "//div[@aria-modal='true']//textarea"),
]

BIO_BUTTON_SELECTORS = [
    (By.XPATH, "//div[@role='button' and (starts-with(normalize-space(), 'Bio') or starts-with(normalize-space(), 'Add bio') or starts-with(normalize-space(), 'Edit bio') or @aria-label='Add bio' or @aria-label='Edit bio' or @aria-label='Bio' or .//span[starts-with(normalize-space(), 'Bio') or normalize-space()='Add bio' or normalize-space()='Edit bio'])]"),
    (By.XPATH, "//button[starts-with(normalize-space(), 'Bio') or starts-with(normalize-space(), 'Add bio') or starts-with(normalize-space(), 'Edit bio')]"),
    (By.XPATH, "//div[@role='button' and (@aria-label='Add details' or @aria-label='Edit details' or .//span[normalize-space()='Add details' or normalize-space()='Edit details'])]"),
]

CREATE_BUTTON_SELECTORS = [
    (By.XPATH, "//div[@role='button' and (@aria-label='Create a Page' or @aria-label='Create Page' or .//span[normalize-space()='Create a Page'] or .//span[normalize-space()='Create Page'] or normalize-space()='Create a Page' or normalize-space()='Create Page') and not(@aria-disabled='true')]"),
    (By.XPATH, "//button[(@aria-label='Create a Page' or @aria-label='Create Page' or .//span[normalize-space()='Create a Page'] or .//span[normalize-space()='Create Page'] or normalize-space()='Create a Page' or normalize-space()='Create Page') and not(@disabled)]"),
    (By.CSS_SELECTOR, "div[role='button'][aria-label='Create a Page']"),
    (By.CSS_SELECTOR, "div[role='button'][aria-label='Create Page']"),
    (By.XPATH, "//div[@role='button' and (.//span[normalize-space()='Create a Page'] or .//span[normalize-space()='Create Page']) and not(@aria-disabled='true')]"),
]

CREATE_NEW_PAGE_LINK_SELECTORS = [
    (By.XPATH, "//a[@role='link' and (.//span[contains(normalize-space(), 'Create new Page')] or normalize-space()='Create new Page' or normalize-space()='Create Page')]"),
    (By.XPATH, "//div[@role='link' and (contains(normalize-space(), 'Create new Page') or normalize-space()='Create Page')]"),
]

PUBLIC_PAGE_SELECTORS = [
    (By.XPATH, "//div[@role='button' and (normalize-space()='Public page' or .//span[normalize-space()='Public page'])]"),
    (By.XPATH, "//div[@role='radio' and contains(normalize-space(), 'Public page')]"),
    (By.XPATH, "//label[contains(normalize-space(), 'Public page')]"),
]

GET_STARTED_SELECTORS = [
    (By.XPATH, "//div[@role='button' and (@aria-label='Get started' or @aria-label='Get Started' or .//span[normalize-space()='Get started'] or .//span[normalize-space()='Get Started'])]"),
    (By.XPATH, "//button[normalize-space()='Get started' or normalize-space()='Get Started']"),
]

NEXT_BUTTON_SELECTORS = [
    (By.XPATH, "//div[@role='button' and (@aria-label='Next' or @aria-label='Continue' or .//span[normalize-space()='Next'] or .//span[normalize-space()='Continue']) and not(@aria-disabled='true')]"),
    (By.XPATH, "//button[normalize-space()='Next' or normalize-space()='Continue']"),
]

WIZARD_ADVANCE_SELECTORS = [
    (By.XPATH, "//div[@role='button' and (@aria-label='Skip' or @aria-label='Next' or @aria-label='Done' or @aria-label='Not now' or .//span[normalize-space()='Skip'] or .//span[normalize-space()='Next'] or .//span[normalize-space()='Done'] or .//span[normalize-space()='Not now']) and not(@aria-disabled='true')]"),
    (By.XPATH, "//button[normalize-space()='Skip' or normalize-space()='Next' or normalize-space()='Done' or normalize-space()='Not now']"),
]

SAVE_DIALOG_BUTTON_SELECTORS = [
    (By.XPATH, "//div[@role='dialog']//div[@role='button' and (.//span[normalize-space()='Save'] or .//span[normalize-space()='Done'] or normalize-space()='Save' or normalize-space()='Done') and not(@aria-disabled='true')]"),
    (By.XPATH, "//div[@role='dialog']//button[normalize-space()='Save' or normalize-space()='Done']"),
]

PROFILE_IMAGE_BUTTON_SELECTORS = [
    (By.XPATH, "//div[@role='button' and (contains(@aria-label, 'profile picture') or .//span[contains(normalize-space(), 'profile picture')] or .//span[contains(normalize-space(), 'Profile picture')])]"),
]

COVER_IMAGE_BUTTON_SELECTORS = [
    (By.XPATH, "//div[@role='button' and (contains(@aria-label, 'cover') or .//span[contains(normalize-space(), 'cover')])]"),
]

PROFILE_IMAGE_FILE_SELECTORS = [
    (By.XPATH, "//input[@type='file' and (contains(@aria-label, 'profile') or contains(@aria-label, 'Profile'))]"),
    (By.XPATH, "//input[@type='file' and contains(@accept, 'image')]"),
]

COVER_IMAGE_FILE_SELECTORS = [
    (By.XPATH, "//input[@type='file' and (contains(@aria-label, 'cover') or contains(@aria-label, 'Cover'))]"),
    (By.XPATH, "//div[@role='dialog']//input[@type='file' and contains(@accept, 'image')]"),
    (By.XPATH, "//input[@type='file' and contains(@accept, 'image')]"),
]


def _ensure_matching_chromedriver():
    current = ""
    try:
        from system.logic.chromedriver_update import (
            _get_chrome_version,
            get_version,
            update as update_chromedriver,
        )
        current = get_version() or ""
        chrome_ver = _get_chrome_version() or ""
        c_major = current.split(".")[0] if current else ""
        b_major = chrome_ver.split(".")[0] if chrome_ver else ""
        if c_major and b_major and c_major != b_major:
            try:
                update_chromedriver(force=True)
            except Exception:
                pass
    except Exception:
        pass
    return DRIVER_PATH


class SessionError(Exception):
    pass


class PageCreateError(Exception):
    pass


def _to_str_list(value, split_comma=True):
    if isinstance(value, (list, tuple)):
        items = value
    elif isinstance(value, str):
        raw = value.replace("\r\n", "\n")
        if split_comma:
            raw = raw.replace(",", "\n")
        items = raw.split("\n")
    else:
        return []
    out = []
    for item in items:
        s = str(item or "").strip()
        if s:
            out.append(s)
    return out


def _cfg_bool(value, default=False):
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    s = str(value).strip().lower()
    if s in ("1", "true", "yes", "on"):
        return True
    if s in ("0", "false", "no", "off", ""):
        return False
    return default


def normalize_create_page_config(cfg=None):
    raw = dict(cfg) if isinstance(cfg, dict) else {}
    merged = dict(DEFAULT_CREATE_PAGE_CONFIG)
    merged["category_list"] = list(DEFAULT_CREATE_PAGE_CONFIG["category_list"])
    merged["names_list"] = []
    merged["bios"] = []

    aliases = {
        "max_pages": "pages_per_account",
        "category": "page_category",
        "fb_category": "page_category",
        "names": "names_list",
        "name_list": "names_list",
        "page_names": "names_list",
        "bio_text": "bio",
        "page_bio": "bio",
        "profile_image_path": "profile_image",
        "cover_image_path": "cover_image",
    }
    for old_key, new_key in aliases.items():
        if raw.get(old_key) not in (None, "") and not raw.get(new_key):
            raw[new_key] = raw[old_key]

    delay_range = raw.get("delay_range")
    if isinstance(delay_range, (list, tuple)) and len(delay_range) >= 2:
        raw.setdefault("delay_min", delay_range[0])
        raw.setdefault("delay_max", delay_range[1])
    elif isinstance(raw.get("delay"), (int, float)):
        raw.setdefault("delay_min", raw["delay"])
        raw.setdefault("delay_max", raw["delay"])

    for key in merged:
        if key in raw and raw[key] is not None:
            merged[key] = raw[key]
    for key, val in raw.items():
        if key.startswith("_"):
            merged[key] = val

    try:
        merged["pages_per_account"] = max(1, min(50, int(merged["pages_per_account"] or 1)))
    except (TypeError, ValueError):
        merged["pages_per_account"] = 1

    merged["page_category"] = str(merged.get("page_category") or "").strip()
    merged["category_list"] = _to_str_list(merged.get("category_list"), split_comma=True) or list(
        DEFAULT_CREATE_PAGE_CONFIG["category_list"]
    )
    merged["names_list"] = _to_str_list(merged.get("names_list"), split_comma=False)
    merged["bios"] = _to_str_list(merged.get("bios"), split_comma=False)
    merged["keyword"] = str(merged.get("keyword") or "").strip()
    merged["bio"] = str(merged.get("bio") or "").strip()
    merged["profile_image"] = str(merged.get("profile_image") or "").strip()
    merged["cover_image"] = str(merged.get("cover_image") or "").strip()
    # Folder image options: random pick from the folder + delete the used file.
    merged["profile_image_random"] = _cfg_bool(merged.get("profile_image_random"), True)
    merged["cover_image_random"] = _cfg_bool(merged.get("cover_image_random"), True)
    merged["profile_image_delete_used"] = _cfg_bool(merged.get("profile_image_delete_used"), False)
    merged["cover_image_delete_used"] = _cfg_bool(merged.get("cover_image_delete_used"), False)

    try:
        d_min = float(merged.get("delay_min", 0) or 0)
    except (TypeError, ValueError):
        d_min = 0.0
    try:
        d_max = float(merged.get("delay_max", d_min) or 0)
    except (TypeError, ValueError):
        d_max = d_min
    d_min = max(0.0, d_min)
    d_max = max(d_min, d_max)
    merged["delay_min"] = d_min
    merged["delay_max"] = d_max
    merged["dry_run"] = bool(merged.get("dry_run", False))
    return merged


def _clean_page_name(text):
    s = re.sub(r"\s+", " ", str(text or "")).strip(" \t\r\n|•·-–—")
    if len(s) > 75:
        cut = s[:75]
        if " " in cut:
            cut = cut.rsplit(" ", 1)[0]
        s = cut.strip()
    return s


def build_page_payload(account, config):
    acc = account if isinstance(account, dict) else {}
    cfg = normalize_create_page_config(config)

    uid = str(acc.get("UID") or acc.get("uid") or "").strip()
    admin_name = str(acc.get("Name") or acc.get("admin_name") or "").strip()

    cat_raw = cfg.get("page_category")
    if not cat_raw and cfg.get("category_list"):
        category = random.choice(cfg["category_list"])
    else:
        cat_parts = _to_str_list(cat_raw, split_comma=True)
        category = random.choice(cat_parts) if len(cat_parts) > 1 else (cat_parts[0] if cat_parts else "Digital Creator")

    bio = cfg.get("bio") or ""
    if not bio and cfg.get("bios"):
        bio = random.choice(cfg["bios"])

    profile_image = cfg.get("profile_image") or ""
    cover_image = cfg.get("cover_image") or ""

    name_pool = []
    for raw_name in _to_str_list(cfg.get("names_list"), split_comma=False):
        cleaned = _clean_page_name(raw_name)
        if cleaned:
            name_pool.append(cleaned)
    if not name_pool:
        raise ValueError("Names list is empty. Please enter at least one page name in Auto Create Page settings.")

    used = cfg["_used_names"] if isinstance(cfg.get("_used_names"), set) else _GLOBAL_USED_NAMES
    with _GLOBAL_NAME_LOCK:
        used_norm = {str(u).strip().casefold() for u in used if str(u or "").strip()}
        unused = [n for n in name_pool if n.casefold() not in used_norm]
        chosen = random.choice(unused if unused else name_pool)
        used.add(chosen.casefold())

    return {
        "page_name": chosen,
        "name": chosen,
        "category": category,
        "bio": bio,
        "profile_image": profile_image,
        "cover_image": cover_image,
        "profile_image_random": bool(cfg.get("profile_image_random", True)),
        "cover_image_random": bool(cfg.get("cover_image_random", True)),
        "profile_image_delete_used": bool(cfg.get("profile_image_delete_used", False)),
        "cover_image_delete_used": bool(cfg.get("cover_image_delete_used", False)),
        "uid": uid,
        "admin_name": admin_name,
        "user_agent": str(acc.get("User-Agents") or acc.get("user_agent") or "").strip(),
    }


def make_page_record(payload, page_id="", status="Live", reason="", page_no="1", cfg=None):
    p = payload if isinstance(payload, dict) else {}
    c = cfg if isinstance(cfg, dict) else {}
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    pid = str(page_id or p.get("page_id") or "").strip()
    page_name = str(p.get("page_name") or p.get("Page Name") or "").strip()
    uid = str(p.get("uid") or p.get("UID") or "").strip()
    admin_name = str(p.get("admin_name") or p.get("Name") or "").strip()
    admin_label = f"{admin_name} ({uid})" if admin_name and uid else (admin_name or uid)
    category = str(p.get("category") or c.get("page_category") or "").strip()
    bio = str(p.get("bio") or "").strip()
    status_text = str(status or "Live")
    desc = reason or bio or ("Page created" if status_text == "Live" else status_text)

    rec = {k: "" for k in PAGE_TABLE_COLUMNS}
    rec.update({
        "#": str(page_no),
        "facebook (admin)": admin_label,
        "PID": pid,
        "Page Name": page_name,
        "path video": str(c.get("path_video", "") or ""),
        "path image": str(c.get("path_image", "") or ""),
        "hashtag": str(c.get("hashtag", "") or ""),
        "note": category,
        "monetization": "",
        "last avtivity": now,
        "reach": "",
        "description": desc,
        "uid": uid,
        "admin_name": admin_name,
        "page_id": pid,
        "page_name": page_name,
        "category": category,
        "bio": bio,
        "date_create": now,
        "status": status_text,
        "user_agent": str(p.get("user_agent") or p.get("User-Agents") or "").strip(),
    })
    if reason:
        rec["reason"] = str(reason)
    return rec


def reset_page_name_batch():
    with _GLOBAL_NAME_LOCK:
        _GLOBAL_USED_NAMES.clear()


def _resolve_image_file(path_str, randomize=True):
    """Return the image file to upload.

    * a file path -> that file
    * a folder    -> a random image from the folder when ``randomize`` is True,
                     otherwise the first image (sorted by file name)
    """
    p = os.path.expanduser(str(path_str or "").strip())
    if not p:
        return ""
    if os.path.isfile(p):
        return os.path.abspath(p)
    if os.path.isdir(p):
        files = sorted(
            os.path.join(p, f) for f in os.listdir(p)
            if f.lower().endswith(_IMAGE_EXTS) and os.path.isfile(os.path.join(p, f))
        )
        if not files:
            return ""
        return os.path.abspath(random.choice(files) if randomize else files[0])
    return ""


def _delete_used_image(path):
    """Delete an uploaded image from its folder (best effort)."""
    try:
        if path and os.path.isfile(path):
            os.remove(path)
            return True
    except Exception:
        pass
    return False


class CreatePageWorker(QObject):
    progress = Signal(str, int)
    status = Signal(int, str, str)
    page_created = Signal(dict)
    error = Signal(str)
    finished = Signal()
    driver_ready = Signal(object)

    def __init__(self, entry, config=None, visual_row=0, chrome_config=None,
                 monitor_index=0, grid_index=0, used_names=None, name_counters=None,
                 max_pages=None, account_index=None, cat_name=""):
        super().__init__()
        self.entry = entry if isinstance(entry, dict) else {}
        self.config = dict(config) if isinstance(config, dict) else {}
        if max_pages is not None:
            self.config["pages_per_account"] = max_pages
        self._visual_row = int(visual_row or 0)
        self._chrome_config = dict(chrome_config or {})
        self._monitor_index = monitor_index
        self._grid_index = grid_index
        self._used_names = used_names if isinstance(used_names, set) else set()
        self._name_counters = name_counters if isinstance(name_counters, dict) else {}
        self._account_index = account_index
        self._cat_name = str(cat_name or "")
        self._stop_flag = False
        self.driver = None
        self.profile_dir = None
        self.user_agent = ""
        self.created_pages = []
        self.failed_reasons = []
        self._self_ids = set()

    def stop(self):
        self._stop_flag = True
        drv = self.driver
        if drv is not None:
            try:
                QMetaObject.invokeMethod(self, "_quit_driver", Qt.ConnectionType.QueuedConnection)
            except Exception:
                pass

    @Slot()
    def _quit_driver(self):
        drv = self.driver
        self.driver = None
        if drv is not None:
            try:
                drv.quit()
            except Exception:
                pass
        if self.profile_dir:
            path = self.profile_dir
            self.profile_dir = None
            try:
                if os.path.basename(os.path.normpath(path)).startswith("fb_create_page_"):
                    shutil.rmtree(path, ignore_errors=True)
            except Exception:
                pass

    def _interruptible_sleep(self, seconds):
        try:
            total = max(0.0, float(seconds or 0))
        except (TypeError, ValueError):
            total = 0.0
        end = time.time() + total
        while not self._stop_flag:
            remaining = end - time.time()
            if remaining <= 0:
                break
            time.sleep(min(0.25, remaining))

    def _emit_progress(self, msg):
        self.progress.emit(_tag_status(msg), self._visual_row)

    def _emit_state(self, state, detail=""):
        detail = str(detail or "")
        self.progress.emit(_tag_status(detail or str(state)), self._visual_row)
        self.status.emit(self._visual_row, str(state), detail)

    def _stop_pending_load(self):
        if not self.driver:
            return
        try:
            self.driver.execute_script("window.stop();")
        except Exception:
            pass

    def _dom_usable(self):
        if not self.driver:
            return False
        try:
            return bool(self.driver.execute_script(
                "return !!(document.body && document.body.innerText && document.body.innerText.trim().length > 0);"
            ))
        except Exception:
            return True

    def _safe_get(self, url, retries=1, wait_after=2):
        if not self.driver:
            return False
        for attempt in range(max(0, int(retries)) + 1):
            if self._stop_flag:
                return False
            try:
                self.driver.get(url)
                self._interruptible_sleep(wait_after)
                return True
            except TimeoutException:
                self._stop_pending_load()
                self._interruptible_sleep(1)
                if self._dom_usable():
                    return True
            except WebDriverException as e:
                if self._stop_flag:
                    return False
                msg = str(e).lower()
                if "timeout" in msg or "timed out" in msg:
                    self._stop_pending_load()
                    if self._dom_usable():
                        return True
                if attempt >= retries:
                    raise
                self._interruptible_sleep(1)
        return False

    @staticmethod
    def _iter_locators(selectors):
        for item in selectors or []:
            if isinstance(item, (list, tuple)) and len(item) >= 2:
                yield item[0], item[1]
            elif isinstance(item, str):
                s = item.strip()
                if s.startswith("//") or s.startswith("(//") or s.startswith(".//"):
                    yield By.XPATH, s
                else:
                    yield By.CSS_SELECTOR, s

    def _first(self, selectors, timeout=5, clickable=False):
        if not self.driver or self._stop_flag:
            return None
        locators = list(self._iter_locators(selectors))
        if not locators:
            return None
        deadline = time.time() + max(0.0, float(timeout or 0))
        for by, sel in locators:
            if self._stop_flag:
                return None
            remaining = max(0.0, deadline - time.time())
            try:
                cond = EC.element_to_be_clickable((by, sel)) if clickable else EC.presence_of_element_located((by, sel))
                el = WebDriverWait(self.driver, remaining, poll_frequency=0.2).until(cond)
                if el is not None:
                    if clickable and not self._is_clickable_el(el):
                        continue
                    return el
            except (TimeoutException, WebDriverException, NoSuchElementException, StaleElementReferenceException):
                continue

        while True:
            for by, sel in locators:
                try:
                    els = self.driver.find_elements(by, sel) or []
                    for el in els:
                        if el is None:
                            continue
                        if clickable and not self._is_clickable_el(el):
                            continue
                        return el
                except (NoSuchElementException, StaleElementReferenceException, WebDriverException):
                    continue
            if time.time() >= deadline or self._stop_flag:
                break
            self._interruptible_sleep(min(0.3, max(0.05, deadline - time.time())))
        return None

    def _first_clickable(self, selectors, timeout=5):
        return self._first(selectors, timeout=timeout, clickable=True)

    @staticmethod
    def _is_clickable_el(el):
        try:
            if el.get_attribute("aria-disabled") == "true":
                return False
            if el.get_attribute("disabled"):
                return False
        except Exception:
            pass
        return True

    def _click(self, el):
        if el is None or not self.driver:
            return False
        try:
            el.click()
            return True
        except (WebDriverException, StaleElementReferenceException, ElementClickInterceptedException):
            try:
                self.driver.execute_script("arguments[0].click();", el)
                return True
            except Exception:
                try:
                    self.driver.execute_script(
                        "arguments[0].dispatchEvent(new MouseEvent('click', {bubbles: true, cancelable: true, view: window}));",
                        el,
                    )
                    return True
                except Exception:
                    return False

    def _fill_input(self, el, text):
        if el is None:
            return False
        text = str(text or "")
        if self.driver:
            try:
                self.driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", el)
            except Exception:
                pass
        try:
            el.click()
        except Exception:
            pass
        try:
            el.send_keys(Keys.CONTROL, "a")
            el.send_keys(Keys.BACKSPACE)
        except Exception:
            pass
        try:
            el.send_keys(text)
        except Exception:
            pass
        try:
            val = el.get_attribute("value")
        except Exception:
            val = None
        if val is not None and str(val).strip():
            return True
        if self.driver:
            try:
                self.driver.execute_script(
                    "const el = arguments[0], val = arguments[1];"
                    "el.focus();"
                    "const proto = Object.getPrototypeOf(el);"
                    "const desc = proto ? Object.getOwnPropertyDescriptor(proto, 'value') : null;"
                    "if (desc && desc.set) { desc.set.call(el, val); } else { el.value = val; }"
                    "el.dispatchEvent(new Event('input', {bubbles: true}));"
                    "el.dispatchEvent(new Event('change', {bubbles: true}));",
                    el, text,
                )
                return True
            except Exception:
                pass
        return False

    def _collect_elements(self, selectors):
        out = []
        if not self.driver:
            return out
        seen = set()
        for by, sel in self._iter_locators(selectors):
            try:
                for el in self.driver.find_elements(by, sel) or []:
                    key = getattr(el, "id", None) or id(el)
                    if key not in seen:
                        seen.add(key)
                        out.append(el)
            except Exception:
                continue
        return out

    def _open_session(self):
        cookie_raw = str(self.entry.get("Cookie", "") or "").strip()
        if not cookie_raw:
            raise SessionError("No cookie data for this account.")

        self._emit_progress("Opening browser...")
        self.profile_dir = tempfile.mkdtemp(prefix="fb_create_page_")
        ua = str(self.entry.get("User-Agents", "") or "").strip()
        chrome_ua = ua if ("Chrome/" in ua and "Firefox/" not in ua and "Edg/" not in ua) else None
        self.user_agent = ua or ""

        ip_geo = get_ip_geo() or {}
        lang = ip_geo.get("locale") or random_line(os.path.join(DEVICE_DIR, "languages.txt"))
        timezone = ip_geo.get("timezone") or random_line(os.path.join(DEVICE_DIR, "timezones.txt"))

        options = build_chrome_options(
            user_data_dir=self.profile_dir,
            ua=chrome_ua,
            lang=lang,
            timezone=timezone,
            scale_factor=self._chrome_config.get("scale_factor", "0.7"),
        )
        service = Service(executable_path=_ensure_matching_chromedriver())
        self.driver = webdriver.Chrome(service=service, options=options)
        try:
            self.driver_ready.emit(self.driver)
        except Exception:
            pass
        try:
            self.driver.set_page_load_timeout(45)
        except Exception:
            pass
        try:
            apply_ip_geo_cdp(self.driver, ip_geo)
        except Exception:
            pass

        self._emit_progress("Injecting cookies...")
        self._safe_get("https://www.facebook.com/", retries=1, wait_after=2)
        if self._stop_flag:
            return False

        inject_res = inject_cookies(
            self.driver, cookie_raw, log=self._emit_progress,
            stop_flag=lambda: self._stop_flag,
        )
        if not inject_res.get("ok"):
            self._emit_progress(
                f"Cookie inject incomplete: missing={inject_res.get('missing')} "
                f"injected={inject_res.get('injected')}/{inject_res.get('total')}"
            )
        if self._stop_flag:
            return False

        self._safe_get("https://www.facebook.com/", retries=1, wait_after=3)
        if self._stop_flag:
            return False

        try:
            for c in self.driver.get_cookies() or []:
                if isinstance(c, dict) and c.get("name") == "c_user" and c.get("value"):
                    self._self_ids.add(str(c.get("value")))
        except Exception:
            pass
        uid = str(self.entry.get("UID", "") or "").strip()
        if uid:
            self._self_ids.add(uid)

        try:
            actual_ua = self.driver.execute_script("return navigator.userAgent || ''")
            if isinstance(actual_ua, str) and actual_ua.strip():
                self.user_agent = actual_ua.strip()
        except Exception:
            pass

        try:
            position_window(
                self.driver,
                self._grid_index,
                grid_columns=int(self._chrome_config.get("grid_columns", 4)),
                monitor_index=int(self._monitor_index or 0),
            )
        except Exception:
            pass

        self._check_session()
        return True

    def _check_session(self):
        if not self.driver:
            raise SessionError("Browser session is closed.")
        url = str(getattr(self.driver, "current_url", "") or "").lower()
        if "checkpoint" in url or "security check" in url:
            raise SessionError("Checkpoint / security check required.")
        if "disabled" in url:
            raise SessionError("Account disabled.")
        if "/login" in url or "login.php" in url or "login?" in url:
            raise SessionError("Session expired (login required).")
        if "/recover" in url or "recover" in url and "facebook" not in url:
            raise SessionError("Account recovery / checkpoint required.")

        body = ""
        try:
            body = str(self.driver.find_element(By.TAG_NAME, "body").text or "").lower()
        except Exception:
            body = ""

        if "security check" in body or "confirm your identity" in body:
            raise SessionError("Checkpoint / identity confirmation required.")
        if "your account has been disabled" in body:
            raise SessionError("Account disabled.")

        for marker in SESSION_FAILURE_MARKERS:
            if marker in body or marker in url:
                if marker == "log in to facebook" and self._has_c_user():
                    continue
                raise SessionError("Cookie session invalid (login required).")
        return True

    def _has_c_user(self):
        try:
            for c in self.driver.get_cookies() or []:
                if isinstance(c, dict) and c.get("name") == "c_user" and c.get("value"):
                    return True
        except Exception:
            pass
        return False

    def _find_name_input(self, timeout=6):
        el = self._first(NAME_INPUT_SELECTORS, timeout=timeout, clickable=True)
        if el is not None:
            return el
        if not self.driver:
            return None
        try:
            found = self.driver.execute_script(
                "const vis = e => { const r = e.getBoundingClientRect(); return !!(r.width && r.height); };"
                "const inputs = Array.from(document.querySelectorAll('input')).filter(e => vis(e) && e.type !== 'hidden' && e.type !== 'search' && e.getAttribute('role') !== 'combobox');"
                "for (const inp of inputs) {"
                "  const lbl = inp.closest('label');"
                "  if (lbl && (lbl.innerText || '').toLowerCase().includes('page name')) return inp;"
                "}"
                "return inputs.length === 1 ? inputs[0] : null;"
            )
            return found
        except Exception:
            return None

    def _advance_intro_if_needed(self):
        name_el = self._find_name_input(timeout=6)
        if name_el is not None:
            return name_el

        url = str(getattr(self.driver, "current_url", "") or "").lower()
        if "/pages" in url and "pages/create" not in url:
            link = self._first_clickable(CREATE_NEW_PAGE_LINK_SELECTORS, timeout=2)
            if link is not None and self._click(link):
                self._interruptible_sleep(2)
                name_el = self._find_name_input(timeout=6)
                if name_el is not None:
                    return name_el

        for _ in range(4):
            if self._stop_flag:
                break
            clicked = False
            pub = self._first_clickable(PUBLIC_PAGE_SELECTORS, timeout=1)
            if pub is not None:
                clicked = self._click(pub) or clicked
                self._interruptible_sleep(0.5)
            nxt = self._first_clickable(GET_STARTED_SELECTORS, timeout=1)
            if nxt is None:
                nxt = self._first_clickable(NEXT_BUTTON_SELECTORS, timeout=1)
            if nxt is not None:
                clicked = self._click(nxt) or clicked
            if not clicked:
                break
            self._interruptible_sleep(2)
            name_el = self._find_name_input(timeout=6)
            if name_el is not None:
                return name_el

        raise PageCreateError("Page name input not found on Create Page page.")

    def _find_category_input(self, timeout=10):
        el = self._first(CATEGORY_INPUT_SELECTORS, timeout=timeout, clickable=True)
        if el is not None:
            return el
        if not self.driver:
            return None
        try:
            found = self.driver.execute_script(
                "const vis = e => { const r = e.getBoundingClientRect(); return !!(r.width && r.height); };"
                "const cands = Array.from(document.querySelectorAll('input[role=\"combobox\"], input[type=\"search\"], input[type=\"text\"]'));"
                "return cands.find(e => {"
                "  if (!vis(e)) return false;"
                "  const s = ((e.getAttribute('aria-label') || '') + ' ' + (e.getAttribute('placeholder') || '')).toLowerCase();"
                "  if (!s.includes('category')) return false;"
                "  return !s.includes('search facebook');"
                "}) || null;"
            )
            return found
        except Exception:
            return None

    def _type_combobox_text(self, el, text):
        if el is None:
            return False
        try:
            self.driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", el)
        except Exception:
            pass
        try:
            el.click()
        except Exception:
            self._click(el)
        try:
            el.send_keys(Keys.CONTROL, "a")
            el.send_keys(Keys.BACKSPACE)
        except Exception:
            pass
        try:
            if el.get_attribute("value"):
                try:
                    el.clear()
                except Exception:
                    pass
        except Exception:
            pass
        for ch in str(text):
            if self._stop_flag:
                return False
            try:
                el.send_keys(ch)
            except Exception:
                return False
            self._interruptible_sleep(0.03)
        try:
            return bool(str(el.get_attribute("value") or "").strip())
        except Exception:
            return True

    @staticmethod
    def _el_displayed(el):
        if el is None:
            return False
        fn = getattr(el, "is_displayed", None)
        if callable(fn):
            try:
                return bool(fn())
            except Exception:
                return False
        return True

    def _selected_category_values(self, cat_el):
        if not self.driver:
            return []
        try:
            vals = self.driver.execute_script(
                "const cat = arguments[0];"
                "let lbl = null;"
                "try { lbl = cat && cat.closest ? cat.closest('label') : null; } catch (e) { lbl = null; }"
                "if (lbl) {"
                "  const local = Array.from(lbl.querySelectorAll('[aria-label=\"Selected values\"] [role=\"listitem\"], [role=\"listitem\"]'))"
                "    .map(e => (e.innerText || '').trim()).filter(Boolean);"
                "  if (local.length) return local;"
                "}"
                "return Array.from(document.querySelectorAll('[aria-label=\"Selected values\"] [role=\"listitem\"]'))"
                "  .map(e => (e.innerText || '').trim()).filter(Boolean);",
                cat_el,
            )
            if isinstance(vals, list):
                return [str(v).strip() for v in vals if str(v or "").strip()]
        except Exception:
            pass
        if not self.driver:
            return []
        try:
            vals = self.driver.execute_script(
                "return Array.from(document.querySelectorAll('[aria-label=\"Selected values\"] [role=\"listitem\"]')).map(e => (e.innerText || '').trim()).filter(Boolean);"
            )
            if isinstance(vals, list):
                return [str(v).strip() for v in vals if str(v or "").strip()]
        except Exception:
            pass
        return []

    def _category_is_selected(self, cat_el, category):
        want = str(category or "").strip().casefold()
        if not want:
            return False
        vals = self._selected_category_values(cat_el)
        for v in vals:
            c = v.casefold()
            if c == want or c.startswith(want) or (len(want) >= 3 and want in c):
                return True
        return False

    def _poll_category_selected(self, cat_el, category, timeout=4.0):
        deadline = time.time() + max(0.2, float(timeout or 4.0))
        current = cat_el
        while time.time() < deadline and not self._stop_flag:
            if self._category_is_selected(current, category):
                return True
            self._interruptible_sleep(0.25)
        return self._category_is_selected(current, category)

    def _visible_category_options(self):
        opts = []
        seen = set()
        for sel in ("//*[@role='option']", "//div[@role='listbox']//li"):
            try:
                found = self.driver.find_elements(By.XPATH, sel) or []
            except Exception:
                found = []
            for opt in found:
                key = getattr(opt, "id", None) or id(opt)
                if key in seen or not self._el_displayed(opt):
                    continue
                try:
                    txt = str(opt.text or "").strip()
                except Exception:
                    continue
                first_line = (txt.splitlines() or [""])[0].strip()
                if not first_line or len(first_line) > 90:
                    continue
                seen.add(key)
                opts.append((opt, first_line))
            if opts:
                break
        return opts

    def _score_category_option(self, first_line, target):
        s = str(first_line or "").strip().casefold()
        if not s:
            return 0
        if s == target:
            return 4
        if s.startswith(target):
            return 3
        if target in s:
            return 2
        if len(s) >= 3 and s in target:
            return 1
        return 0

    def _real_click_option(self, opt):
        candidates = []
        try:
            inner = opt.find_elements(
                By.XPATH,
                ".//div[@aria-describedby or @role='button' or contains(@class,'x1i10hfl')]",
            ) or []
            candidates.extend(inner[:1])
        except Exception:
            pass
        candidates.append(opt)
        for el in candidates:
            try:
                el.click()
                return True
            except Exception:
                continue
        return self._click(opt)

    def _click_popular_category_chip(self, category):
        target = category.strip().casefold()
        xp = (
            "//div[@role='button'][@aria-pressed]"
        )
        try:
            chips = self.driver.find_elements(By.XPATH, xp) or []
        except Exception:
            chips = []
        for chip in chips:
            if not self._el_displayed(chip):
                continue
            try:
                txt = str(chip.text or "").strip().casefold()
                pressed = chip.get_attribute("aria-pressed") == "true"
            except Exception:
                continue
            if not pressed and txt == target:
                try:
                    chip.click()
                except Exception:
                    self._click(chip)
                return True
        return False

    def _fill_category(self, category):
        category = str(category or "").strip()
        if not category:
            raise PageCreateError("No page category configured.")
        cat_el = self._find_category_input(timeout=10)
        if cat_el is None:
            raise PageCreateError("Category input not found (category combobox not found).")

        if self._category_is_selected(cat_el, category):
            return True

        self._type_combobox_text(cat_el, category)
        self._interruptible_sleep(1.2)

        target = category.casefold()
        options = self._visible_category_options()
        if not options:
            for _ in range(12):
                if self._stop_flag:
                    break
                self._interruptible_sleep(0.25)
                options = self._visible_category_options()
                if options:
                    break

        best = None
        best_score = 0
        for opt, first_line in options:
            score = self._score_category_option(first_line, target)
            if score > best_score:
                best_score = score
                best = opt

        if best is not None and best_score >= 1:
            if self._real_click_option(best):
                if self._poll_category_selected(cat_el, category, timeout=4.0):
                    return True

        if not self._stop_flag:
            fresh_cat = self._find_category_input(timeout=2) or cat_el
            try:
                cur_val = str(fresh_cat.get_attribute("value") or "").strip()
            except Exception:
                cur_val = ""
            if cur_val.casefold() != target:
                if not self._type_combobox_text(fresh_cat, category):
                    fresh_cat = cat_el
                self._interruptible_sleep(1.5)
            try:
                fresh_cat.click()
            except Exception:
                pass
            try:
                fresh_cat.send_keys(Keys.ARROW_DOWN)
                self._interruptible_sleep(0.3)
                fresh_cat.send_keys(Keys.ENTER)
            except Exception:
                try:
                    fresh_cat.send_keys(Keys.ENTER)
                except Exception:
                    pass
            if self._poll_category_selected(cat_el, category, timeout=4.0):
                return True

        if not self._stop_flag and self._click_popular_category_chip(category):
            if self._poll_category_selected(cat_el, category, timeout=3.0):
                return True

        if self._category_is_selected(cat_el, category):
            return True
        raise PageCreateError(f"Category '{category}' could not be selected from suggestions.")

    def _fill_bio(self, bio):
        bio = str(bio or "").strip()
        if not bio:
            return False
        try:
            bio_el = self._first(BIO_INPUT_SELECTORS, timeout=2, clickable=True)
            opened_dialog = False
            if bio_el is None:
                btn = self._first_clickable(BIO_BUTTON_SELECTORS, timeout=2)
                if btn is not None and self._click(btn):
                    opened_dialog = True
                    self._interruptible_sleep(1.2)
                    bio_el = self._first(BIO_DIALOG_INPUT_SELECTORS + BIO_INPUT_SELECTORS, timeout=3, clickable=True)
            if bio_el is None:
                return False
            self._fill_input(bio_el, bio)
            if opened_dialog:
                save_btn = self._first_clickable(SAVE_DIALOG_BUTTON_SELECTORS, timeout=3)
                if save_btn is not None and self._click(save_btn):
                    self._interruptible_sleep(1)
            return True
        except Exception:
            return False

    def _fill_bio_after_create(self, bio, page_id=""):
        bio = str(bio or "").strip()
        if not bio or not self.driver or self._stop_flag:
            return False
        if self._fill_bio(bio):
            self._emit_progress("Bio filled")
            return True
        if page_id and not self._stop_flag:
            pid = str(page_id)
            url = f"https://www.facebook.com/{pid}/" if pid.isdigit() else pid
            if url.startswith("http"):
                try:
                    if self._safe_get(url, retries=0, wait_after=3):
                        self._interruptible_sleep(1.5)
                        if self._fill_bio(bio):
                            self._emit_progress("Bio filled")
                            return True
                except Exception:
                    pass
        self._emit_progress("Bio skipped (bio editor not available on page)")
        return False

    def _click_create(self):
        btn = self._first_clickable(CREATE_BUTTON_SELECTORS, timeout=8)
        if btn is None:
            raise PageCreateError("Create Page button not found or still disabled.")
        if not self._click(btn):
            raise PageCreateError("Failed to click Create Page button.")
        return True

    def _clean_id_candidate(self, value):
        s = re.sub(r"\D", "", str(value or ""))
        if len(s) < 5:
            return ""
        if s in self._self_ids:
            return ""
        return s

    def _id_from_url(self, url):
        url = str(url or "")
        if not url:
            return ""
        pid = self._clean_id_candidate(extract_pid_from_url(url))
        if pid:
            return pid
        for pattern in (
            r"[?&](?:id|page_id|pid|profile_id)=(\d{5,})",
            r"/pages/(?:[^/?#]+/)?(\d{5,})(?:[/?#]|$)",
            r"facebook\.com/(\d{5,})(?:[/?#]|$)",
        ):
            m = re.search(pattern, url, re.I)
            if m:
                pid = self._clean_id_candidate(m.group(1))
                if pid:
                    return pid
        return ""

    def _id_from_source(self, page_name=""):
        if not self.driver:
            return ""
        try:
            src = self.driver.page_source or ""
        except Exception:
            src = ""
        if not src:
            return ""

        if page_name:
            for m in re.finditer(re.escape(page_name), src, re.I):
                window = src[max(0, m.start() - 400):m.end() + 400]
                for pat in _PAGE_SOURCE_ID_PATTERNS:
                    pm = pat.search(window)
                    if pm:
                        pid = self._clean_id_candidate(pm.group(1))
                        if pid:
                            return pid
                for nm in re.finditer(r'"(?:id|pageID|page_id)"\s*:\s*"?(\d{5,})"?', window):
                    pid = self._clean_id_candidate(nm.group(1))
                    if pid:
                        return pid

        for pat in _PAGE_SOURCE_ID_PATTERNS:
            for pm in pat.finditer(src):
                pid = self._clean_id_candidate(pm.group(1))
                if pid:
                    return pid
        return ""

    def _extract_current_page_id(self, page_name=""):
        if not self.driver:
            return ""
        try:
            url = str(getattr(self.driver, "current_url", "") or "")
        except Exception:
            url = ""
        url_pid = self._id_from_url(url)
        on_create_form = "pages/create" in url.lower()
        if url_pid and not on_create_form:
            return url_pid
        if page_name:
            try:
                src = self.driver.page_source or ""
            except Exception:
                src = ""
            for m in re.finditer(re.escape(page_name), src, re.I):
                window = src[max(0, m.start() - 400):m.end() + 400]
                for pat in _PAGE_SOURCE_ID_PATTERNS:
                    pm = pat.search(window)
                    if pm:
                        pid = self._clean_id_candidate(pm.group(1))
                        if pid:
                            return pid
                for nm in re.finditer(r'"(?:id|pageID|page_id)"\s*:\s*"?(\d{5,})"?', window):
                    pid = self._clean_id_candidate(nm.group(1))
                    if pid:
                        return pid
        if not on_create_form:
            return self._id_from_source("")
        return ""

    def _advance_wizard_best_effort(self, max_steps=3):
        found = ""
        for _ in range(max(0, int(max_steps))):
            if self._stop_flag:
                break
            found = self._extract_current_page_id()
            if found:
                return found
            btn = self._first_clickable(WIZARD_ADVANCE_SELECTORS, timeout=1)
            if btn is None or not self._click(btn):
                break
            self._interruptible_sleep(1.5)
        return found or self._extract_current_page_id()

    def _find_page_id_by_name(self, page_name):
        if not self.driver or self._stop_flag or not page_name:
            return ""
        try:
            self._safe_get(YOUR_PAGES_URL, retries=0, wait_after=2)
        except Exception:
            return ""
        target = page_name.casefold()
        for a in self._collect_elements([(By.XPATH, "//a[@href]")]):
            try:
                txt = str(a.text or "").strip()
                href = str(a.get_attribute("href") or "")
            except Exception:
                continue
            if not txt or len(txt) > 140 or target not in txt.casefold():
                continue
            pid = self._id_from_url(href)
            if pid:
                return pid
        return ""

    def _check_create_errors(self):
        try:
            src = (self.driver.page_source or "").lower()
        except Exception:
            return
        for marker, message in CREATE_ERROR_MARKERS:
            if marker in src and message:
                raise PageCreateError(message)

    def _await_created_page(self, page_name, timeout=25):
        deadline = time.time() + max(1, int(timeout))
        while time.time() < deadline and not self._stop_flag:
            pid = self._extract_current_page_id(page_name)
            if pid:
                return pid
            self._check_create_errors()
            try:
                url = str(getattr(self.driver, "current_url", "") or "").lower()
            except Exception:
                url = ""
            if "/login" in url or "checkpoint" in url:
                raise SessionError("Session expired during page creation.")
            self._interruptible_sleep(1)

        if self._stop_flag:
            return ""
        pid = self._advance_wizard_best_effort(max_steps=3)
        if pid:
            return pid
        return self._find_page_id_by_name(page_name)

    def _upload_images_best_effort(self, payload):
        profile_img = _resolve_image_file(
            payload.get("profile_image"), randomize=payload.get("profile_image_random", True)
        )
        cover_img = _resolve_image_file(
            payload.get("cover_image"), randomize=payload.get("cover_image_random", True)
        )
        if not self.driver or self._stop_flag or (not profile_img and not cover_img):
            return
        for kind, img_path, file_sels, btn_sels, delete_used in (
            ("profile", profile_img, PROFILE_IMAGE_FILE_SELECTORS, PROFILE_IMAGE_BUTTON_SELECTORS,
             bool(payload.get("profile_image_delete_used", False))),
            ("cover", cover_img, COVER_IMAGE_FILE_SELECTORS, COVER_IMAGE_BUTTON_SELECTORS,
             bool(payload.get("cover_image_delete_used", False))),
        ):
            if not img_path or self._stop_flag:
                continue
            uploaded = False
            try:
                inp = self._first(file_sels, timeout=2)
                if inp is None and btn_sels:
                    btn = self._first_clickable(btn_sels, timeout=2)
                    if btn is not None and self._click(btn):
                        self._interruptible_sleep(1)
                        inp = self._first(file_sels, timeout=3)
                if inp is not None:
                    inp.send_keys(img_path)
                    self._interruptible_sleep(2)
                    save_btn = self._first_clickable(SAVE_DIALOG_BUTTON_SELECTORS, timeout=2)
                    if save_btn is not None:
                        self._click(save_btn)
                        self._interruptible_sleep(1)
                    self._emit_progress(f"Uploaded {kind} image")
                    uploaded = True
            except Exception:
                self._emit_progress(f"Skipped {kind} image upload (not available on this screen)")
            if uploaded and delete_used:
                if _delete_used_image(img_path):
                    self._emit_progress(f"Deleted used {kind} image: {os.path.basename(img_path)}")

    def _create_single_page(self, payload):
        if self._stop_flag:
            raise PageCreateError("Stopped by user.")
        self._safe_get(CREATE_PAGE_URL, retries=1, wait_after=2)
        if self._stop_flag:
            return ""
        self._check_session()

        name_el = self._advance_intro_if_needed()
        if name_el is None:
            raise PageCreateError("Page name input not found.")
        self._fill_input(name_el, payload["page_name"])
        self._interruptible_sleep(0.5)

        self._fill_category(payload["category"])
        self._interruptible_sleep(0.5)

        try:
            self._click_create()
        except PageCreateError:
            if self._stop_flag:
                return ""
            self._fill_category(payload["category"])
            self._click_create()

        self._interruptible_sleep(3)
        if self._stop_flag:
            return ""
        return self._await_created_page(payload["page_name"], timeout=25)

    def _payload_config(self, base_cfg, seq):
        pcfg = dict(base_cfg)
        pcfg["_used_names"] = self._used_names
        pcfg["_name_counter"] = self._name_counters
        pcfg["_seq"] = seq
        return pcfg

    def run(self):
        target_count = 1
        cfg = normalize_create_page_config(self.config)
        try:
            target_count = int(cfg["pages_per_account"])
            dry_run = bool(cfg.get("dry_run"))

            if self._stop_flag:
                self._emit_state("Stopped", "Stopped before start")
                return

            if dry_run:
                dry_done = 0
                for i in range(1, target_count + 1):
                    if self._stop_flag:
                        break
                    payload = build_page_payload(self.entry, self._payload_config(cfg, i))
                    rec = make_page_record(
                        payload, page_id="", status="Dry Run",
                        reason=f"Dry run {i}/{target_count} (no page created)",
                        page_no=str(i), cfg=cfg,
                    )
                    self.page_created.emit(dict(rec))
                    dry_done += 1
                    self._emit_state("Dry Run", f"{i}/{target_count}: {payload['page_name']} (dry run)")
                    self._interruptible_sleep(min(0.2, cfg.get("delay_min", 0.1)))
                if self._stop_flag:
                    self._emit_state("Stopped", f"Dry run stopped ({dry_done}/{target_count})")
                else:
                    self._emit_state("Dry Run", f"Dry run completed ({dry_done}/{target_count})")
                return

            self._emit_state("Running", "Opening browser and checking session...")
            try:
                opened = self._open_session()
            except SessionError as e:
                reason = str(e).splitlines()[0][:180] or "Invalid session"
                self.failed_reasons.append(reason)
                self._emit_state("Failed", reason)
                self.error.emit(reason)
                return
            except Exception as e:
                reason = str(e).splitlines()[0].replace("Message: ", "")[:180] if str(e) else type(e).__name__
                reason = f"Browser start error: {reason}"
                self.failed_reasons.append(reason)
                self._emit_state("Failed", reason)
                self.error.emit(reason)
                return

            if not opened or self._stop_flag:
                if self._stop_flag:
                    self._emit_state("Stopped", "Stopped during session setup")
                else:
                    self._emit_state("Failed", "Could not open browser session")
                return

            created_count = 0
            for i in range(1, target_count + 1):
                if self._stop_flag:
                    break
                if i > 1:
                    try:
                        self._check_session()
                    except SessionError as e:
                        reason = str(e).splitlines()[0][:180]
                        self.failed_reasons.append(reason)
                        self._emit_state("Failed", reason)
                        self.error.emit(reason)
                        break

                payload = build_page_payload(self.entry, self._payload_config(cfg, i))
                self._emit_state("Running", f"Creating page {i}/{target_count}: {payload['page_name']}")

                try:
                    page_id = self._create_single_page(payload)
                    if self._stop_flag and not page_id:
                        break
                    if not page_id:
                        page_id = self._extract_current_page_id(payload["page_name"]) or self._find_page_id_by_name(payload["page_name"])
                    if not page_id:
                        raise PageCreateError("Page ID could not be verified after creation.")

                    try:
                        self._fill_bio_after_create(payload.get("bio") or "", page_id=str(page_id))
                    except Exception:
                        pass
                    try:
                        self._upload_images_best_effort(payload)
                    except Exception:
                        pass
                    rec = make_page_record(
                        payload, page_id=str(page_id), status="Live",
                        reason="", page_no=str(i), cfg=cfg,
                    )
                    if self._account_index is not None:
                        rec["account_index"] = self._account_index
                    if self._cat_name:
                        rec["cat_name"] = self._cat_name
                    self.created_pages.append(rec)
                    created_count += 1
                    self.page_created.emit(dict(rec))
                    self._emit_state("Live", f"Created {created_count}/{target_count}: {payload['page_name']}")
                except SessionError as e:
                    reason = str(e).splitlines()[0][:180] or "Session error"
                    self.failed_reasons.append(reason)
                    self._emit_state("Failed", reason)
                    self.error.emit(reason)
                    break
                except Exception as e:
                    raw = str(e) if e else type(e).__name__
                    reason = raw.splitlines()[0].replace("Message: ", "").strip()[:180] or type(e).__name__
                    self.failed_reasons.append(reason)
                    self.error.emit(reason)
                    self._emit_state("Failed", reason)

                if i < target_count and not self._stop_flag:
                    delay = random.uniform(cfg["delay_min"], cfg["delay_max"]) if cfg["delay_max"] > cfg["delay_min"] else cfg["delay_min"]
                    self._interruptible_sleep(delay)

            if self._stop_flag:
                self._emit_state("Stopped", f"Stopped ({created_count}/{target_count} created)")
            elif created_count > 0 and (created_count == target_count or not self.failed_reasons):
                self._emit_state("Completed", f"Created {created_count}/{target_count} page(s)")
            elif created_count > 0:
                self._emit_state("Completed", f"Created {created_count}/{target_count} page(s), some failed")
            elif self.failed_reasons:
                self._emit_state("Failed", self.failed_reasons[-1])
        except Exception as e:
            if not self._stop_flag:
                reason = str(e).splitlines()[0][:180] if str(e) else type(e).__name__
                self.failed_reasons.append(reason)
                self.error.emit(reason)
                self._emit_state("Failed", reason)
        finally:
            self._quit_driver()
            self.finished.emit()


class AutoCreatePageDialog(QDialog):
    def __init__(self, parent=None, config=None, **kwargs):
        super().__init__(parent)
        merged_input = {}
        if isinstance(config, dict):
            merged_input.update(config)
        for k, v in kwargs.items():
            if v is not None:
                merged_input[k] = v
        cfg = normalize_create_page_config(merged_input)
        self.config = dict(cfg)

        self.setWindowTitle("Auto Create Page Settings")
        self.resize(1200, 600)
        self.setMinimumSize(860, 600)
        self.setStyleSheet("QGroupBox { padding: 6px 10px 8px; margin-top: 12px; }")
        layout = QVBoxLayout(self)
        layout.setSpacing(8)
        layout.setContentsMargins(8, 8, 8, 8)

        exec_grp = QGroupBox("Execution, Count & Delay")
        exec_grid = QGridLayout(exec_grp)
        exec_grid.addWidget(QLabel("Pages per account:"), 0, 0)
        self._pages_spin = QSpinBox()
        self._pages_spin.setRange(1, 50)
        self._pages_spin.setValue(int(cfg["pages_per_account"]))
        self._pages_spin.setFixedWidth(80)
        exec_grid.addWidget(self._pages_spin, 0, 1)

        exec_grid.addWidget(QLabel("Delay min (s):"), 0, 2)
        self._delay_min_spin = QSpinBox()
        self._delay_min_spin.setRange(0, 3600)
        self._delay_min_spin.setValue(int(cfg["delay_min"]))
        self._delay_min_spin.setFixedWidth(80)
        exec_grid.addWidget(self._delay_min_spin, 0, 3)

        exec_grid.addWidget(QLabel("Delay max (s):"), 0, 4)
        self._delay_max_spin = QSpinBox()
        self._delay_max_spin.setRange(0, 3600)
        self._delay_max_spin.setValue(int(cfg["delay_max"]))
        self._delay_max_spin.setFixedWidth(80)
        exec_grid.addWidget(self._delay_max_spin, 0, 5)

        self._dry_run_cb = QCheckBox("Dry run (simulate only, no browser / no real page)")
        self._dry_run_cb.setChecked(bool(cfg["dry_run"]))
        exec_grid.addWidget(self._dry_run_cb, 1, 0, 1, 3)
        exec_grid.setColumnStretch(6, 1)
        layout.addWidget(exec_grp)

        meta_grp = QGroupBox("Page Name, Category, Bio & Images")
        meta_layout = QVBoxLayout(meta_grp)
        meta_layout.setSpacing(8)

        cat_row = QHBoxLayout()
        cat_row.addWidget(QLabel("Page category:"))
        self._category_combo = QComboBox()
        self._category_combo.setEditable(True)
        cats = list(DEFAULT_PAGE_CATEGORIES)
        for c in cfg["category_list"] + ([cfg["page_category"]] if cfg["page_category"] else []):
            if c and c not in cats:
                cats.append(c)
        self._category_combo.addItems(cats)
        self._category_combo.setCurrentText(cfg["page_category"])
        self._category_combo.setMinimumWidth(240)
        cat_row.addWidget(self._category_combo)
        cat_row.addStretch()
        meta_layout.addLayout(cat_row)

        cat_list_row = QHBoxLayout()
        cat_list_row.addWidget(QLabel("Category list:"))
        self._category_list_edit = QLineEdit(", ".join(cfg["category_list"]))
        self._category_list_edit.setPlaceholderText("Comma-separated categories, e.g. Digital Creator, Gaming Video Creator, Entertainment")
        cat_list_row.addWidget(self._category_list_edit)
        meta_layout.addLayout(cat_list_row)

        names_row = QHBoxLayout()
        names_lbl = QLabel("Names list:")
        self._names_edit = QPlainTextEdit("\n".join(cfg["names_list"]))
        self._names_edit.setPlaceholderText("Names to choose from, one per line (picked randomly)")
        self._names_edit.setFixedHeight(78)
        names_row.addWidget(names_lbl)
        names_row.addWidget(self._names_edit, 1)
        meta_layout.addLayout(names_row)

        bio_row = QHBoxLayout()
        bio_row.addWidget(QLabel("Bio:"))
        self._bio_edit = QLineEdit(cfg["bio"])
        self._bio_edit.setPlaceholderText("Optional short Bio / About text...")
        bio_row.addWidget(self._bio_edit)
        meta_layout.addLayout(bio_row)

        prof_row = QHBoxLayout()
        prof_row.addWidget(QLabel("Profile image folder:"))
        self._profile_image_edit = QLineEdit(cfg["profile_image"])
        self._profile_image_edit.setPlaceholderText("Folder with profile images...")
        prof_row.addWidget(self._profile_image_edit)
        prof_browse = QPushButton("Browse...")
        prof_browse.clicked.connect(self._browse_profile_image)
        prof_row.addWidget(prof_browse)
        self._profile_random_cb = QCheckBox("Random")
        self._profile_random_cb.setChecked(bool(cfg.get("profile_image_random", True)))
        self._profile_random_cb.setToolTip(
            "Pick a random profile image from the folder (unchecked = first file in name order)"
        )
        prof_row.addWidget(self._profile_random_cb)
        self._profile_delete_cb = QCheckBox("Delete used image")
        self._profile_delete_cb.setChecked(bool(cfg.get("profile_image_delete_used", False)))
        self._profile_delete_cb.setToolTip(
            "Delete the used profile image from the folder after a successful upload"
        )
        prof_row.addWidget(self._profile_delete_cb)
        meta_layout.addLayout(prof_row)

        cover_row = QHBoxLayout()
        cover_row.addWidget(QLabel("Cover image folder:"))
        self._cover_image_edit = QLineEdit(cfg["cover_image"])
        self._cover_image_edit.setPlaceholderText("Folder with cover images...")
        cover_row.addWidget(self._cover_image_edit)
        cover_browse = QPushButton("Browse...")
        cover_browse.clicked.connect(self._browse_cover_image)
        cover_row.addWidget(cover_browse)
        self._cover_random_cb = QCheckBox("Random")
        self._cover_random_cb.setChecked(bool(cfg.get("cover_image_random", True)))
        self._cover_random_cb.setToolTip(
            "Pick a random cover image from the folder (unchecked = first file in name order)"
        )
        cover_row.addWidget(self._cover_random_cb)
        self._cover_delete_cb = QCheckBox("Delete used image")
        self._cover_delete_cb.setChecked(bool(cfg.get("cover_image_delete_used", False)))
        self._cover_delete_cb.setToolTip(
            "Delete the used cover image from the folder after a successful upload"
        )
        cover_row.addWidget(self._cover_delete_cb)
        meta_layout.addLayout(cover_row)

        layout.addWidget(meta_grp)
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

    def _browse_profile_image(self):
        cur = self._profile_image_edit.text().strip()
        start = cur if os.path.isdir(cur) else (os.path.dirname(cur) if cur else "")
        folder = QFileDialog.getExistingDirectory(self, "Select profile images folder", start)
        if folder:
            self._profile_image_edit.setText(folder)

    def _browse_cover_image(self):
        cur = self._cover_image_edit.text().strip()
        start = cur if os.path.isdir(cur) else (os.path.dirname(cur) if cur else "")
        folder = QFileDialog.getExistingDirectory(self, "Select cover images folder", start)
        if folder:
            self._cover_image_edit.setText(folder)

    def get_config(self):
        d_min = self._delay_min_spin.value()
        d_max = max(d_min, self._delay_max_spin.value())
        page_cat = self._category_combo.currentText().strip()
        cfg = {
            "pages_per_account": self._pages_spin.value(),
            "max_pages": self._pages_spin.value(),
            "page_category": page_cat,
            "category": page_cat,
            "category_list": _to_str_list(self._category_list_edit.text(), split_comma=True),
            "names_list": _to_str_list(self._names_edit.toPlainText(), split_comma=False),
            "bio": self._bio_edit.text().strip(),
            "profile_image": self._profile_image_edit.text().strip(),
            "profile_image_random": self._profile_random_cb.isChecked(),
            "profile_image_delete_used": self._profile_delete_cb.isChecked(),
            "cover_image": self._cover_image_edit.text().strip(),
            "cover_image_random": self._cover_random_cb.isChecked(),
            "cover_image_delete_used": self._cover_delete_cb.isChecked(),
            "delay_min": d_min,
            "delay_max": d_max,
            "dry_run": self._dry_run_cb.isChecked(),
        }
        return normalize_create_page_config(cfg) | {
            "max_pages": cfg["pages_per_account"],
            "category": page_cat,
        }

    def load_config(self, cfg=None):
        merged = normalize_create_page_config(cfg or self.config)
        self._pages_spin.setValue(int(merged["pages_per_account"]))
        self._delay_min_spin.setValue(int(merged["delay_min"]))
        self._delay_max_spin.setValue(int(merged["delay_max"]))
        self._dry_run_cb.setChecked(bool(merged["dry_run"]))
        self._category_combo.setCurrentText(merged["page_category"])
        self._category_list_edit.setText(", ".join(merged["category_list"]))
        self._names_edit.setPlainText("\n".join(merged["names_list"]))
        self._bio_edit.setText(merged["bio"])
        self._profile_image_edit.setText(merged["profile_image"])
        self._profile_random_cb.setChecked(bool(merged.get("profile_image_random", True)))
        self._profile_delete_cb.setChecked(bool(merged.get("profile_image_delete_used", False)))
        self._cover_image_edit.setText(merged["cover_image"])
        self._cover_random_cb.setChecked(bool(merged.get("cover_image_random", True)))
        self._cover_delete_cb.setChecked(bool(merged.get("cover_image_delete_used", False)))

    def _on_save(self):
        d_min = self._delay_min_spin.value()
        d_max = self._delay_max_spin.value()
        if d_max < d_min:
            QMessageBox.warning(self, "Auto Create Page", "Delay max must be greater than or equal to delay min.")
            return
        self.config = self.get_config()
        self.pages_per_account = self.config["pages_per_account"]
        self.page_category = self.config["page_category"]
        self.delay_min = self.config["delay_min"]
        self.delay_max = self.config["delay_max"]
        self.dry_run = self.config["dry_run"]
        self.accept()
