import json
import os
import random
import re
import secrets
import struct
import tempfile
import time
import pyotp
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException, NoSuchElementException
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QGroupBox,
    QCheckBox, QPushButton, QLabel, QLineEdit, QMessageBox, QFileDialog, QLayout
)
from PySide6.QtCore import Qt, QObject, Signal, QMetaObject, Slot

from system.logic.browser import random_line, DEVICE_DIR, DRIVER_PATH, BASE_DIR
from system.logic.chrome_option import build_chrome_options, position_window
from system.logic import yandex_mail
from system.logic.enable_2fa import enable_2fa
from system.logic.ip_geo import get_ip_geo, apply_ip_geo_cdp, get_ip_geo_from_browser
from system.logic.get_page import inject_cookies
CONTACT_POINTS_URL = "https://accountscenter.facebook.com/youraccount/contact_points/?entrypoint=profile_page&is_from_dialog=true"
STATUS_TAG = "[SETUP]"


def _tag_status(msg):
    text = str(msg or "").strip()
    if not text:
        return ""
    if text.startswith("["):
        end = text.find("]")
        if 0 < end <= 16:
            text = text[end + 1:].strip()
    return f"{STATUS_TAG} {text}" if text else ""


def generate_yandex_email(username):
    username = (username or "").strip()
    if "@" in username:
        local, domain = username.split("@", 1)
    else:
        local, domain = username, "yandex.com"
    suffix = ''.join(secrets.choice('abcdefghijklmnopqrstuvwxyz0123456789') for _ in range(12))
    return f"{local}+{suffix}@{domain}"


def remove_pending_contacts(driver, emit_status, stop_flag, max_items=15):
    """Remove every contact that is still 'Pending confirmation'.

    The previous implementation scanned the listitem DOM only once, so after
    the first delete Facebook re-rendered the list and the remaining pending
    rows were never touched. Re-scan the DOM until nothing pending is left.
    """
    total = 0
    for _ in range(max(1, int(max_items or 15))):
        if stop_flag():
            break
        removed = _remove_pending_contacts_once(driver, emit_status, stop_flag)
        if not removed:
            break
        total += removed
        time.sleep(1)
    if total:
        emit_status(f"Removed {total} pending contact(s)")
    return total


def _remove_pending_contacts_once(driver, emit_status, stop_flag):
    emit_status("Removing old contacts...")

    items = driver.find_elements(By.XPATH, "//div[@role='listitem']")
    removed_here = False

    for item in items:
        if stop_flag():
            return 0

        if "Add new contact" in item.text:
            continue

        pending_spans = item.find_elements(By.XPATH, ".//span[text()='Pending confirmation']")

        if pending_spans:
            emit_status(f"Found pending item: {item.text[:50]}...")

            driver.execute_script("arguments[0].click();", item)
            time.sleep(2)

            delete_selectors = [
                "//div[text()='Delete email address']",
                "//span[text()='Delete email address']",
                "//div[@role='button']//div[contains(text(), 'Delete email')]",
                "//div[@role='button']//span[contains(text(), 'Delete email')]",
                "//div[text()='Delete number']",
                "//span[text()='Delete number']",
                "//div[@role='button']//div[contains(text(), 'Delete number')]",
                "//div[@role='button']//span[contains(text(), 'Delete number')]",
                "//div[normalize-space()='Delete number']",
            ]

            delete_found = _click_first_matching(driver, delete_selectors, timeout=4.0)

            if not delete_found:
                try:
                    more_btn = item.find_element(By.XPATH, ".//div[@role='button']")
                    driver.execute_script("arguments[0].click();", more_btn)
                    time.sleep(2)
                    delete_found = _click_first_matching(driver, delete_selectors, timeout=4.0)
                except Exception:
                    pass

            if delete_found:
                emit_status("Confirming deletion...")

                confirm_selectors = [
                    "//div[text()='Delete']",
                    "//span[text()='Delete']",
                    "//button[contains(text(), 'Delete')]",
                    "//div[@role='button' and text()='Delete']",
                    "//span[contains(text(), 'Delete')]",
                ]

                confirmed = _click_first_matching(driver, confirm_selectors, timeout=5.0, settle=1.0)
                if confirmed:
                    removed_here = True
                    emit_status("Email deleted successfully")
                else:
                    try:
                        cancel_btn = driver.find_element(By.XPATH, "//div[text()='Cancel']")
                        cancel_btn.click()
                        time.sleep(2)
                    except Exception:
                        pass

            try:
                close_btn = driver.find_element(By.XPATH, "//*[@aria-label='Close' or @aria-label='Back']")
                close_btn.click()
                time.sleep(2)
            except Exception:
                pass

    return 1 if removed_here else 0


def _close_open_dialogs(driver):
    try:
        close_btn = driver.find_element(By.XPATH, "//*[@aria-label='Close' or @aria-label='Back']")
        close_btn.click()
        time.sleep(1)
    except Exception:
        pass


def _click_first_matching(driver, selectors, timeout=4.0, poll=0.3, settle=2.0):
    """Scan every selector on each poll until one is clickable, then click it.

    Waiting the full WebDriverWait timeout for each selector one after the
    other made a 23-selector list block for 20-70s even when a match was
    already on screen, so scan all selectors on every poll instead.
    """
    deadline = time.time() + max(0.5, float(timeout))
    while True:
        for selector in selectors:
            try:
                elements = driver.find_elements(By.XPATH, selector)
            except Exception:
                continue
            for el in elements:
                try:
                    if not (el.is_displayed() and el.is_enabled()):
                        continue
                    driver.execute_script("arguments[0].click();", el)
                    time.sleep(settle)
                    return True
                except Exception:
                    continue
        if time.time() >= deadline:
            return False
        time.sleep(poll)


