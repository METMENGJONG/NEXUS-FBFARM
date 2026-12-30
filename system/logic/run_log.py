"""Persistent, append-only task run log (``log.txt`` in the application root).

Every task worker's progress / error output is appended here (timestamped) so the
complete history of every run is kept across restarts - the file is only ever
opened in append mode and is never truncated or deleted by the application.
"""
import os
import sys
import threading
import time


def _is_frozen():
    return bool(getattr(sys, "frozen", False) or globals().get("__compiled__"))


def _app_base_dir():
    if _is_frozen():
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


BASE_DIR = _app_base_dir()
LOG_PATH = os.path.join(BASE_DIR, "log.txt")

_LOCK = threading.Lock()
_MAX_MSG = 600


def _clean(text):
    raw = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = [ln.strip() for ln in raw.split("\n") if ln.strip()]
    if not lines:
        return ""
    if len(lines) == 1:
        out = lines[0]
    else:
        out = lines[0] if lines[-1] == lines[0] else f"{lines[0]} ... {lines[-1]}"
    out = " ".join(out.split())
    return out[:_MAX_MSG]


def _clean_tag(tag):
    text = _clean(tag)
    if not text:
        return "[APP]"
    if not text.startswith("["):
        text = f"[{text.upper().replace('_', ' ')}]"
    return text[:32]


def append_run_log(tag, message, extra=None):
    """Append one timestamped line to log.txt (append-only, never truncates/deletes)."""
    msg = _clean(message)
    extra_text = _clean(extra) if extra else ""
    if not msg and not extra_text:
        return False
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {_clean_tag(tag)} {msg}".rstrip()
    if extra_text:
        line = f"{line} | {extra_text}"
    try:
        with _LOCK:
            with open(LOG_PATH, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        return True
    except Exception:
        return False


def read_run_log(tail_lines=None):
    """Read the whole log (or only the last ``tail_lines`` lines)."""
    try:
        with open(LOG_PATH, "r", encoding="utf-8", errors="replace") as fh:
            lines = fh.read().splitlines()
    except Exception:
        return ""
    if tail_lines:
        lines = lines[-int(tail_lines):]
    return "\n".join(lines)
