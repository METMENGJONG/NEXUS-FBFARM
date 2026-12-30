"""Batch Run: run several tasks for an account in ONE persistent Chrome session.

The worker opens a single desktop Chrome (cookies injected, geo, UA, window
positioned) and then executes the selected steps in order against that same
``driver``. ``UNLOCK 282`` and ``CREATE ACCOUNT`` are mobile ``--app`` flows that
must launch their own Chrome, so they are delegated to their existing workers;
every other step reuses the existing worker methods / helper functions with the
shared driver (no browser.close() / driver.quit() between tasks).

Chrome is closed only when all steps for the account are done, on Stop, or when
the error policy says "Stop account".
"""
import os
import random
import shutil
import tempfile
import time

from PySide6.QtCore import QObject, Signal, Slot
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By

from system.logic.browser import DRIVER_PATH, DEVICE_DIR, random_line
from system.logic.chrome_option import build_chrome_options, position_window
from system.logic.get_page import inject_cookies
from system.logic.ip_geo import apply_ip_geo_cdp, get_ip_geo

STATUS_TAG = "[BATCH]"

TASK_ORDER = ("verify", "setup", "login", "unlock", "create_acc", "active", "post_reel", "create_page")
TASK_LABELS = {
    "verify": "VERIFY NOVERY",
    "setup": "SETUP INFO",
    "login": "AUTO LOGIN",
    "unlock": "UNLOCK 282",
    "create_acc": "CREATE ACCOUNT",
    "active": "ACTIVE ACCOUNT",
    "post_reel": "POST REEL",
    "create_page": "CREATE PAGE",
}
ON_ERROR_VALUES = ("skip", "retry", "stop")
OWN_SESSION_STEPS = ("unlock", "create_acc")
STORE_STATUS_STATES = ("Live", "Die", "Verify Fail", "Novery Account", "Still 282",
                       "Photo Upload Needed", "Session Expired", "No Cookie", "Stopped", "Error")


def _tag_status(msg):
    text = str(msg or "").strip()
    if not text:
        return ""
    if text.startswith("["):
        end = text.find("]")
        if 0 < end <= 16:
            text = text[end + 1:].strip()
    return f"{STATUS_TAG} {text}" if text else ""


class BatchStepError(Exception):
    pass