def _click_delete_option(driver, emit_status):
    delete_selectors = [
        "//div[text()='Delete email address']",
        "//span[text()='Delete email address']",
        "//div[@role='button']//div[contains(text(), 'Delete email')]",
        "//div[@role='button']//span[contains(text(), 'Delete email')]",
        "//div[contains(text(), 'Delete email')]",
        "//span[contains(text(), 'Delete email')]",
        "//div[text()='Remove email']",
        "//span[text()='Remove email']",
        "//div[text()='Delete number']",
        "//span[text()='Delete number']",
        "//div[@role='button']//div[contains(text(), 'Delete number')]",
        "//div[@role='button']//span[contains(text(), 'Delete number')]",
        "//div[normalize-space()='Delete number']",
        "//div[text()='Remove number']",
        "//span[text()='Remove number']",
        "//div[contains(text(), 'Xóa số')]",
        "//div[contains(text(), 'Xóa số')]",
        "//div[@role='menuitem']//div[contains(text(), 'Delete')]",
        "//div[@role='menuitem']//span[contains(text(), 'Delete')]",
        "//span[contains(text(), 'Delete number')]",
        "//div[contains(text(), 'Delete number')]",
        "//div[@role='button']//span[text()='Delete']",
        "//div[@role='button']//div[text()='Delete']",
    ]
    return _click_first_matching(driver, delete_selectors, timeout=4.0)


def _click_confirm_delete(driver, emit_status):
    confirm_selectors = [
        "//div[text()='Delete']",
        "//span[text()='Delete']",
        "//button[contains(text(), 'Delete')]",
        "//div[@role='button' and text()='Delete']",
        "//span[contains(text(), 'Delete')]",
        "//div[@role='button']//span[contains(text(), 'Delete')]",
    ]
    if _click_first_matching(driver, confirm_selectors, timeout=5.0, settle=1.0):
        return True
    return False


def remove_phone_number(driver, emit_status, stop_flag, target_phone):
    emit_status("Removing contact...")

    target = (target_phone or "").strip()
    if not target:
        emit_status("No contact to remove")
        return False

    if "@" in target:
        search_text = target
        emit_status(f"Looking for email {search_text}...")
    else:
        target_digits = re.sub(r'\D', '', target)
        if not target_digits:
            emit_status("No contact to remove")
            return False
        search_text = target_digits[-8:] if len(target_digits) > 8 else target_digits
        emit_status(f"Looking for phone ending in {search_text}...")

    _close_open_dialogs(driver)
    driver.get(CONTACT_POINTS_URL)
    time.sleep(5)

    if stop_flag():
        return False

    found = False

    try:
        target_span = WebDriverWait(driver, 10).until(
            EC.presence_of_element_located((By.XPATH, f"//span[contains(text(), '{search_text}')]"))
        )
        try:
            matched = target_span.find_element(By.XPATH, "ancestor::div[@role='presentation']")
        except Exception:
            matched = target_span.find_element(By.XPATH, "ancestor::div[@role='listitem']")
        emit_status("Found contact match, clicking...")
        driver.execute_script("arguments[0].click();", matched)
        time.sleep(3)

        if stop_flag():
            return False

        delete_found = _click_delete_option(driver, emit_status)

        if not delete_found:
            _close_open_dialogs(driver)
            try:
                listitem = matched.find_element(By.XPATH, "ancestor::div[@role='listitem']")
                driver.execute_script("arguments[0].click();", listitem)
                time.sleep(2)
                delete_found = _click_delete_option(driver, emit_status)
            except Exception:
                try:
                    more_btn = matched.find_element(By.XPATH, "ancestor::div[@role='listitem']//div[@role='button']")
                    driver.execute_script("arguments[0].click();", more_btn)
                    time.sleep(2)
                    delete_found = _click_delete_option(driver, emit_status)
                except Exception:
                    pass

        if delete_found:
            emit_status("Confirming deletion...")
            if _click_confirm_delete(driver, emit_status):
                emit_status("Contact removed successfully")
                found = True
        else:
            emit_status("Could not find delete option, closing...")

        _close_open_dialogs(driver)

    except TimeoutException:
        emit_status(f"Contact '{search_text}' not found on page")
        return False

    if not found:
        emit_status("Contact not found on contact points page")

    return found


