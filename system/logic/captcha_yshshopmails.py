import base64
import binascii
import json
import logging
import os
import time

import requests

logger = logging.getLogger(__name__)

YSH_CAPTCHA_BASE_URL = "https://captcha.yshshopmails.com/v1/api"
DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

_NON_RETRYABLE_MARKERS = (
    "KEY_DOES_NOT_EXIST",
    "ZERO_BALANCE",
    "INVALID_API_KEY",
    "API_KEY_NOT_FOUND",
    "ACCOUNT_BANNED",
    "AUTH_FAILED",
    "FORBIDDEN",
)


class CaptchaSolveError(Exception):
    def __init__(self, message, retryable=True):
        super().__init__(message)
        self.retryable = bool(retryable)


def _cfg_get(config, *names, default=None):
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


def _mask_key(api_key):
    key = str(api_key or "")
    if not key:
        return "<empty>"
    if len(key) > 8:
        return f"{key[:3]}***{key[-3:]}"
    return "***"


def _scrub(text, api_key):
    msg = str(text or "")
    key = str(api_key or "")
    if key and key in msg:
        msg = msg.replace(key, _mask_key(key))
    return msg[:400]


def _is_non_retryable(text):
    up = str(text or "").upper()
    return any(marker in up for marker in _NON_RETRYABLE_MARKERS)


def _error_id_value(data):
    if not isinstance(data, dict):
        return 0
    err = data.get("error_id", 0)
    if err in (None, "", 0, False):
        return 0
    try:
        return int(err)
    except (TypeError, ValueError):
        return err


def _normalize_image_base64(image_bytes_or_b64):
    try:
        if isinstance(image_bytes_or_b64, (bytes, bytearray, memoryview)):
            raw = bytes(image_bytes_or_b64)
            return base64.b64encode(raw).decode("ascii") if raw else ""
        if not isinstance(image_bytes_or_b64, str):
            return ""
        text = image_bytes_or_b64.strip()
        if not text:
            return ""
        if text.startswith("data:") and "," in text:
            text = text.split(",", 1)[1]
        compact = "".join(text.split())
        try:
            raw = base64.b64decode(compact.encode("ascii"), validate=True)
            if raw:
                return base64.b64encode(raw).decode("ascii")
        except (binascii.Error, ValueError, UnicodeEncodeError):
            pass
        if os.path.isfile(image_bytes_or_b64.strip()):
            with open(image_bytes_or_b64.strip(), "rb") as f:
                raw = f.read()
            return base64.b64encode(raw).decode("ascii") if raw else ""
        return ""
    except Exception:
        return ""


def _parse_response_json(resp):
    try:
        j = resp.json() if callable(getattr(resp, "json", None)) else getattr(resp, "json", None)
        if isinstance(j, dict):
            return j
    except Exception:
        pass
    text = getattr(resp, "text", "") or ""
    try:
        j = json.loads(text)
        return j if isinstance(j, dict) else {}
    except Exception:
        return {}


def _post_json(url, payload, headers, http_timeout, api_key):
    try:
        resp = requests.post(url, json=payload, headers=headers, timeout=http_timeout)
    except requests.exceptions.RequestException as exc:
        raise CaptchaSolveError(f"Network error: {_scrub(exc, api_key)}", retryable=True)
    except Exception as exc:
        raise CaptchaSolveError(f"Request failed: {_scrub(exc, api_key)}", retryable=True)

    status_code = getattr(resp, "status_code", 200) or 200
    data = _parse_response_json(resp)
    if not (200 <= int(status_code) < 300):
        msg = data.get("msg") or data.get("message") or f"HTTP {status_code}"
        clean = _scrub(msg, api_key)
        raise CaptchaSolveError(
            f"HTTP {status_code}: {clean}",
            retryable=not _is_non_retryable(clean) and int(status_code) not in (400, 401, 403, 404, 422),
        )
    return data


def _solution_text(data):
    if not isinstance(data, dict):
        return ""
    sol = data.get("solution")
    if isinstance(sol, dict):
        text = sol.get("text")
    elif isinstance(sol, str):
        text = sol
    else:
        text = None
    if text is None:
        return ""
    return str(text).strip()