class BatchRunWorker(QObject):
    finished = Signal()
    error = Signal(str)
    progress = Signal(str, int)
    status_updated = Signal(object, str, str)
    result = Signal(object)
    driver_ready = Signal(object)

    def __init__(self, accounts=None, visual_rows=None, data_indices=None, steps=None,
                 on_error="skip", delay=3, reuse_settings=True, task_configs=None,
                 chrome_config=None, monitor_index=0, grid_index=0, cat_name=""):
        super().__init__()
        self._accounts = [a for a in (accounts or []) if isinstance(a, dict)]
        self.entry = self._accounts[0] if self._accounts else {}
        self._visual_rows = [self._safe_int(v, i) for i, v in enumerate(visual_rows or [])]
        while len(self._visual_rows) < len(self._accounts):
            self._visual_rows.append(len(self._visual_rows))
        self.data_indices = [self._safe_int(v, i) for i, v in enumerate(data_indices or [])]
        while len(self.data_indices) < len(self._accounts):
            self.data_indices.append(len(self.data_indices))
        self._steps = [s for s in (steps or []) if s in TASK_ORDER]
        self._on_error = on_error if on_error in ON_ERROR_VALUES else "skip"
        try:
            self._delay = max(0.0, min(300.0, float(delay or 0)))
        except (TypeError, ValueError):
            self._delay = 0.0
        self._reuse = bool(reuse_settings)
        self._task_cfg = dict(task_configs or {})
        self._chrome_config = dict(chrome_config or {})
        self._monitor_index = self._safe_int(monitor_index, 0)
        self._grid_index = self._safe_int(grid_index, 0)
        self.cat_name = str(cat_name or "")

        self.driver = None
        self._profile_dir = None
        self._stop_flag = False
        self._step_worker = None
        self._visual_row = self._visual_rows[0] if self._visual_rows else 0
        self._data_idx = self.data_indices[0] if self.data_indices else 0

    @staticmethod
    def _safe_int(value, default=0):
        try:
            return int(value)
        except (TypeError, ValueError):
            return default

    # ------------------------------------------------------------------ control
    def stop(self):
        self._stop_flag = True
        worker = self._step_worker
        if worker is not None:
            try:
                worker._stop_flag = True
            except Exception:
                pass
        if self.driver is not None:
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
        if path:
            shutil.rmtree(path, ignore_errors=True)

    # ------------------------------------------------------------------- signals
    def _emit(self, msg):
        self.progress.emit(_tag_status(msg), self._safe_int(self._visual_row, 0))

    def _emit_state(self, state, detail=""):
        state = str(state or "").strip()
        detail = str(detail or "").strip()
        if not state:
            return
        text = f"{state} - {detail}" if detail else state
        self.progress.emit(_tag_status(text), self._safe_int(self._visual_row, 0))
        try:
            self.status_updated.emit(self._data_idx, state, detail)
        except Exception:
            pass

    # ------------------------------------------------------------- browser (one)
    def _open_browser(self):
        cookie_raw = str(self.entry.get("Cookie", "") or "").strip()
        if not cookie_raw:
            raise BatchStepError("No cookie data for this account.")
        self._emit("Opening browser (batch session)...")
        self._profile_dir = tempfile.mkdtemp(prefix="fb_batch_")
        ua = str(self.entry.get("User-Agents", "") or "").strip() or random_line(
            os.path.join(DEVICE_DIR, "chrome_user-agents.txt")
        )
        ip_geo = get_ip_geo()
        lang = (ip_geo or {}).get("locale") or random_line(os.path.join(DEVICE_DIR, "languages.txt"))
        tz = (ip_geo or {}).get("timezone") or random_line(os.path.join(DEVICE_DIR, "timezones.txt"))
        options = build_chrome_options(
            user_data_dir=self._profile_dir,
            ua=ua,
            lang=lang,
            timezone=tz,
            scale_factor=self._chrome_config.get("scale_factor", "0.7"),
        )
        service = Service(executable_path=DRIVER_PATH)
        self.driver = webdriver.Chrome(service=service, options=options)
        try:
            self.driver.set_page_load_timeout(60)
        except Exception:
            pass
        try:
            apply_ip_geo_cdp(self.driver, ip_geo)
        except Exception:
            pass

        self._emit("Injecting cookies...")
        inject_res = inject_cookies(
            self.driver, cookie_raw, log=self._emit,
            stop_flag=lambda: self._stop_flag,
        )
        if not inject_res.get("ok"):
            self._emit(
                f"Cookie inject incomplete: missing={inject_res.get('missing')} "
                f"injected={inject_res.get('injected')}/{inject_res.get('total')}"
            )
        self.driver.get("https://www.facebook.com/")
        time.sleep(2)
        try:
            position_window(
                self.driver,
                self._grid_index,
                grid_columns=int(self._chrome_config.get("grid_columns", 4)),
                monitor_index=self._monitor_index,
            )
        except Exception:
            pass
        try:
            self.driver_ready.emit(self.driver)
        except Exception:
            pass
        return True

    def _close_session(self):
        self._quit_driver()
        self._cleanup_profile()

    def _driver_cookies(self):
        if self.driver is None:
            return []
        try:
            return self.driver.get_cookies() or []
        except Exception:
            return []

    def _save_back(self):
        """Store the current cookies (and c_user) into the account record."""
        try:
            cookies = self._driver_cookies()
            if cookies:
                self.entry["Cookie"] = "; ".join(f"{c['name']}={c['value']}" for c in cookies)
                for c in cookies:
                    if c.get("name") == "c_user" and not str(self.entry.get("UID", "") or "").strip():
                        self.entry["UID"] = str(c.get("value") or "").strip()
        except Exception:
            pass

    # -------------------------------------------------------------------- runner
    def _mark_rest(self, state, detail, start_idx):
        for i in range(start_idx, len(self._accounts)):
            self._visual_row = self._visual_rows[i] if i < len(self._visual_rows) else self._visual_row
            self._data_idx = self.data_indices[i] if i < len(self.data_indices) else i
            self._emit_state(state, detail)

    def run(self):
        try:
            for idx, account in enumerate(self._accounts):
                if self._stop_flag:
                    self._mark_rest("Stopped", "Stopped by user", idx)
                    break
                self.entry = account
                self._visual_row = self._visual_rows[idx] if idx < len(self._visual_rows) else idx
                self._data_idx = self.data_indices[idx] if idx < len(self.data_indices) else idx
                if not self._steps:
                    self._emit("No tasks selected")
                    continue
                try:
                    self._run_account(idx)
                except BatchStepError as exc:
                    self._emit_state("Error", str(exc)[:180])
                    self.error.emit(str(exc)[:300])
                except Exception as exc:
                    self._emit_state("Error", str(exc).splitlines()[0][:180])
                    self.error.emit(str(exc)[:300])
                finally:
                    self._step_worker = None
                    self._close_session()
                if self._stop_flag:
                    self._mark_rest("Stopped", "Stopped by user", idx + 1)
                    break
        except Exception as exc:
            try:
                self.error.emit(str(exc)[:300])
            except Exception:
                pass
        finally:
            self._close_session()
            self.finished.emit()

    def _run_account(self, idx):
        if self._stop_flag:
            return
        try:
            self._open_browser()
        except BatchStepError:
            raise
        except Exception as exc:
            raise BatchStepError(f"Browser start error: {str(exc).splitlines()[0][:160]}")

        total = len(self._steps)
        retried = set()
        i = 0
        while i < total and not self._stop_flag:
            step = self._steps[i]
            label = TASK_LABELS.get(step, step.upper())
            self._emit_state("Running", f"Batch [{i + 1}/{total}]: {label}...")
            try:
                ok, err = self._execute_step(step)
            except Exception as exc:
                ok, err = False, str(exc).splitlines()[0][:180]
            if self._stop_flag:
                break
            if ok:
                self._save_back()
                self._emit_state("Running", f"Batch [{i + 1}/{total}]: {label} done")
                i += 1
            elif self._on_error == "retry" and step not in retried:
                retried.add(step)
                self._emit_state("Running", f"Batch [{i + 1}/{total}]: {label} failed ({err}) - retrying once...")
            elif self._on_error == "stop":
                self._emit_state("Error", f"{label}: {err}" if err else f"{label} failed")
                return
            else:
                self._emit_state("Running", f"Batch [{i + 1}/{total}]: {label} failed ({err}) - skipped")
                i += 1
            if i < total and self._delay > 0 and not self._stop_flag:
                end = time.time() + self._delay
                while time.time() < end and not self._stop_flag:
                    time.sleep(0.2)

        if self._stop_flag:
            self._emit_state("Stopped", "Stopped by user")
        else:
            cur = str(self.entry.get("Status", "") or "").strip()
            self._emit_state(cur if cur in STORE_STATUS_STATES else "Completed", "Batch run done")

    def _execute_step(self, step):
        if step == "login":
            return self._step_auto_login()
        if step == "verify":
            return self._step_verify()
        if step == "setup":
            return self._step_setup()
        if step == "active":
            return self._step_active()
        if step == "post_reel":
            return self._step_post_reel()
        if step == "create_page":
            return self._step_create_page()
        if step == "unlock":
            return self._step_unlock_282()
        if step == "create_acc":
            return self._step_create_account()
        return False, f"Unknown step: {step}"

    def _attach(self, worker):
        """Forward a sub-worker's progress to the batch stream and link stop."""
        try:
            worker.progress.connect(lambda *a: self._emit(a[0] if a else ""))
        except Exception:
            pass
        self._step_worker = worker
        if self._stop_flag:
            try:
                worker._stop_flag = True
            except Exception:
                pass
        return worker

    # ---------------------------------------------------------------- step: setup
    def _step_setup(self):
        ok, err = self._run_setup_actions(self._task_cfg)
        if not self._stop_flag:
            self._emit("SETUP INFO done" if ok else f"SETUP INFO finished with errors: {err}")
        return ok, err

    def _run_setup_actions(self, cfg):
        """2FA / Yandex / contact cleanup / profile + cover uploads on self.driver."""
        from system.logic.setup_info import (
            CONTACT_POINTS_URL, add_yandex_contact, enable_2fa, remove_pending_contacts,
            remove_phone_number, upload_cover_photo, upload_profile_photo,
        )
        entry = self.entry
        emit = self._emit
        stopped = lambda: self._stop_flag
        enable = bool(cfg.get("setup_enable_2fa", False))
        remove_old = bool(cfg.get("setup_remove_old", False))
        remove_phone = bool(cfg.get("setup_remove_phone", False))
        add_yandex = bool(cfg.get("setup_add_yandex", False))
        y_user = str(cfg.get("yandex_username", "") or "")
        y_pass = str(cfg.get("yandex_password", "") or "")
        up_profile = bool(cfg.get("setup_upload_profile", False))
        profile_folder = str(cfg.get("setup_profile_folder", "") or "")
        up_cover = bool(cfg.get("setup_upload_cover", False))
        cover_folder = str(cfg.get("setup_cover_folder", "") or "")
        if not (enable or remove_old or remove_phone or add_yandex or up_profile or up_cover):
            self._emit("Setup options: nothing selected, skipped")
            return True, ""
        errors = []
        old_contact = str(entry.get("Phone", "") or "").strip()
        try:
            if add_yandex or remove_old or remove_phone:
                self.driver.get(CONTACT_POINTS_URL)
                time.sleep(5)
            if add_yandex and y_user and y_pass and not self._stop_flag:
                try:
                    add_yandex_contact(self.driver, emit, stopped, y_user, y_pass, entry)
                except Exception as exc:
                    errors.append(f"yandex: {str(exc)[:120]}")
            if remove_old and not self._stop_flag:
                try:
                    remove_pending_contacts(self.driver, emit, stopped)
                    if old_contact and remove_phone_number(self.driver, emit, stopped, old_contact):
                        if str(entry.get("Phone", "") or "").strip() == old_contact:
                            entry["Phone"] = ""
                except Exception as exc:
                    errors.append(f"remove_old: {str(exc)[:120]}")
            if remove_phone and not self._stop_flag:
                phone = str(entry.get("Phone", "") or "").strip()
                if phone:
                    try:
                        if remove_phone_number(self.driver, emit, stopped, phone):
                            entry["Phone"] = ""
                    except Exception as exc:
                        errors.append(f"remove_phone: {str(exc)[:120]}")
            if enable and not self._stop_flag:
                try:
                    if not enable_2fa(self.driver, emit, stopped, entry):
                        errors.append("2FA enable failed")
                except Exception as exc:
                    errors.append(f"2fa: {str(exc)[:120]}")
            if up_profile and profile_folder and not self._stop_flag:
                try:
                    upload_profile_photo(self.driver, emit, stopped, profile_folder)
                except Exception as exc:
                    errors.append(f"profile: {str(exc)[:120]}")
            if up_cover and cover_folder and not self._stop_flag:
                try:
                    upload_cover_photo(self.driver, emit, stopped, cover_folder)
                except Exception as exc:
                    errors.append(f"cover: {str(exc)[:120]}")
        except Exception as exc:
            errors.append(str(exc)[:140])
        return (len(errors) == 0), "; ".join(errors)

    # --------------------------------------------------------------- step: verify
    def _step_verify(self):
        from system.logic import verify_novery as vn
        from system.logic.checkuid import check_uid
        cfg = self._task_cfg
        entry = self.entry
        uid = str(entry.get("UID", "") or "").strip()
        if uid:
            self._emit("Checking health...")
            if check_uid(uid) == "Die":
                entry["Status"] = "Die"
                return False, "Account Die"
        w = vn.VerifyNoveryWorker(
            entry, str(cfg.get("verify_api_key", "") or ""),
            str(cfg.get("angkorphonesms_country", "KH") or "KH"), self._visual_row,
            enable_2fa=False,  # _run_setup_actions below runs 2FA/contacts/media
            remove_old=False, remove_phone=False, add_yandex=False,
            monitor_index=self._monitor_index,
            provider=cfg.get("verify_provider", "angkorphonesms"),
            service=cfg.get("yshshopmails_service", "facebook"),
            chrome_config=self._chrome_config, grid_index=0,
        )
        w.driver = self.driver
        self._attach(w)
        try:
            w._step_click_no_code()
        except Exception:
            pass
        if self._stop_flag:
            return True, ""
        if w._needs_phone_verification():
            self._emit("Renting phone number...")
            try:
                order_id, phone = w._step_rent_and_input_phone()
            except Exception as exc:
                return False, f"phone verify: {str(exc)[:140]}"
            if order_id is None:
                return False, "phone rent failed"
            entry["Phone"] = phone or ""
            if not w._step_wait_sms_and_continue(order_id):
                entry["Phone"] = ""
                entry["Status"] = "Verify Fail"
                return False, "OTP not received"
        else:
            self._emit("No verification required")
        if self._stop_flag:
            return True, ""
        ok, err = self._run_setup_actions(cfg)
        if ok and not self._stop_flag:
            entry["Status"] = "Live"
        return ok, err

    # ---------------------------------------------------------- step: auto login
    def _step_auto_login(self):
        from system.logic.auto_login import AutoLoginWorker, MOBILE_FACEBOOK_URL_EN
        cfg = self._task_cfg
        w = AutoLoginWorker(
            self.entry, self._visual_row, monitor_index=self._monitor_index,
            chrome_config=self._chrome_config, grid_index=0,
            use_mail=bool(cfg.get("auto_login_use_mail", False)),
            use_uid=bool(cfg.get("auto_login_use_uid", False)),
            no_2fa=bool(cfg.get("auto_login_no_2fa", False)),
        )
        w.driver = self.driver
        self._attach(w)
        self._emit("Opening mobile login page...")
        try:
            self.driver.set_page_load_timeout(25)
            self.driver.get(MOBILE_FACEBOOK_URL_EN)
        except Exception:
            pass
        time.sleep(3)
        if self._stop_flag:
            return True, ""
        try:
            w._handle_meta_popup()
        except Exception:
            pass
        try:
            if w._looks_logged_in():
                self._save_back()
                self._emit("Session already valid (skipped login)")
                return True, ""
        except Exception:
            pass
        self._emit("Logging in...")
        try:
            success, reason, confirm_contact = w._auto_login_flow()
        except Exception as exc:
            return False, f"login error: {str(exc).splitlines()[0][:140]}"
        if self._stop_flag:
            return True, ""
        if not success:
            return False, reason or "Login Fail"
        self._save_back()
        if confirm_contact:
            self.entry["Status"] = "Novery Account"
            self._emit("Novery Account")
        else:
            self._emit("Logged in successfully!")
        return True, ""

    # ------------------------------------------------------------ step: active
    def _step_active(self):
        from system.logic.active_account import ActiveAccountWorker
        cfg = dict(self._task_cfg.get("active_account_config") or {})
        if not self._reuse:
            cfg = {"newfeed": True, "newfeed_count": 10, "delay_scroll_min": 1,
                   "delay_scroll_max": 3, "loop_count": 1}
        cfg.update(self._chrome_config)
        w = ActiveAccountWorker(self.entry, self._visual_row, cfg,
                                self._monitor_index, self._grid_index)
        w.driver = self.driver
        self._attach(w)
        for fn in (w._run_upload_profile, w._run_upload_cover):
            if self._stop_flag:
                break
            try:
                fn()
            except Exception as exc:
                self._emit(f"Media step error: {str(exc)[:120]}")
        tasks = (
            ("readnotification", w._read_notification), ("watchreel", w._watch_reel),
            ("newfeed", w._scroll_newfeed), ("sharepost", w._share_post),
            ("videofeed", w._scroll_videofeed), ("marketplace", w._scroll_marketplace),
            ("addfriend", w._add_friend), ("confirmfriend", w._confirm_friend),
            ("gamefeed", w._scroll_gamefeed), ("viewprofile", w._scroll_viewprofile),
            ("checkin", w._check_in), ("check_primary_location", w._check_primary_location),
        )
        loops = max(1, int(cfg.get("loop_count", 1) or 1))
        errors = 0
        for loop in range(loops):
            if self._stop_flag:
                break
            for key, fn in tasks:
                if self._stop_flag:
                    break
                if not cfg.get(key):
                    continue
                try:
                    self._emit(f"Loop {loop + 1}/{loops} - {key}...")
                    fn()
                except Exception as exc:
                    errors += 1
                    self._emit(f"{key} error: {str(exc)[:120]}")
        return True, ("" if not errors else f"{errors} task error(s)")

    # ---------------------------------------------------------- step: post reel
    def _pages_for_entry(self, pages):
        uid = str(self.entry.get("UID", "") or "").strip()
        name = str(self.entry.get("Name", "") or "").strip().casefold()
        out = []
        for p in pages or []:
            if not isinstance(p, dict):
                continue
            admin = str(p.get("facebook (admin)", "") or "").strip()
            low = admin.casefold()
            if uid and (f"({uid})" in admin or uid == admin):
                out.append(p)
            elif name and name in low:
                out.append(p)
        return out

    def _step_post_reel(self):
        cfg_all = self._task_cfg
        pr_cfg = dict(cfg_all.get("post_reel_config") or {})
        if not self._reuse:
            pr_cfg = {"post_reel": True, "post_image": False, "post_reel_count": 1,
                      "random_video": True, "move_to_used": False, "post_wait": 1}
        pages = self._pages_for_entry(cfg_all.get("pages") or [])
        if not pages:
            return False, "no pages assigned to this account"
        errors = []
        ran = False
        for page in pages:
            if self._stop_flag:
                break
            pname = str(page.get("Page Name", "") or page.get("PID", "") or "page")
            if pr_cfg.get("post_reel"):
                folder = str(page.get("path video", "") or pr_cfg.get("path_video", "")).strip()
                if folder and os.path.isdir(folder):
                    ran = True
                    err = self._run_post_reel_page(page, pr_cfg, folder)
                    if err:
                        errors.append(f"{pname}: {err}")
                else:
                    errors.append(f"{pname}: no video folder")
            if pr_cfg.get("post_image"):
                folder = str(page.get("path image", "") or pr_cfg.get("path_image", "")).strip()
                if folder and os.path.isdir(folder):
                    ran = True
                    err = self._run_post_image_page(page, pr_cfg, folder)
                    if err:
                        errors.append(f"{pname}: {err}")
                else:
                    errors.append(f"{pname}: no image folder")
        if not ran and not errors:
            return False, "post folders are not set"
        return (not errors), "; ".join(errors)

    def _run_post_reel_page(self, page, cfg, folder):
        from system.logic import post_reel as pr
        count = int(cfg.get("post_reel_count", 1) or 1)
        videos, err = pr.collect_videos(folder, count, bool(cfg.get("random_video", False)))
        if err:
            return err
        wait_s = max(1, min(10, int(cfg.get("post_wait", 1) or 1)))
        move_used = bool(cfg.get("move_to_used", False))
        w = pr.PostReelWorker(self.entry, page, cfg, self._visual_row,
                              chrome_config=self._chrome_config,
                              monitor_index=self._monitor_index, grid_index=self._grid_index)
        w.driver = self.driver
        self._attach(w)
        try:
            w._open_reel_composer()
        except Exception as exc:
            return f"open composer failed: {str(exc)[:120]}"
        for idx, video in enumerate(videos, 1):
            if self._stop_flag:
                break
            self._emit(f"Posting reel {idx}/{len(videos)}: {os.path.basename(video)}")
            try:
                if idx > 1:
                    w._open_reel_composer()
                w._upload_video(video)
                w._fill_caption()
                w._click_post()
            except Exception as exc:
                if idx == 1:
                    return str(exc)[:140]
                self._emit(f"Reel {idx} failed: {str(exc)[:120]}")
                continue
            if move_used:
                try:
                    pr.move_to_used(video)
                except Exception as exc:
                    self._emit(f"move to used failed: {str(exc)[:120]}")
            if idx < len(videos) and not self._stop_flag:
                time.sleep(wait_s)
        return ""

    def _run_post_image_page(self, page, cfg, folder):
        from system.logic import post_image as pi
        count = int(cfg.get("post_reel_count", 1) or 1)
        images, err = pi.collect_images(folder, count, bool(cfg.get("random_video", False)))
        if err:
            return err
        wait_s = max(1, min(10, int(cfg.get("post_wait", 1) or 1)))
        move_used = bool(cfg.get("move_to_used", False))
        w = pi.PostImageWorker(self.entry, page, cfg, self._visual_row,
                               chrome_config=self._chrome_config,
                               monitor_index=self._monitor_index, grid_index=self._grid_index)
        w.driver = self.driver
        self._attach(w)
        try:
            w._open_post_composer()
        except Exception as exc:
            return f"open composer failed: {str(exc)[:120]}"
        for idx, image in enumerate(images, 1):
            if self._stop_flag:
                break
            self._emit(f"Posting image {idx}/{len(images)}: {os.path.basename(image)}")
            try:
                if idx > 1:
                    w._open_post_composer()
                w._upload_image(image)
                w._fill_caption()
                w._click_post()
            except Exception as exc:
                if idx == 1:
                    return str(exc)[:140]
                self._emit(f"Image {idx} failed: {str(exc)[:120]}")
                continue
            if move_used:
                try:
                    pi.move_to_used(image)
                except Exception as exc:
                    self._emit(f"move to used failed: {str(exc)[:120]}")
            if idx < len(images) and not self._stop_flag:
                time.sleep(wait_s)
        return ""

    # --------------------------------------------------------- step: create page
    def _step_create_page(self):
        from system.logic import create_page_worker as cpw
        raw_cfg = dict(self._task_cfg.get("create_page_config") or {})
        if not self._reuse:
            raw_cfg["pages_per_account"] = 1
        cfg = cpw.normalize_create_page_config(raw_cfg)
        target = max(1, int(cfg.get("pages_per_account", 1) or 1))
        if not cfg.get("names_list"):
            self._emit("CREATE PAGE: names list is empty, skipped")
            return True, ""
        w = cpw.CreatePageWorker(
            self.entry, cfg, visual_row=self._visual_row, chrome_config=self._chrome_config,
            monitor_index=self._monitor_index, grid_index=self._grid_index,
            max_pages=target, account_index=self._data_idx, cat_name=self.cat_name,
        )
        w.driver = self.driver
        w._self_ids = set()
        for c in self._driver_cookies():
            if c.get("name") == "c_user":
                w._self_ids.add(str(c.get("value") or "").strip())
        uid = str(self.entry.get("UID", "") or "").strip()
        if uid:
            w._self_ids.add(uid)
        self._attach(w)
        errors = []
        created = 0
        for i in range(1, target + 1):
            if self._stop_flag:
                break
            try:
                if i > 1:
                    w._check_session()
                payload = cpw.build_page_payload(self.entry, w._payload_config(cfg, i))
                self._emit(f"Creating page {i}/{target}: {payload['page_name']}")
                page_id = w._create_single_page(payload)
                if self._stop_flag and not page_id:
                    break
                if not page_id:
                    page_id = (w._extract_current_page_id(payload["page_name"])
                               or w._find_page_id_by_name(payload["page_name"]))
                if not page_id:
                    raise Exception("Page ID could not be verified after creation.")
                try:
                    w._fill_bio_after_create(payload.get("bio") or "", page_id=str(page_id))
                except Exception:
                    pass
                try:
                    w._upload_images_best_effort(payload)
                except Exception:
                    pass
                rec = cpw.make_page_record(payload, page_id=str(page_id), status="Live",
                                           reason="", page_no=str(i), cfg=cfg)
                rec["account_index"] = self._data_idx
                if self.cat_name:
                    rec["cat_name"] = self.cat_name
                w.created_pages.append(rec)
                created += 1
                self.result.emit({"type": "page_created", "record": dict(rec)})
                self._emit(f"Created {created}/{target}: {payload['page_name']}")
            except Exception as exc:
                msg = str(exc).splitlines()[0].replace("Message: ", "").strip()[:160] or type(exc).__name__
                errors.append(msg)
                self._emit(f"Create page error: {msg}")
                if type(exc).__name__ == "SessionError":
                    break
            if i < target and not self._stop_flag:
                try:
                    time.sleep(max(0.1, float(cfg.get("delay_min", 1) or 1)))
                except (TypeError, ValueError):
                    time.sleep(1)
        return (created > 0 or not errors), "; ".join(errors)

    # ---------------------------------- steps that need their own (mobile) session
    def _step_unlock_282(self):
        from system.logic.unlock_282_worker import Unlock282Worker
        cfg = dict(self._task_cfg.get("unlock_282_config") or {})
        self._emit("UNLOCK 282: starting its own mobile Chrome session...")
        w = Unlock282Worker(
            accounts=[self.entry], visual_row=self._visual_row, config=cfg,
            monitor_index=self._monitor_index, chrome_config=self._chrome_config,
            grid_index=self._grid_index, cat_name=self.cat_name,
            data_indices=[self._data_idx], visual_rows=[self._visual_row],
        )
        self._attach(w)
        w.run()
        if self._stop_flag:
            return True, ""
        st = str(self.entry.get("Status", "") or "").strip()
        note = str(self.entry.get("Reason", "") or "").strip()
        if st.lower() == "live":
            return True, ""
        return False, note or st or "Unlock failed"

    def _step_create_account(self):
        from system.logic.reg_fast import RegFastWorker
        cfg = dict(self._task_cfg.get("create_acc_config") or {})
        self._emit("CREATE ACCOUNT: starting registration session...")
        w = RegFastWorker(cfg)
        self._attach(w)
        try:
            w.account_created.connect(self._on_reg_created)
            w.error.connect(lambda msg: self._emit(f"Reg error: {str(msg)[:160]}"))
        except Exception:
            pass
        w.run()
        if self._stop_flag:
            return True, ""
        if getattr(w, "_succeeded", False):
            return True, ""
        reason = str(getattr(w, "_fail_reason", "") or "").strip()
        return False, reason or "Registration failed"

    def _on_reg_created(self, data):
        if not isinstance(data, dict):
            return
        try:
            self.result.emit({"type": "account_created", "data": dict(data),
                              "cat_name": self.cat_name})
        except Exception:
            pass