def add_yandex_contact(driver, emit_status, stop_flag, yandex_user, yandex_pass, entry):
    emit_status("Adding Yandex email...")

    target_email = generate_yandex_email(yandex_user)
    emit_status(f"Using: {target_email}")

    add_email_btn = None
    try:
        add_email_btn = WebDriverWait(driver, 5).until(
            EC.element_to_be_clickable((By.XPATH, "//div[text()='Add new contact']"))
        )
    except TimeoutException:
        pass
    if not add_email_btn:
        try:
            add_email_btn = WebDriverWait(driver, 5).until(
                EC.element_to_be_clickable((By.XPATH, "//div[@role='button']//div[text()='Add new contact']"))
            )
        except TimeoutException:
            pass
    if not add_email_btn:
        try:
            add_email_btn = WebDriverWait(driver, 5).until(
                EC.element_to_be_clickable((By.XPATH, "//span[text()='Add new contact']"))
            )
        except TimeoutException:
            pass
    if not add_email_btn:
        raise Exception("Could not find 'Add new contact' button")
    add_email_btn.click()
    time.sleep(3)

    add_email_option = None
    try:
        add_email_option = WebDriverWait(driver, 5).until(
            EC.element_to_be_clickable((By.XPATH, "//div[normalize-space()='Add email']"))
        )
    except TimeoutException:
        pass
    if not add_email_option:
        try:
            add_email_option = WebDriverWait(driver, 5).until(
                EC.element_to_be_clickable((By.XPATH, "//div[@role='button']//div[normalize-space()='Add email']"))
            )
        except TimeoutException:
            pass
    if not add_email_option:
        try:
            add_email_option = WebDriverWait(driver, 5).until(
                EC.element_to_be_clickable((By.XPATH, "//span[text()='Add email']"))
            )
        except TimeoutException:
            pass
    if not add_email_option:
        raise Exception("Could not find 'Add email' option")
    add_email_option.click()
    time.sleep(2)

    email_input = WebDriverWait(driver, 10).until(
        EC.presence_of_element_located((By.XPATH, "//label[normalize-space()='Enter email']/preceding::input[1]"))
    )
    email_input.clear()
    email_input.send_keys(target_email)
    time.sleep(1)

    try:
        notify_checkbox = WebDriverWait(driver, 10).until(
            EC.element_to_be_clickable((By.XPATH, "//input[@type='checkbox' and @name='noform']"))
        )
        notify_checkbox.click()
        time.sleep(1)
    except TimeoutException:
        pass

    submit_btn = None
    try:
        submit_btn = WebDriverWait(driver, 5).until(
            EC.element_to_be_clickable((By.XPATH, "//span[normalize-space(text())='Next']"))
        )
    except TimeoutException:
        pass

    if not submit_btn:
        raise Exception("Could not find submit button after email entry")
    submit_btn.click()
    time.sleep(5)

    if stop_flag():
        return False

    emit_status("Getting Yandex code...")
    # Facebook can take several seconds to deliver the code, so poll the inbox
    # instead of doing a single one-shot IMAP search.
    code = yandex_mail.wait_for_code(
        yandex_user, yandex_pass, target_email,
        log=emit_status,
        since=int(time.time()) - 90,
        stop_flag=stop_flag,
        attempts=20, interval=4,
    )

    if not code:
        raise Exception("Could not get Yandex confirmation code")

    emit_status("Entering confirmation code...")
    code_input = WebDriverWait(driver, 10).until(
        EC.presence_of_element_located((By.XPATH, "//label[normalize-space()='Enter confirmation code']/preceding::input[1]"))
    )
    code_input.clear()
    code_input.send_keys(code)
    time.sleep(3)

    click_next_button(driver, emit_status)

    entry["Mail"] = target_email
    entry["Passwordmail"] = yandex_pass


def click_next_button(driver, emit_status):
    emit_status("Looking for Next button...")

    time.sleep(1)

    selectors = [
        (By.XPATH, "//span[normalize-space(text())='Next']")
    ]

    for by, selector in selectors:
        try:
            button = WebDriverWait(driver, 1).until(
                EC.element_to_be_clickable((by, selector))
            )
            if button:
                driver.execute_script("arguments[0].scrollIntoView(true);", button)
                time.sleep(0.5)
                try:
                    button.click()
                except Exception:
                    driver.execute_script("arguments[0].click();", button)
                emit_status("Next button clicked")
                time.sleep(3)
                return True
        except (TimeoutException, NoSuchElementException):
            continue

    try:
        elements = driver.find_elements(By.XPATH, "//*[contains(text(), 'Next')]")
        for elem in elements:
            if elem.is_displayed() and elem.is_enabled():
                try:
                    driver.execute_script("arguments[0].scrollIntoView(true);", elem)
                    time.sleep(0.5)
                    driver.execute_script("arguments[0].click();", elem)
                    emit_status("Next element clicked via fallback")
                    time.sleep(3)
                    return True
                except Exception:
                    continue
    except Exception:
        pass

    emit_status("Could not find Next button")
    return False


IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp")


def pick_random_image(folder):
    if not folder or not os.path.isdir(folder):
        return ""
    files = [os.path.join(folder, f) for f in os.listdir(folder)
             if f.lower().endswith(IMAGE_EXTENSIONS) and os.path.isfile(os.path.join(folder, f))]
    # Chrome's file input rejects relative paths ("path is not absolute"),
    # so always hand back a fully resolved path.
    return os.path.abspath(random.choice(files)) if files else ""


def _image_dimensions(path):
    """Best-effort (width, height) for PNG/JPEG; returns None when unknown."""
    try:
        with open(path, "rb") as fh:
            head = fh.read(32)
        if head[:8] == b"\x89PNG\r\n\x1a\n":
            w, h = struct.unpack(">II", head[16:24])
            return int(w), int(h)
        if head[:2] == b"\xff\xd8":
            with open(path, "rb") as fh:
                data = fh.read()
            i = 2
            while i < len(data) - 9:
                if data[i] != 0xFF:
                    i += 1
                    continue
                marker = data[i + 1]
                if marker in (0xC0, 0xC1, 0xC2):
                    h, w = struct.unpack(">HH", data[i + 5:i + 9])
                    return int(w), int(h)
                if marker in (0xD8, 0xD9) or 0xD0 <= marker <= 0xD7:
                    i += 2
                    continue
                seglen = struct.unpack(">H", data[i + 2:i + 4])[0]
                i += 2 + seglen
    except Exception:
        return None
    return None


def _looks_like_cover(path):
    """Reject strips / tiny images that Facebook answers with
    'Please Choose a Different Cover Photo'."""
    dims = _image_dimensions(path)
    if not dims:
        return True
    w, h = dims
    if w < 400 or h < 150:
        return False
    ratio = w / float(h or 1)
    return 0.12 <= ratio <= 8.0


def _cover_candidates(folder):
    """Shuffled absolute paths of usable cover images (prefers sane sizes)."""
    if not folder or not os.path.isdir(folder):
        return []
    files = [
        os.path.abspath(os.path.join(folder, f)) for f in os.listdir(folder)
        if f.lower().endswith(IMAGE_EXTENSIONS) and os.path.isfile(os.path.join(folder, f))
    ]
    good = [p for p in files if _looks_like_cover(p)]
    pool = good or files
    random.shuffle(pool)
    return pool