def solve_282_captcha(image_bytes_or_b64, config=None):
    """Solve an image captcha via YSH ImageToTextTask. Returns solution text or '' on failure."""
    api_key = str(_cfg_get(
        config, "unlock_282_api_key", "api_key", "apikey", "apiKey", "clientKey", "client_key",
        default="",
    ) or "").strip()
    log_fn = _cfg_get(config, "log", "logger", default=None)
    stop_check = _cfg_get(config, "stop_check", "is_stopped", default=None)

    def _log(msg):
        clean = _scrub(msg, api_key)
        try:
            if callable(log_fn):
                log_fn(clean)
                return
        except Exception:
            pass
        logger.info("YSH Captcha: %s", clean)

    try:
        if not api_key:
            _log("Missing unlock_282_api_key")
            return ""
        stop_flag = False
        if callable(stop_check):
            try:
                stop_flag = bool(stop_check())
            except Exception:
                stop_flag = False
        if stop_flag:
            _log("Stopped before captcha solve")
            return ""

        image_b64 = _normalize_image_base64(image_bytes_or_b64)
        if not image_b64:
            _log("Invalid or empty captcha image data")
            return ""

        base_url = str(_cfg_get(config, "unlock_282_base_url", "base_url", default=YSH_CAPTCHA_BASE_URL) or YSH_CAPTCHA_BASE_URL).strip().rstrip("/")
        if not base_url:
            base_url = YSH_CAPTCHA_BASE_URL

        try:
            timeout_s = float(_cfg_get(config, "unlock_282_timeout", "timeout", default=120) or 120)
        except (TypeError, ValueError):
            timeout_s = 120.0
        timeout_s = max(5.0, min(1800.0, timeout_s))

        try:
            retries = int(_cfg_get(config, "unlock_282_retries", "retries", default=3))
        except (TypeError, ValueError):
            retries = 3
        retries = max(1, min(20, retries))

        try:
            poll_interval = float(_cfg_get(config, "unlock_282_poll_interval", "poll_interval", default=3.0))
        except (TypeError, ValueError):
            poll_interval = 3.0
        poll_interval = max(1.0, min(10.0, poll_interval))

        try:
            numeric = int(_cfg_get(config, "unlock_282_numeric", "numeric", default=0))
        except (TypeError, ValueError):
            numeric = 0
        if numeric not in (0, 1, 2):
            numeric = 0

        task = {"type": "ImageToTextTask", "body": image_b64, "numeric": numeric}
        min_len_raw = _cfg_get(config, "unlock_282_min_length", "min_length", "minLength", default=None)
        max_len_raw = _cfg_get(config, "unlock_282_max_length", "max_length", "maxLength", default=None)
        try:
            if min_len_raw not in (None, "") and int(min_len_raw) > 0:
                task["minLength"] = int(min_len_raw)
            if max_len_raw not in (None, "") and int(max_len_raw) > 0:
                task["maxLength"] = int(max_len_raw)
        except (TypeError, ValueError):
            pass

        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "apikey": api_key,
            "User-Agent": DEFAULT_UA,
        }
        http_timeout = max(5.0, min(30.0, timeout_s))
        max_polls = max(10, int(timeout_s / poll_interval) + 5)

        create_url = f"{base_url}/create_task"
        result_url = f"{base_url}/get_task_result"

        for attempt in range(1, retries + 1):
            try:
                if callable(stop_check) and stop_check():
                    _log("Stopped")
                    return ""
                _log(f"create_task attempt {attempt}/{retries} (type=ImageToTextTask)")
                created = _post_json(create_url, {"clientKey": api_key, "task": task}, headers, http_timeout, api_key)
                err = _error_id_value(created)
                if err:
                    msg = _scrub(created.get("msg") or f"error_id={err}", api_key)
                    raise CaptchaSolveError(msg, retryable=not _is_non_retryable(msg))

                if str(created.get("status", "")).lower() == "ready":
                    text = _solution_text(created)
                    if text:
                        return text

                task_id = created.get("taskId") or created.get("task_id")
                if task_id in (None, ""):
                    raise CaptchaSolveError("create_task response missing taskId", retryable=True)
                task_id = str(task_id)

                deadline = time.time() + timeout_s
                polls = 0
                while polls < max_polls and time.time() < deadline:
                    if callable(stop_check) and stop_check():
                        _log("Stopped during polling")
                        return ""
                    slept = 0.0
                    while slept < poll_interval:
                        if callable(stop_check) and stop_check():
                            _log("Stopped during polling")
                            return ""
                        chunk = min(0.5, poll_interval - slept)
                        time.sleep(chunk)
                        slept += chunk
                    polls += 1
                    result = _post_json(result_url, {"clientKey": api_key, "taskId": task_id}, headers, http_timeout, api_key)
                    rerr = _error_id_value(result)
                    if rerr:
                        msg = _scrub(result.get("msg") or f"error_id={rerr}", api_key)
                        raise CaptchaSolveError(msg, retryable=not _is_non_retryable(msg))

                    status = str(result.get("status") or "").strip().lower()
                    if status == "ready":
                        text = _solution_text(result)
                        if text:
                            _log(f"Solved captcha on attempt {attempt}")
                            return text
                        raise CaptchaSolveError("Ready response missing solution.text", retryable=True)
                    if status in ("failed", "error"):
                        msg = _scrub(result.get("msg") or "CAPTCHA_UNSOLVABLE", api_key)
                        raise CaptchaSolveError(msg, retryable=not _is_non_retryable(msg))

                raise CaptchaSolveError(f"Polling timed out after {timeout_s:.0f}s", retryable=True)
            except CaptchaSolveError as exc:
                msg = _scrub(str(exc), api_key)
                _log(f"Captcha attempt {attempt} failed: {msg}")
                if not exc.retryable or _is_non_retryable(msg):
                    return ""
                if attempt < retries:
                    backoff = min(5.0, 1.0 * attempt)
                    time.sleep(backoff)
            except Exception as exc:
                _log(f"Unexpected captcha error on attempt {attempt}: {_scrub(exc, api_key)}")
                if attempt < retries:
                    time.sleep(min(5.0, 1.0 * attempt))
        return ""
    except Exception as exc:
        logger.warning("solve_282_captcha failed safely: %s", _scrub(exc, api_key))
        return ""


def get_balance(api_key, base_url=YSH_CAPTCHA_BASE_URL):
    key = str(api_key or "").strip()
    if not key:
        return None
    try:
        resp = requests.get(
            f"{base_url.rstrip('/')}/balance",
            headers={"apikey": key, "User-Agent": DEFAULT_UA},
            timeout=15,
        )
        data = _parse_response_json(resp)
        return data.get("balance")
    except Exception as exc:
        logger.warning("get_balance failed: %s", _scrub(exc, key))
        return None