def _add_profile_picture_visible(driver):
    add_selectors = [
        "//*[@aria-label and contains(translate(@aria-label,'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),'add profile picture')]",
        "//*[@aria-label and contains(translate(@aria-label,'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),'add photo')]",
        "//div[@role='button'][.//span[contains(translate(normalize-space(.),'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),'add profile picture')]]",
        "//span[contains(translate(normalize-space(.),'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),'add profile picture')]",
    ]
    for sel in add_selectors:
        try:
            for el in driver.find_elements(By.XPATH, sel):
                try:
                    if el.is_displayed():
                        return True
                except Exception:
                    return True
        except Exception:
            pass
    try:
        text = (driver.execute_script(
            "return document.body ? document.body.innerText : ''") or "").lower()
        if "add profile picture" in text:
            return True
    except Exception:
        pass
    return False


def _profile_photo_visible(driver):
    img_xpaths = [
        "//div[@aria-label='Profile picture actions']//img",
        "//div[@aria-label='Profile picture actions']//image",
        "//div[@aria-label='Profile picture']//img",
        "//div[@aria-label='Profile picture']//image",
        "//*[@aria-label='Change profile picture']//img",
        "//*[@aria-label='Change profile picture']//image",
        "//a[contains(@href,'/photo')]//img",
        "//a[contains(@href,'/photo')]//image",
    ]
    for xpath in img_xpaths:
        try:
            els = driver.find_elements(By.XPATH, xpath)
        except Exception:
            els = []
        for el in els:
            try:
                src = el.get_attribute("src") or el.get_attribute("xlink:href") or el.get_attribute("href") or ""
            except Exception:
                src = ""
            if not src:
                try:
                    src = driver.execute_script(
                        "return getComputedStyle(arguments[0]).backgroundImage || ''", el
                    )
                except Exception:
                    src = ""
            src = (src or "").strip().lower()
            if "url(" in src:
                src = src.split("url(", 1)[1].split(")", 1)[0].strip().strip('"').strip("'")
            if not src:
                continue
            if "scontent" in src and "rsrc.php" not in src:
                return True
    return False


def profile_picture_present(driver, timeout=15, stop_flag=None):
    """Return True if the profile already has a picture (so upload is skipped).

    Polls until the profile header renders:
      - an "Add profile picture" control -> no picture yet (return False)
      - a real fbcdn avatar photo        -> picture exists (return True)
    """
    deadline = time.time() + max(3, timeout)
    while time.time() < deadline:
        if stop_flag is not None and stop_flag():
            return False
        if _add_profile_picture_visible(driver):
            return False
        if _profile_photo_visible(driver):
            return True
        time.sleep(0.5)
    return False


def upload_profile_photo(driver, emit_status, stop_flag, folder_path):
    emit_status("Opening profile page...")
    driver.get("https://www.facebook.com/me")
    time.sleep(5)

    if stop_flag():
        return False

    if profile_picture_present(driver, stop_flag=stop_flag):
        emit_status("Profile picture already set, skipping upload")
        return True

    emit_status("Picking profile image...")
    image_path = pick_random_image(folder_path)
    if not image_path:
        emit_status("No images found in selected folder")
        return False
    image_path = os.path.abspath(image_path)

    clicked_change = False

    avatar_xpaths = [
        "//div[@aria-label='Profile picture actions']",
        "//div[@aria-label='Profile picture']",
        "//div[contains(@aria-label,'profile picture')]",
        "//a[contains(@href,'/photo')][.//image or .//img][1]",
    ]
    for xpath in avatar_xpaths:
        if stop_flag():
            return False
        try:
            el = WebDriverWait(driver, 4).until(EC.element_to_be_clickable((By.XPATH, xpath)))
            driver.execute_script("arguments[0].click();", el)
            clicked_change = True
            break
        except TimeoutException:
            continue

    if stop_flag():
        return False
    time.sleep(3)

    if clicked_change:
        menu_xpaths = [
            "//div[@role='button'][.//span[normalize-space()='Choose profile picture']]",
            "//div[@role='button'][.//span[normalize-space()='Update profile picture']]",
            "//div[@role='menuitem'][.//span[normalize-space()='Choose profile picture']]",
            "//div[@role='menuitem'][.//span[normalize-space()='Update profile picture']]",
        ]
        for xpath in menu_xpaths:
            if stop_flag():
                return False
            try:
                btn = WebDriverWait(driver, 4).until(EC.element_to_be_clickable((By.XPATH, xpath)))
                driver.execute_script("arguments[0].click();", btn)
                break
            except TimeoutException:
                continue
        if stop_flag():
            return False
        time.sleep(2)

    if not clicked_change:
        emit_status("Could not find profile photo menu")
        return False

    if stop_flag():
        return False

    image_input_xpaths = [
        "//input[@type='file' and contains(@name, 'profile_pic')]",
        "//input[@type='file' and contains(@name, 'pic_source')]",
        "//input[@type='file' and @name='profile_pic_source']",
        "//div[@role='dialog']//input[@type='file' and contains(@accept, 'image')]",
        "//div[@role='dialog']//input[@type='file']",
    ]
    file_input = None
    for xpath in image_input_xpaths:
        if stop_flag():
            return False
        try:
            file_input = WebDriverWait(driver, 4).until(
                EC.presence_of_element_located((By.XPATH, xpath))
            )
            break
        except TimeoutException:
            continue

    if file_input is None:
        emit_status("Could not find file input for upload")
        return False

    if stop_flag():
        return False

    emit_status("Uploading image...")
    try:
        file_input.send_keys(image_path)
    except Exception as e:
        emit_status(f"Upload failed: {e}")
        return False

    time.sleep(8)

    save_selectors = [
        "//div[@role='button'][.//span[normalize-space()='Save']]",
        "//div[@role='dialog']//div[@role='button'][.//span[normalize-space()='Save']]",
        "//button[normalize-space()='Save']",
        "//span[normalize-space()='Save']",
        "//span[text()='Save Profile Picture']",
        "//span[normalize-space()='Save Profile Picture']",
        "//input[@value='Save Profile Picture']",
        "//span[text()='Use']",
        "//span[normalize-space()='Use']",
        "//div[@role='button']//span[text()='Use']",
        "//button[contains(text(), 'Save')]",
        "//div[@role='button']//span[contains(text(), 'Save')]",
    ]
    saved = False
    for sel in save_selectors:
        if stop_flag():
            return False
        try:
            btn = WebDriverWait(driver, 6).until(EC.element_to_be_clickable((By.XPATH, sel)))
            driver.execute_script("arguments[0].click();", btn)
            saved = True
            break
        except TimeoutException:
            continue

    if not saved:
        try:
            skip = WebDriverWait(driver, 5).until(
                EC.element_to_be_clickable((By.XPATH, "//span[contains(text(), 'Skip Crop')]"))
            )
            driver.execute_script("arguments[0].click();", skip)
            time.sleep(3)
            for sel in save_selectors:
                try:
                    btn = WebDriverWait(driver, 5).until(EC.element_to_be_clickable((By.XPATH, sel)))
                    driver.execute_script("arguments[0].click();", btn)
                    saved = True
                    break
                except TimeoutException:
                    continue
        except TimeoutException:
            pass

    if saved:
        try:
            os.remove(image_path)
            emit_status("Deleted uploaded image from folder")
        except OSError as e:
            emit_status(f"Could not delete image: {e}")

    emit_status("Profile picture uploaded" if saved else "Profile upload: confirm button not found")
    return saved


def _add_cover_photo_visible(driver):
    """True when the profile shows an 'Add cover photo' control (no cover yet)."""
    add_selectors = [
        "//*[@aria-label and contains(translate(@aria-label,'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),'add cover photo')]",
        "//div[@role='button'][.//span[contains(translate(normalize-space(.),'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),'add cover photo')]]",
        "//span[contains(translate(normalize-space(.),'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),'add cover photo')]",
    ]
    for sel in add_selectors:
        try:
            for el in driver.find_elements(By.XPATH, sel):
                try:
                    if el.is_displayed():
                        return True
                except Exception:
                    return True
        except Exception:
            pass
    try:
        text = (driver.execute_script(
            "return document.body ? document.body.innerText : ''") or "").lower()
        if "add cover photo" in text:
            return True
    except Exception:
        pass
    return False


def _cover_photo_visible(driver):
    """True when a real fbcdn cover image is rendered."""
    img_xpaths = [
        "//div[@aria-label='Cover photo actions']//img",
        "//div[@aria-label='Cover photo actions']//image",
        "//div[@aria-label='Cover photo']//img",
        "//div[@aria-label='Cover photo']//image",
        "//*[@aria-label='Edit cover photo']//img",
        "//div[@data-pagelet='ProfileCoverPhoto']//img",
    ]
    for xpath in img_xpaths:
        try:
            els = driver.find_elements(By.XPATH, xpath)
        except Exception:
            els = []
        for el in els:
            try:
                src = el.get_attribute("src") or el.get_attribute("xlink:href") or el.get_attribute("href") or ""
            except Exception:
                src = ""
            if not src:
                try:
                    src = driver.execute_script(
                        "return getComputedStyle(arguments[0]).backgroundImage || ''", el
                    )
                except Exception:
                    src = ""
            src = (src or "").strip().lower()
            if "url(" in src:
                src = src.split("url(", 1)[1].split(")", 1)[0].strip().strip('"').strip("'")
            if not src:
                continue
            if "scontent" in src and "rsrc.php" not in src:
                return True
    return False


def _cover_edit_visible(driver):
    """True when the profile already has a cover (an 'Edit cover photo' control)."""
    for xpath in (
        "//*[@aria-label='Edit cover photo']",
        "//*[contains(@aria-label,'edit cover photo')]",
        "//*[contains(translate(@aria-label,'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),'edit cover photo')]",
    ):
        for el in _find_elements_safe(driver, xpath):
            try:
                if el.is_displayed():
                    return True
            except Exception:
                return True
    try:
        text = (driver.execute_script(
            "return document.body ? document.body.innerText : ''") or "").lower()
        if "edit cover photo" in text:
            return True
    except Exception:
        pass
    return False


def cover_photo_present(driver, timeout=15, stop_flag=None):
    """Return True if the profile already has a cover photo (upload is skipped)."""
    deadline = time.time() + max(3, timeout)
    while time.time() < deadline:
        if stop_flag is not None and stop_flag():
            return False
        if _cover_edit_visible(driver):
            return True
        if _add_cover_photo_visible(driver):
            return False
        if _cover_photo_visible(driver):
            return True
        time.sleep(0.5)
    return False


def _find_elements_safe(driver, xpath):
    try:
        return driver.find_elements(By.XPATH, xpath) or []
    except Exception:
        return []


def _cover_rejected(driver):
    """True when Facebook showed the 'Please Choose a Different Cover Photo' dialog."""
    for xpath in (
        "//*[@aria-label='Please Choose a Different Cover Photo']",
        "//*[contains(text(), 'Please Choose a Different Cover Photo')]",
    ):
        for el in _find_elements_safe(driver, xpath):
            try:
                if el.is_displayed():
                    return True
            except Exception:
                return True
    try:
        body = (driver.execute_script("return document.body ? document.body.innerText : ''") or "")
        if "please choose a different cover photo" in body.lower():
            return True
    except Exception:
        pass
    return False


def _dismiss_cover_dialog(driver):
    """Close the cover-rejected (or cropper) dialog so another image can be tried."""
    for xpath in (
        "//*[@aria-label='Please Choose a Different Cover Photo']//div[@aria-label='Close']",
        "//div[@role='dialog']//div[@aria-label='Close']",
        "//div[@role='dialog']//*[@role='button' and (@aria-label='Close' or @aria-label='OK')]",
        "//*[@aria-label='Close']",
    ):
        for el in _find_elements_safe(driver, xpath):
            try:
                if el.is_displayed():
                    driver.execute_script("arguments[0].click();", el)
                    return True
            except Exception:
                continue
    return False


def _find_cover_file_input(driver):
    """Find the hidden <input type=file> that belongs to the cover photo control.

    Facebook renders it right before the 'Add cover photo' / 'Edit cover photo'
    element (aria-haspopup="menu"); 'preceding::' is a reverse axis so [1] is
    the closest input in document order.
    """
    xpaths = [
        "//*[contains(@aria-label,'cover photo')]/preceding::input[@type='file'][1]",
        "//*[contains(@aria-label,'cover photo')]/following::input[@type='file'][1]",
        "//input[@type='file' and contains(@name,'cover')]",
        "//div[@role='dialog']//input[@type='file' and contains(@accept,'image')]",
    ]
    for xpath in xpaths:
        for el in _find_elements_safe(driver, xpath):
            try:
                accept = (el.get_attribute("accept") or "").lower()
            except Exception:
                accept = ""
            if accept and "image" not in accept:
                continue
            return el
    return None


def _confirm_cover_upload(driver, emit_status, stop_flag):
    """Click Save/Done on the cover photo editor and wait for the editor to close."""
    save_selectors = [
        "//div[@role='dialog']//*[@aria-label='Save' and (@role='button' or @tabindex)]",
        "//div[@role='dialog']//div[@role='button'][.//span[normalize-space()='Save']]",
        "//*[@aria-label='Save changes' and (@role='button' or @tabindex)]",
        "//div[@role='button'][.//span[normalize-space()='Save']]",
        "//span[normalize-space()='Save changes']",
        "//div[@role='button'][.//span[normalize-space()='Save changes']]",
        "//button[normalize-space()='Save']",
        "//span[normalize-space()='Save']",
        "//span[normalize-space()='Done']",
        "//div[@role='button']//span[normalize-space()='Done']",
    ]
    for _ in range(3):
        if stop_flag():
            return False
        if not _click_first_matching(driver, save_selectors, timeout=4.0, settle=1.5):
            time.sleep(1.5)
            continue
        # The cover editor shows a "Your cover photo is public ... Save changes"
        # bar; wait for it to disappear before reporting success.
        for _ in range(8):
            time.sleep(0.5)
            try:
                body = (driver.execute_script(
                    "return document.body ? document.body.innerText : ''") or "").lower()
            except Exception:
                body = ""
            if "save changes" not in body:
                emit_status("Cover photo uploaded")
                return True
        emit_status("Cover editor still open; clicking Save again...")
    emit_status("Cover upload: could not confirm (Save button not found or editor stayed open)")
    return False


def upload_cover_photo(driver, emit_status, stop_flag, folder_path, snap=None):
    """Upload a random cover photo from folder_path to the profile.

    The image file is left in the folder (unlike upload_profile_photo, which
    deletes the file after a successful upload).
    """
    def _s(label):
        if callable(snap):
            try:
                snap(label)
            except Exception:
                pass

    emit_status("Opening profile page for cover upload...")
    driver.get("https://www.facebook.com/me")
    time.sleep(5)
    _s("cover_page_loaded")

    if stop_flag():
        return False

    if cover_photo_present(driver, stop_flag=stop_flag):
        emit_status("Cover photo already set, skipping upload")
        return True

    candidates = _cover_candidates(folder_path)
    if not candidates:
        emit_status("No cover images found in selected folder")
        return False
    emit_status(f"Found {len(candidates)} usable cover image(s) in folder")

    emit_status("Locating cover file input...")
    file_input = _find_cover_file_input(driver)
    _s("cover_file_input")

    if file_input is None:
        # 'Add cover photo' is a div with aria-haspopup="menu"; a JS click does
        # not open it. Use a real click, choose Upload photo, then look again
        # (the file input lives inside the dialog that opens).
        emit_status("Opening cover photo menu...")
        control = None
        for xpath in (
            "//div[@aria-label='Add cover photo']",
            "//div[@aria-label='Edit cover photo']",
            "//*[contains(@aria-label, 'cover photo')]",
        ):
            for el in _find_elements_safe(driver, xpath):
                try:
                    if el.is_displayed():
                        control = el
                        break
                except Exception:
                    continue
            if control is not None:
                break

        if control is not None:
            try:
                control.click()
            except Exception:
                try:
                    driver.execute_script("arguments[0].click();", control)
                except Exception:
                    pass
            _s("cover_menu_clicked")
            time.sleep(2)
            menu_xpaths = [
                "//div[@role='menuitem'][.//span[normalize-space()='Upload photo' or normalize-space()='Upload Photo' or normalize-space()='Add photo']]",
                "//div[@role='button'][.//span[normalize-space()='Upload photo' or normalize-space()='Upload Photo' or normalize-space()='Add photo']]",
                "//span[normalize-space()='Upload photo' or normalize-space()='Add photo']",
            ]
            _click_first_matching(driver, menu_xpaths, timeout=3.0, settle=1.0)
            _s("cover_upload_option")
            time.sleep(2)
            file_input = _find_cover_file_input(driver)
            _s("cover_file_input_after_menu")

    if file_input is None:
        emit_status("Could not find file input for cover upload")
        return False

    attempts = min(6, len(candidates))
    for idx, image_path in enumerate(candidates[:attempts], 1):
        if stop_flag():
            return False
        emit_status(f"Selected cover image {idx}/{attempts}: {os.path.basename(image_path)}")
        file_input = _find_cover_file_input(driver) or file_input
        emit_status("Uploading cover image...")
        try:
            file_input.send_keys(image_path)
        except Exception as e:
            emit_status(f"Cover upload failed: {e}")
            continue
        time.sleep(8)
        _s("cover_after_submit")
        if _cover_rejected(driver):
            emit_status("Facebook rejected this cover photo; trying another image...")
            _dismiss_cover_dialog(driver)
            time.sleep(2)
            _s("cover_after_reject")
            continue
        emit_status("Confirming cover upload...")
        if _confirm_cover_upload(driver, emit_status, stop_flag):
            return True
        break

    emit_status("Cover photo could not be uploaded")
    return False


class SetupInfoWorker(QObject):
    finished = Signal()
    error = Signal(str)
    progress = Signal(str, int)
    step_done = Signal(int)
    driver_ready = Signal(object)

    def __init__(self, entry, visual_row, enable_2fa, remove_old, remove_phone, add_yandex, yandex_user, yandex_pass, upload_profile=False, profile_folder="", upload_cover=False, cover_folder=""):
        super().__init__()
        self.entry = entry
        self._visual_row = visual_row
        self._do_enable_2fa = enable_2fa
        self._remove_old = remove_old
        self._remove_phone = remove_phone
        self._add_yandex = add_yandex
        self._yandex_user = yandex_user
        self._yandex_pass = yandex_pass
        self._upload_profile = upload_profile
        self._profile_folder = profile_folder
        self._upload_cover = upload_cover
        self._cover_folder = cover_folder
        self.driver = None
        self._stop_flag = False

    def _emit_status(self, msg):
        self.progress.emit(_tag_status(msg), self._visual_row)

    def stop(self):
        self._stop_flag = True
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
            profile_dir = tempfile.mkdtemp(prefix="fb_setup_")

            ua = self.entry.get("User-Agents", "").strip() or random_line(
                os.path.join(DEVICE_DIR, "chrome_user-agents.txt")
            )
            ip_geo = get_ip_geo()
            lang = (ip_geo or {}).get("locale") or random_line(os.path.join(DEVICE_DIR, "languages.txt"))
            timezone = (ip_geo or {}).get("timezone") or random_line(os.path.join(DEVICE_DIR, "timezones.txt"))

            options = build_chrome_options(
                user_data_dir=profile_dir,
                ua=ua,
                lang=lang,
                timezone=timezone,
            )

            service = Service(executable_path=DRIVER_PATH)
            self.driver = webdriver.Chrome(service=service, options=options)
            try:
                self.driver_ready.emit(self.driver)
            except Exception:
                pass
            try:
                self.driver.set_page_load_timeout(45)
            except Exception:
                pass
            apply_ip_geo_cdp(self.driver, ip_geo)
            wait = WebDriverWait(self.driver, 15)

            self._emit_status("Injecting cookies...")
            self.driver.get("https://facebook.com")
            time.sleep(2)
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

            if self._stop_flag:
                self.finished.emit()
                return

            self.driver.get("https://web.facebook.com/me")
            time.sleep(2)

            if self._stop_flag:
                self.finished.emit()
                return

            needs_contact = self._add_yandex or self._remove_old or self._remove_phone
            if needs_contact or self._do_enable_2fa:
                if needs_contact:
                    self._emit_status("Navigating to contact points...")
                    self.driver.get(CONTACT_POINTS_URL)
                    time.sleep(5)

                if self._stop_flag:
                    self.finished.emit()
                    return

                if self._add_yandex and self._yandex_user and self._yandex_pass:
                    self._add_yandex_contact()
                    self.step_done.emit(self._visual_row)

                if self._stop_flag:
                    self.finished.emit()
                    return

                if self._remove_old:
                    self._remove_pending_contacts()
                    self.step_done.emit(self._visual_row)

                if self._stop_flag:
                    self.finished.emit()
                    return

                if self._remove_phone:
                    self._remove_phone_number()
                    self.step_done.emit(self._visual_row)

                if self._stop_flag:
                    self.finished.emit()
                    return

                if self._do_enable_2fa:
                    ok = enable_2fa(self.driver, self._emit_status, lambda: self._stop_flag, self.entry)
                    if ok:
                        self._emit_status("2FA enabled")
                    else:
                        self._emit_status("2FA enable failed")
                    self.step_done.emit(self._visual_row)

                if self._stop_flag:
                    self.finished.emit()
                    return

            if self._upload_profile and self._profile_folder:
                try:
                    upload_profile_photo(self.driver, self._emit_status, lambda: self._stop_flag, self._profile_folder)
                except Exception as e:
                    self._emit_status(f"Error: {e}")
                self.step_done.emit(self._visual_row)

            if self._stop_flag:
                self.finished.emit()
                return

            if self._upload_cover and self._cover_folder:
                try:
                    upload_cover_photo(self.driver, self._emit_status, lambda: self._stop_flag, self._cover_folder)
                except Exception as e:
                    self._emit_status(f"Cover error: {e}")
                self.step_done.emit(self._visual_row)

            if self._stop_flag:
                self.finished.emit()
                return

            self._quit_driver()
            self._emit_status("Done")
            self.finished.emit()
        except Exception:
            if not self._stop_flag:
                import traceback
                self.error.emit(traceback.format_exc())
            self._quit_driver()
            self.finished.emit()

    def _remove_pending_contacts(self):
        remove_pending_contacts(self.driver, self._emit_status, lambda: self._stop_flag)
        old_contact = (self.entry.get("Phone", "") or "").strip()
        if old_contact:
            self._emit_status(f"Removing old contact {old_contact}...")
            if remove_phone_number(self.driver, self._emit_status, lambda: self._stop_flag, old_contact):
                self.entry["Phone"] = ""

    def _remove_phone_number(self):
        phone = self.entry.get("Phone", "")
        if phone:
            result = remove_phone_number(self.driver, self._emit_status, lambda: self._stop_flag, phone)
            if result:
                self.entry["Phone"] = ""
            return result
        else:
            self._emit_status("No phone number in entry to remove")
            return False

    def _add_yandex_contact(self):
        add_yandex_contact(self.driver, self._emit_status, lambda: self._stop_flag,
                          self._yandex_user, self._yandex_pass, self.entry)

    def _click_next_button(self):
        return click_next_button(self.driver, self._emit_status)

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


class SetupInfoDialog(QDialog):
    def __init__(self, parent=None, enable_2fa=False, remove_old=False, remove_phone=False, add_yandex=False, yandex_user="", yandex_pass="", upload_profile=False, profile_folder="", upload_cover=False, cover_folder=""):

        super().__init__(parent)
        self.setWindowTitle("Setup Info")
        self.resize(1200, 600)
        self.setStyleSheet("QGroupBox { padding: 6px 10px 8px; margin-top: 12px; }")
        layout = QVBoxLayout(self)
        layout.setSpacing(8)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)

        grp = QGroupBox("Account Options")
        grp_layout = QVBoxLayout(grp)
        grp_layout.setSpacing(8)

        self._enable_2fa_cb = QCheckBox("Enable 2FA")
        self._enable_2fa_cb.setChecked(enable_2fa)
        grp_layout.addWidget(self._enable_2fa_cb)

        self._remove_old_cb = QCheckBox("Remove Old Contact and pending Contact")
        self._remove_old_cb.setChecked(remove_old)
        grp_layout.addWidget(self._remove_old_cb)

        self._remove_phone_cb = QCheckBox("Remove Phone Number")
        self._remove_phone_cb.setChecked(remove_phone)
        grp_layout.addWidget(self._remove_phone_cb)

        self._add_yandex_cb = QCheckBox("Add Yandex Account")
        self._add_yandex_cb.setChecked(add_yandex)
        grp_layout.addWidget(self._add_yandex_cb)

        layout.addWidget(grp)

        yandex_grp = QGroupBox("Yandex Account")
        yandex_layout = QVBoxLayout(yandex_grp)
        yandex_layout.setSpacing(8)

        user_row = QHBoxLayout()
        user_row.addWidget(QLabel("Username:"))
        self._yandex_user_input = QLineEdit()
        self._yandex_user_input.setPlaceholderText("yandex email")
        self._yandex_user_input.setText(yandex_user)
        user_row.addWidget(self._yandex_user_input)
        yandex_layout.addLayout(user_row)

        pass_row = QHBoxLayout()
        pass_row.addWidget(QLabel("Password:"))
        self._yandex_pass_input = QLineEdit()
        self._yandex_pass_input.setEchoMode(QLineEdit.EchoMode.Password)
        self._yandex_pass_input.setPlaceholderText("yandex password")
        self._yandex_pass_input.setText(yandex_pass)
        pass_row.addWidget(self._yandex_pass_input)
        yandex_layout.addLayout(pass_row)

        layout.addWidget(yandex_grp)

        profile_grp = QGroupBox("Profile Picture")
        profile_layout = QVBoxLayout(profile_grp)
        profile_layout.setSpacing(8)

        profile_row = QHBoxLayout()
        self._upload_profile_cb = QCheckBox("Upload Profile Picture")
        self._upload_profile_cb.setChecked(upload_profile)
        self._upload_profile_cb.toggled.connect(self._on_upload_profile_toggled)
        profile_row.addWidget(self._upload_profile_cb)
        profile_row.addSpacing(10)
        profile_row.addWidget(QLabel("Profile Folder:"))
        self._profile_folder_input = QLineEdit(profile_folder)
        self._profile_folder_input.setPlaceholderText("Select folder with profile images...")
        self._profile_folder_input.setEnabled(upload_profile)
        self._profile_folder_input.setMinimumWidth(220)
        profile_row.addWidget(self._profile_folder_input)
        self._browse_profile_btn = QPushButton("Browse...")
        self._browse_profile_btn.setEnabled(upload_profile)
        self._browse_profile_btn.clicked.connect(
            lambda: self._on_browse_folder(self._profile_folder_input)
        )
        profile_row.addWidget(self._browse_profile_btn)
        profile_row.addStretch()
        profile_layout.addLayout(profile_row)

        layout.addWidget(profile_grp)

        cover_grp = QGroupBox("Cover Photo")
        cover_layout = QVBoxLayout(cover_grp)
        cover_layout.setSpacing(8)

        cover_row = QHBoxLayout()
        self._upload_cover_cb = QCheckBox("Upload Cover Photo")
        self._upload_cover_cb.setChecked(upload_cover)
        self._upload_cover_cb.toggled.connect(self._on_upload_cover_toggled)
        cover_row.addWidget(self._upload_cover_cb)
        cover_row.addSpacing(10)
        cover_row.addWidget(QLabel("Cover Folder:"))
        self._cover_folder_input = QLineEdit(cover_folder)
        self._cover_folder_input.setPlaceholderText("Select folder with cover images...")
        self._cover_folder_input.setEnabled(upload_cover)
        self._cover_folder_input.setMinimumWidth(220)
        cover_row.addWidget(self._cover_folder_input)
        self._browse_cover_btn = QPushButton("Browse...")
        self._browse_cover_btn.setEnabled(upload_cover)
        self._browse_cover_btn.clicked.connect(
            lambda: self._on_browse_folder(self._cover_folder_input)
        )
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

    def _on_upload_profile_toggled(self, checked):
        self._profile_folder_input.setEnabled(checked)
        self._browse_profile_btn.setEnabled(checked)

    def _on_upload_cover_toggled(self, checked):
        self._cover_folder_input.setEnabled(checked)
        self._browse_cover_btn.setEnabled(checked)

    def _on_browse_folder(self, input_widget):
        folder = QFileDialog.getExistingDirectory(
            self, "Select Profile Images Folder", input_widget.text()
        )
        if folder:
            input_widget.setText(folder)

    def _on_save(self):
        self.enable_2fa = self._enable_2fa_cb.isChecked()
        self.remove_old = self._remove_old_cb.isChecked()
        self.remove_phone = self._remove_phone_cb.isChecked()
        self.add_yandex = self._add_yandex_cb.isChecked()
        self.yandex_username = self._yandex_user_input.text().strip()
        self.yandex_password = self._yandex_pass_input.text().strip()
        self.upload_profile = self._upload_profile_cb.isChecked()
        self.profile_folder = self._profile_folder_input.text().strip()
        self.upload_cover = self._upload_cover_cb.isChecked()
        self.cover_folder = self._cover_folder_input.text().strip()
        self.accept()