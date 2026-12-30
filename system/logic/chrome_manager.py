"""Chrome Manager: embed the app's Chrome windows inside a monitor popup.

Enabled by the "Chrome Manager" checkbox in Settings. When enabled, opening a
Facebook account / Page, running Active Account or Batch Run opens a dedicated
non-modal "Chrome Manager" dialog and reparents (``SetParent``) every Chrome
window the app launches into a grid slot inside that dialog, with a small
header bar per slot (account title, live status, focus / reload / close
buttons). When disabled, Chrome launches as normal separate desktop windows.

The real Chrome process is untouched: Selenium/CDP keeps driving it while the
window is WS_CHILD of the monitor dialog. When a slot is removed, the Chrome
Manager dialog is closed, or the setting is unchecked, the Chrome window is
un-embedded (original style/parent/rect restored) so it returns to the desktop.
"""

import ctypes
import os
import threading
import time

from PySide6.QtCore import QEvent, QRect, Qt, QTimer
from PySide6.QtWidgets import (
    QApplication, QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton,
    QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

try:
    import psutil
except Exception:  # pragma: no cover - psutil is already a hard dep in main
    psutil = None

IS_WINDOWS = os.name == "nt"
CHROME_WINDOW_CLASS = "Chrome_WidgetWin_1"
WATCH_MS = 500
DEFAULT_COLUMNS = 3
MAX_COLUMNS = 20
# Fixed embedded Chrome slot dimensions (no auto-fit to viewport).
DEFAULT_SLOT_PCT_W = 20
DEFAULT_SLOT_PCT_H = 20
SLOT_PCT_MIN = 10
SLOT_PCT_MAX = 49
DEFAULT_SLOT_WIDTH = 282
DEFAULT_SLOT_HEIGHT = 460
SLOT_MIN_WIDTH = 160
SLOT_MIN_HEIGHT = 100
SLOT_MAX_WIDTH = 900
SLOT_MAX_HEIGHT = 1200
RESIZE_MARGIN = 6  # frameless window edge grab band (px)

# Win32 constants
WM_CLOSE = 0x0010
GWL_STYLE = -16
GWL_EXSTYLE = -20
WS_CHILD = 0x40000000
WS_VISIBLE = 0x10000000
WS_POPUP = 0x80000000
WS_CAPTION = 0x00C00000
WS_THICKFRAME = 0x00040000
WS_MINIMIZEBOX = 0x00020000
WS_MAXIMIZEBOX = 0x00010000
WS_SYSMENU = 0x00080000
WS_BORDER = 0x00800000
WS_EX_APPWINDOW = 0x00040000
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_WINDOWEDGE = 0x00000100
WS_EX_CLIENTEDGE = 0x00000200
WS_EX_DLGMODALFRAME = 0x00000001
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020
SWP_SHOWWINDOW = 0x0040
SW_RESTORE = 9

if IS_WINDOWS:
    from ctypes import wintypes

    class RECT(ctypes.Structure):
        _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG),
                    ("right", wintypes.LONG), ("bottom", wintypes.LONG)]

    def _init_win32_prototypes():
        u = ctypes.windll.user32
        u.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT)]
        u.GetWindowRect.restype = wintypes.BOOL
        u.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT)]
        u.GetClientRect.restype = wintypes.BOOL
        u.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        u.GetClassNameW.restype = ctypes.c_int
        u.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        u.GetWindowTextW.restype = ctypes.c_int
        u.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        u.GetWindowThreadProcessId.restype = wintypes.DWORD
        u.IsWindowVisible.argtypes = [wintypes.HWND]
        u.IsWindowVisible.restype = wintypes.BOOL
        u.IsWindow.argtypes = [wintypes.HWND]
        u.IsWindow.restype = wintypes.BOOL
        u.IsIconic.argtypes = [wintypes.HWND]
        u.IsIconic.restype = wintypes.BOOL
        u.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        u.ShowWindow.restype = wintypes.BOOL
        u.SetForegroundWindow.argtypes = [wintypes.HWND]
        u.SetForegroundWindow.restype = wintypes.BOOL
        u.BringWindowToTop.argtypes = [wintypes.HWND]
        u.BringWindowToTop.restype = wintypes.BOOL
        u.SetParent.argtypes = [wintypes.HWND, wintypes.HWND]
        u.SetParent.restype = wintypes.HWND
        u.GetParent.argtypes = [wintypes.HWND]
        u.GetParent.restype = wintypes.HWND
        u.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int,
                                   ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT]
        u.SetWindowPos.restype = wintypes.BOOL
        u.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        u.PostMessageW.restype = wintypes.BOOL
        try:
            u.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
            u.GetWindowLongPtrW.restype = ctypes.c_ssize_t
            u.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
            u.SetWindowLongPtrW.restype = ctypes.c_ssize_t
        except Exception:
            u.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
            u.GetWindowLongW.restype = ctypes.c_long
            u.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
            u.SetWindowLongW.restype = ctypes.c_long

    try:
        _init_win32_prototypes()
    except Exception:
        pass


# --------------------------------------------------------------------------
# Tracking: which Chrome processes belong to the app (not the user's own Chrome)
# --------------------------------------------------------------------------
_TRACK_LOCK = threading.Lock()
_TRACKED_ROOTS = set()
_TRACKED_PIDS = set()


def track_pid(pid):
    """Remember a process id (chromedriver / chrome) started by the app."""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    with _TRACK_LOCK:
        _TRACKED_ROOTS.add(pid)
    return True


def track_driver(driver):
    """Remember the Chrome process tree of a Selenium driver (worker thread)."""
    try:
        proc = getattr(getattr(driver, "service", None), "process", None)
        pid = getattr(proc, "pid", None)
    except Exception:
        pid = None
    if not pid:
        return None
    track_pid(pid)
    expand_tracked()
    return pid


def reset_tracked():
    with _TRACK_LOCK:
        _TRACKED_ROOTS.clear()
        _TRACKED_PIDS.clear()


def expand_tracked():
    """Snapshot chromedriver descendants into the tracked pid set + prune dead."""
    with _TRACK_LOCK:
        roots = list(_TRACKED_ROOTS)
    if psutil is None or not roots:
        with _TRACK_LOCK:
            return set(_TRACKED_PIDS)
    found = set()
    dead_roots = []
    for root in roots:
        try:
            proc = psutil.Process(root)
        except Exception:
            dead_roots.append(root)
            continue
        try:
            found.add(proc.pid)
            for child in proc.children(recursive=True):
                try:
                    found.add(child.pid)
                except Exception:
                    continue
        except Exception:
            continue
    with _TRACK_LOCK:
        for root in dead_roots:
            _TRACKED_ROOTS.discard(root)
        _TRACKED_PIDS.update(found)
        dead = [pid for pid in _TRACKED_PIDS if not psutil.pid_exists(pid)]
        for pid in dead:
            _TRACKED_PIDS.discard(pid)
        return set(_TRACKED_PIDS)


def tracked_pids():
    with _TRACK_LOCK:
        return set(_TRACKED_PIDS)


# --------------------------------------------------------------------------
# Win32 helpers
# --------------------------------------------------------------------------
def is_window(hwnd):
    if not IS_WINDOWS or not hwnd:
        return False
    try:
        return bool(ctypes.windll.user32.IsWindow(hwnd))
    except Exception:
        return False


def window_pid(hwnd):
    if not IS_WINDOWS or not hwnd:
        return 0
    try:
        pid = wintypes.DWORD(0)
        ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return int(pid.value)
    except Exception:
        return 0


def window_rect(hwnd):
    """(x, y, w, h) in screen pixels or None."""
    if not IS_WINDOWS or not hwnd:
        return None
    try:
        rect = RECT()
        if not ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return None
        return (int(rect.left), int(rect.top),
                int(rect.right - rect.left), int(rect.bottom - rect.top))
    except Exception:
        return None


def client_size(hwnd):
    """(w, h) of the client area in pixels or (0, 0)."""
    if not IS_WINDOWS or not hwnd:
        return 0, 0
    try:
        rect = RECT()
        if not ctypes.windll.user32.GetClientRect(hwnd, ctypes.byref(rect)):
            return 0, 0
        return max(0, int(rect.right - rect.left)), max(0, int(rect.bottom - rect.top))
    except Exception:
        return 0, 0


def _get_window_long(hwnd, index):
    u = ctypes.windll.user32
    try:
        return int(u.GetWindowLongPtrW(hwnd, index))
    except Exception:
        return int(u.GetWindowLongW(hwnd, index))


def _set_window_long(hwnd, index, value):
    u = ctypes.windll.user32
    try:
        return int(u.SetWindowLongPtrW(hwnd, index, int(value)))
    except Exception:
        return int(u.SetWindowLongW(hwnd, index, int(value)))


def enum_chrome_windows():
    """Visible top-level Chrome windows -> [{hwnd, pid, title, rect}]."""
    if not IS_WINDOWS:
        return []
    u = ctypes.windll.user32
    windows = []
    proc_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def callback(hwnd, _lparam):
        try:
            if not u.IsWindowVisible(hwnd) or u.IsIconic(hwnd):
                return True
            cls = ctypes.create_unicode_buffer(64)
            u.GetClassNameW(hwnd, cls, 64)
            if cls.value != CHROME_WINDOW_CLASS:
                return True
            rect = RECT()
            if not u.GetWindowRect(hwnd, ctypes.byref(rect)):
                return True
            w, h = rect.right - rect.left, rect.bottom - rect.top
            if w < 120 or h < 120 or rect.left <= -10000 or rect.top <= -10000:
                return True
            title_buf = ctypes.create_unicode_buffer(512)
            u.GetWindowTextW(hwnd, title_buf, 512)
            title = title_buf.value.strip()
            if not title:
                return True
            pid = wintypes.DWORD(0)
            u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            windows.append({
                "hwnd": int(hwnd),
                "pid": int(pid.value),
                "title": title,
                "rect": (int(rect.left), int(rect.top), int(w), int(h)),
            })
        except Exception:
            pass
        return True

    try:
        u.EnumWindows(proc_type(callback), 0)
    except Exception:
        pass
    return windows


def driver_chrome_pids(driver):
    """Pids of chromedriver + its chrome descendants for a Selenium driver."""
    pids = set()
    if psutil is None or driver is None:
        return pids
    try:
        proc = getattr(getattr(driver, "service", None), "process", None)
        root_pid = getattr(proc, "pid", None)
    except Exception:
        root_pid = None
    if not root_pid:
        return pids
    try:
        root = psutil.Process(int(root_pid))
        pids.add(root.pid)
        for child in root.children(recursive=True):
            try:
                pids.add(child.pid)
            except Exception:
                continue
    except Exception:
        pass
    return pids


def find_driver_hwnd(driver, timeout=0.0, prefer_title=None):
    """Find the top-level Chrome window (HWND) owned by a driver's process tree."""
    deadline = time.time() + max(0.0, float(timeout or 0.0))
    while True:
        pids = driver_chrome_pids(driver)
        if pids:
            wins = [w for w in enum_chrome_windows() if w["pid"] in pids]
            if wins:
                if prefer_title:
                    needle = str(prefer_title).lower()
                    for win in wins:
                        if needle in win["title"].lower():
                            return win["hwnd"]
                return wins[0]["hwnd"]
        if time.time() >= deadline:
            return None
        time.sleep(0.15)


def embed_window(hwnd, host_hwnd, width=0, height=0):
    """Reparent a top-level Chrome window into ``host_hwnd`` as a borderless child.

    Returns a record dict used by :func:`unembed_window` to restore the window,
    or ``None`` if embedding failed.
    """
    if not IS_WINDOWS or not hwnd or not host_hwnd:
        return None
    if not is_window(hwnd) or not is_window(host_hwnd):
        return None
    try:
        u = ctypes.windll.user32
        style = _get_window_long(hwnd, GWL_STYLE)
        exstyle = _get_window_long(hwnd, GWL_EXSTYLE)
        rect = window_rect(hwnd) or (60, 60, 500, 825)
        record = {
            "hwnd": int(hwnd),
            "host": int(host_hwnd),
            "orig_style": style,
            "orig_exstyle": exstyle,
            "orig_parent": int(u.GetParent(hwnd) or 0),
            "orig_rect": rect,
        }
        new_style = (
            style & ~(WS_POPUP | WS_CAPTION | WS_THICKFRAME | WS_MINIMIZEBOX
                      | WS_MAXIMIZEBOX | WS_SYSMENU | WS_BORDER)
        ) | WS_CHILD | WS_VISIBLE
        _set_window_long(hwnd, GWL_STYLE, new_style)
        _set_window_long(
            hwnd, GWL_EXSTYLE,
            exstyle & ~(WS_EX_APPWINDOW | WS_EX_TOOLWINDOW | WS_EX_WINDOWEDGE
                        | WS_EX_CLIENTEDGE | WS_EX_DLGMODALFRAME),
        )
        u.SetParent(hwnd, int(host_hwnd))
        if width <= 0 or height <= 0:
            width, height = client_size(int(host_hwnd))
        if width <= 0 or height <= 0:
            width, height = DEFAULT_SLOT_WIDTH, DEFAULT_SLOT_HEIGHT
        u.SetWindowPos(hwnd, 0, 0, 0, int(width), int(height),
                       SWP_NOZORDER | SWP_FRAMECHANGED | SWP_SHOWWINDOW)
        return record
    except Exception:
        return None


def unembed_window(record):
    """Restore a Chrome window embedded by :func:`embed_window` back to desktop."""
    if not IS_WINDOWS or not isinstance(record, dict):
        return False
    hwnd = record.get("hwnd")
    if not hwnd or not is_window(hwnd):
        return False
    try:
        u = ctypes.windll.user32
        try:
            u.SetParent(int(hwnd), int(record.get("orig_parent") or 0))
        except Exception:
            pass
        _set_window_long(hwnd, GWL_STYLE, int(record.get("orig_style") or 0))
        _set_window_long(hwnd, GWL_EXSTYLE, int(record.get("orig_exstyle") or 0))
        x, y, w, h = record.get("orig_rect") or (60, 60, 500, 825)
        u.SetWindowPos(int(hwnd), 0, int(x), int(y), int(w), int(h),
                       SWP_NOZORDER | SWP_FRAMECHANGED | SWP_SHOWWINDOW)
        _set_window_long(hwnd, GWL_STYLE, int(record.get("orig_style") or 0))
        _set_window_long(hwnd, GWL_EXSTYLE, int(record.get("orig_exstyle") or 0))
        return True
    except Exception:
        return False


def move_embedded(hwnd, width, height):
    """Resize an embedded child Chrome window to fill its host (x=y=0)."""
    if not IS_WINDOWS or not hwnd or not is_window(hwnd):
        return False
    try:
        return bool(ctypes.windll.user32.SetWindowPos(
            int(hwnd), 0, 0, 0, max(1, int(width)), max(1, int(height)),
            SWP_NOZORDER | SWP_NOACTIVATE | SWP_SHOWWINDOW,
        ))
    except Exception:
        return False


def fill_host(hwnd, host_hwnd):
    """Resize an embedded Chrome window so it fills the host widget client area."""
    w, h = client_size(host_hwnd)
    if w <= 0 or h <= 0:
        return False
    return move_embedded(hwnd, w, h)


def close_window(hwnd):
    """Ask a window to close (WM_CLOSE)."""
    if not IS_WINDOWS or not hwnd:
        return False
    try:
        return bool(ctypes.windll.user32.PostMessageW(int(hwnd), WM_CLOSE, 0, 0))
    except Exception:
        return False


def kill_pid_tree(pid):
    """Terminate a process and all of its children (used by 'Close this Chrome')."""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0 or psutil is None:
        return False
    try:
        proc = psutil.Process(pid)
    except Exception:
        return False
    try:
        children = proc.children(recursive=True)
    except Exception:
        children = []
    for child in children:
        try:
            child.terminate()
        except Exception:
            pass
    try:
        proc.terminate()
    except Exception:
        pass
    try:
        gone, alive = psutil.wait_procs([proc] + children, timeout=1.5)
        for p in alive:
            try:
                p.kill()
            except Exception:
                pass
    except Exception:
        pass
    return True


def focus_window(hwnd):
    """Bring a top-level window to the front (restores it when minimized)."""
    if not IS_WINDOWS or not hwnd or not is_window(hwnd):
        return False
    try:
        u = ctypes.windll.user32
        if u.IsIconic(hwnd):
            u.ShowWindow(hwnd, SW_RESTORE)
        u.BringWindowToTop(hwnd)
        return bool(u.SetForegroundWindow(hwnd))
    except Exception:
        return False


def ensure_taskbar_window(hwnd):
    """Force a top-level window into the taskbar / Alt+Tab switcher."""
    if not IS_WINDOWS or not hwnd or not is_window(hwnd):
        return False
    try:
        u = ctypes.windll.user32
        ex = _get_window_long(hwnd, GWL_EXSTYLE)
        new_ex = (ex & ~WS_EX_TOOLWINDOW) | WS_EX_APPWINDOW
        if new_ex != ex:
            _set_window_long(hwnd, GWL_EXSTYLE, new_ex)
            u.SetWindowPos(int(hwnd), 0, 0, 0, 0, 0,
                           SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_FRAMECHANGED)
        return True
    except Exception:
        return False


# --------------------------------------------------------------------------
# Embedded monitor: host widget + one slot per Chrome window
# --------------------------------------------------------------------------
class _EmbedHost(QWidget):
    """Native child widget that hosts one embedded Chrome HWND."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.on_resize = None
        self.setAttribute(Qt.WidgetAttribute.WA_NativeWindow, True)
        self.setAutoFillBackground(True)
        self.setStyleSheet("background: #101010;")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumSize(60, 40)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        cb = self.on_resize
        if callable(cb):
            try:
                cb()
            except Exception:
                pass


class _ChromeSlot(QFrame):
    """One embedded Chrome window (host only; no slot action bar)."""

    def __init__(self, key, title="", status="", on_focus=None, on_reload=None, on_close=None, parent=None):
        super().__init__(parent)
        self.key = key
        self.hwnd = 0
        self.record = None
        self.driver = None
        self._on_focus = on_focus
        self._on_reload = on_reload
        self._on_close = on_close
        self._title = str(title or "").strip() or "Account"
        self._status = str(status or "").strip()
        self.setObjectName("chromeManagerSlot")
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setStyleSheet(
            "QFrame#chromeManagerSlot { background: #1c1c1c; "
            "border: 1px solid #d4af37; border-radius: 0px; }"
        )
        self._fixed_size = (DEFAULT_SLOT_WIDTH, DEFAULT_SLOT_HEIGHT)
        self._flexible = False
        self.set_slot_size(DEFAULT_SLOT_WIDTH, DEFAULT_SLOT_HEIGHT)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.host = _EmbedHost(self)
        self.host.on_resize = self.sync_geometry
        outer.addWidget(self.host, 1)

    # -- sizing ------------------------------------------------------------
    def set_slot_size(self, width, height):
        """Fixed portrait slot size matching the original Chrome window."""
        try:
            w = max(SLOT_MIN_WIDTH, min(SLOT_MAX_WIDTH, int(width)))
            h = max(SLOT_MIN_HEIGHT, min(SLOT_MAX_HEIGHT, int(height)))
        except (TypeError, ValueError):
            return
        self._fixed_size = (w, h)
        if not self._flexible:
            self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            self.setFixedSize(w, h)

    def set_flexible(self, flexible):
        """Focus/maximize mode: let one slot fill the whole grid view."""
        self._flexible = bool(flexible)
        if self._flexible:
            self.setMinimumSize(SLOT_MIN_WIDTH, SLOT_MIN_HEIGHT)
            self.setMaximumSize(16777215, 16777215)
            self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        else:
            w, h = self._fixed_size
            self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            self.setFixedSize(w, h)

    def fixed_size(self):
        return self._fixed_size

    # -- content -----------------------------------------------------------
    def host_hwnd(self):
        try:
            return int(self.host.winId())
        except Exception:
            return 0

    def set_title(self, title):
        self._title = str(title or "").strip() or "Account"
        self.setToolTip(self._title if not self._status else f"{self._title}\n{self._status}")

    def set_status(self, status):
        self._status = str(status or "").strip()
        self.setToolTip(self._title if not self._status else f"{self._title}\n{self._status}")

    # -- embedding ---------------------------------------------------------
    def attach(self, hwnd, driver=None):
        """Embed a Chrome HWND into this slot's host widget."""
        self.hwnd = int(hwnd or 0)
        self.driver = driver
        host = self.host_hwnd()
        if not self.hwnd or not host:
            return False
        self.record = embed_window(self.hwnd, host)
        self.sync_geometry()
        return True

    def sync_geometry(self):
        if self.hwnd and is_window(self.hwnd):
            host = self.host_hwnd()
            if host:
                fill_host(self.hwnd, host)

    def enforce_geometry(self):
        """Re-fit the child Chrome window if it drifted (e.g. Selenium resize)."""
        if not self.hwnd or not is_window(self.hwnd):
            return
        host = self.host_hwnd()
        if not host:
            return
        hr = window_rect(host)
        cr = window_rect(self.hwnd)
        if not hr or not cr:
            return
        if (abs(hr[0] - cr[0]) > 2 or abs(hr[1] - cr[1]) > 2
                or abs(hr[2] - cr[2]) > 2 or abs(hr[3] - cr[3]) > 2):
            fill_host(self.hwnd, host)

    def detach(self, restore=True):
        """Un-embed the Chrome window (restores it back to a desktop window)."""
        rec = self.record
        self.record = None
        if restore and rec:
            unembed_window(rec)
            return True
        return False


TITLEBAR_STYLE = """
QFrame#cmTitleBar {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #2c2a1c, stop:1 #1f1e15);
    border: none;
    border-bottom: 1px solid #d4af37;
    border-top-left-radius: 7px;
    border-top-right-radius: 7px;
    padding: 0px;
}
QLabel#cmTitleText {
    color: #f5d061;
    font-weight: bold;
    font-size: 13px;
    background: transparent;
    border: none;
    padding-left: 4px;
}
QPushButton#cmWinMinBtn, QPushButton#cmWinMaxBtn, QPushButton#cmWinCloseBtn {
    background: transparent;
    border: none;
    border-radius: 4px;
    color: #f5d061;
    font-size: 17px;
    font-weight: bold;
    min-width: 44px;
    max-width: 44px;
    min-height: 30px;
    max-height: 30px;
    padding: 0px;
    text-align: center;
}
QPushButton#cmWinMinBtn:hover, QPushButton#cmWinMaxBtn:hover {
    background: #4a4020;
    color: #fff8e0;
}
QPushButton#cmWinCloseBtn:hover {
    background: #E81123;
    color: #ffffff;
}
QPushButton#cmWinMinBtn:pressed, QPushButton#cmWinMaxBtn:pressed {
    background: #d4af37;
    color: #1a1a1a;
}
QPushButton#cmWinCloseBtn:pressed {
    background: #C50F1F;
    color: #ffffff;
}
"""


class _TitleBar(QFrame):
    """Custom dark/gold title bar: drag to move, double-click = max/restore."""

    HEIGHT = 36
    TITLE_TEXT = "\U0001F5A5\uFE0F Chrome Manager"
    MAX_ICON = "\u25A1"      # single square (normal)
    RESTORE_ICON = "\u2750"  # overlapping squares (maximized)
    MIN_ICON = "\u2014"

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("cmTitleBar")
        self.setFixedHeight(self.HEIGHT)
        self.setStyleSheet(TITLEBAR_STYLE)
        self._press_global = None
        self._press_win = None
        self._dragging = False

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 0, 8, 0)
        layout.setSpacing(6)

        self.title_label = QLabel(self.TITLE_TEXT)
        self.title_label.setObjectName("cmTitleText")
        layout.addWidget(self.title_label)
        layout.addStretch(1)

        self.min_btn = self._make_button(self.MIN_ICON, "Minimize", "cmWinMinBtn")
        self.max_btn = self._make_button(self.MAX_ICON, "Maximize", "cmWinMaxBtn")
        self.close_btn = self._make_button("\u2715", "Close", "cmWinCloseBtn")
        self.min_btn.clicked.connect(self.minimize_window)
        self.max_btn.clicked.connect(self.toggle_maximize)
        self.close_btn.clicked.connect(self.close_window)
        layout.addWidget(self.min_btn)
        layout.addWidget(self.max_btn)
        layout.addWidget(self.close_btn)

    def _make_button(self, text, tip, name):
        btn = QPushButton(text)
        btn.setObjectName(name)
        btn.setToolTip(tip)
        btn.setFixedSize(44, 30)
        btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn.setCursor(Qt.CursorShape.ArrowCursor)
        return btn

    def set_maximized(self, maximized):
        maximized = bool(maximized)
        self.max_btn.setText(self.RESTORE_ICON if maximized else self.MAX_ICON)
        self.max_btn.setToolTip("Restore Down" if maximized else "Maximize")

    def is_max_icon(self):
        return self.max_btn.text() == self.RESTORE_ICON

    def minimize_window(self):
        win = self.window()
        if win is not None:
            win.showMinimized()

    def toggle_maximize(self):
        win = self.window()
        if win is not None and hasattr(win, "toggle_maximize"):
            win.toggle_maximize()

    def close_window(self):
        win = self.window()
        if win is not None:
            win.close()

    def _reset_drag(self):
        self._press_global = None
        self._press_win = None
        self._dragging = False

    def _begin_drag(self, event):
        win = self.window()
        if win is None:
            return
        self._dragging = False
        gpos = event.globalPosition().toPoint()
        is_max = bool(getattr(win, "_maximized", False)) or win.isMaximized() or win.isFullScreen()
        if is_max and hasattr(win, "restore_down"):
            width = max(1, win.width())
            ratio = max(0.0, min(1.0, event.position().x() / float(width)))
            win.restore_down()
            new_x = gpos.x() - int(win.width() * ratio)
            new_y = gpos.y() - int(event.position().y())
            win.move(int(new_x), int(new_y))
        self._press_global = gpos
        self._press_win = win.frameGeometry().topLeft()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._begin_drag(event)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._press_global is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            win = self.window()
            if win is not None:
                delta = event.globalPosition().toPoint() - self._press_global
                if not self._dragging and delta.manhattanLength() >= 4:
                    self._dragging = True
                if self._dragging:
                    win.move(self._press_win + delta)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self._reset_drag()
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        self._reset_drag()
        if event.button() == Qt.MouseButton.LeftButton:
            self.toggle_maximize()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


class ChromeManagerDialog(QDialog):
    """Non-modal monitor popup that embeds the app's Chrome windows in a grid."""

    def __init__(self, parent=None, columns=DEFAULT_COLUMNS, on_geometry_changed=None,
                 slot_size=None, slot_percent=None):
        super().__init__(None)
        self.setWindowTitle("\U0001F5A5\uFE0F Chrome Manager")
        self.setModal(False)
        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowSystemMenuHint
            | Qt.WindowType.WindowMinMaxButtonsHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setMinimumSize(880, 540)
        self.resize(1280, 800)
        self.setMouseTracking(True)
        self.setStyleSheet(
            "QDialog { background-color: #1b1b1b; color: #f0f0f0; }"
            "QLabel { color: #e6e6e6; background: transparent; }"
            "QPushButton { background: #2a2a2a; color: #f0f0f0; border: 1px solid #555; border-radius: 4px; padding: 4px 8px; }"
            "QPushButton:hover { background: #3a3a3a; }"
        )
        self._on_geometry_changed = on_geometry_changed
        self._maximized = False
        self._normal_geometry = None
        self._columns = max(1, min(MAX_COLUMNS, int(columns or DEFAULT_COLUMNS)))
        self._slot_w = DEFAULT_SLOT_WIDTH
        self._slot_h = DEFAULT_SLOT_HEIGHT
        self._slot_pct_w = DEFAULT_SLOT_PCT_W
        self._slot_pct_h = DEFAULT_SLOT_PCT_H
        self._in_slot_apply = False
        if slot_percent is not None:
            try:
                self._slot_pct_w = max(SLOT_PCT_MIN, min(SLOT_PCT_MAX, int(slot_percent[0])))
                self._slot_pct_h = max(SLOT_PCT_MIN, min(SLOT_PCT_MAX, int(slot_percent[1])))
            except (TypeError, ValueError, IndexError):
                pass
        if slot_size is not None:
            try:
                self._slot_w = max(SLOT_MIN_WIDTH, min(SLOT_MAX_WIDTH, int(slot_size[0])))
                self._slot_h = max(SLOT_MIN_HEIGHT, min(SLOT_MAX_HEIGHT, int(slot_size[1])))
            except (TypeError, ValueError, IndexError):
                pass
        self._slots = {}
        self._owners = {}
        self._focused = None
        self._counter = 0
        self._grid_rows = 0
        self._grid_cols = 0

        root = QVBoxLayout(self)
        root.setContentsMargins(RESIZE_MARGIN, RESIZE_MARGIN, RESIZE_MARGIN, RESIZE_MARGIN)
        root.setSpacing(0)

        self._frame = QFrame(self)
        self._frame.setObjectName("cmFrame")
        self._frame.setStyleSheet(
            "QFrame#cmFrame { background-color: #1b1b1b; border: 1px solid #d4af37; "
            "border-radius: 8px; padding: 0px; }"
        )
        outer = QVBoxLayout(self._frame)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self._title_bar = _TitleBar(self._frame)
        outer.addWidget(self._title_bar)

        body = QWidget(self._frame)
        body.setObjectName("cmBody")
        body.setStyleSheet("QWidget#cmBody { background: #1b1b1b; border: none; }")
        layout = QVBoxLayout(body)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(8)

        header = QHBoxLayout()
        self._summary_label = QLabel("\U0001F5A5\uFE0F Chrome Manager \u2014 0 Chrome")
        self._summary_label.setStyleSheet("font-weight: 600;")
        self._summary_label.setVisible(False)
        header.addWidget(self._summary_label)
        header.addStretch()
        self._refresh_btn = QPushButton("\U0001F504 Refresh")
        self._refresh_btn.setToolTip("Re-fit every embedded Chrome window")
        self._refresh_btn.clicked.connect(self.refresh)
        self._refresh_btn.setVisible(False)
        header.addWidget(self._refresh_btn)
        layout.addLayout(header)

        self._scroll = QScrollArea(body)
        self._scroll.setWidgetResizable(False)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setStyleSheet(
            "QScrollArea { background: #141414; border: none; }"
            "QScrollBar:vertical { background: #1a1a1a; width: 12px; margin: 0px; border: none; border-radius: 6px; }"
            "QScrollBar::handle:vertical { background: #4a4020; min-height: 28px; border-radius: 5px; margin: 2px; }"
            "QScrollBar::handle:vertical:hover { background: #d4af37; }"
            "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; background: none; border: none; }"
            "QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: #1a1a1a; }"
            "QScrollBar:horizontal { background: #1a1a1a; height: 12px; margin: 0px; border: none; border-radius: 6px; }"
            "QScrollBar::handle:horizontal { background: #4a4020; min-width: 28px; border-radius: 5px; margin: 2px; }"
            "QScrollBar::handle:horizontal:hover { background: #d4af37; }"
            "QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0px; background: none; border: none; }"
            "QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal { background: #1a1a1a; }"
            "QAbstractScrollArea::corner { background: #141414; border: none; }"
        )
        self._container = QWidget()
        self._container.setStyleSheet("background: #141414;")
        self._grid = QGridLayout(self._container)
        self._grid.setSpacing(0)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self._scroll.setWidget(self._container)
        self._scroll.viewport().setStyleSheet("background: #141414;")
        self._scroll.installEventFilter(self)
        layout.addWidget(self._scroll, 1)

        self._empty_label = QLabel("Waiting for Chrome windows...")
        self._empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty_label.setStyleSheet("color: #9a9a9a; padding: 24px;")
        layout.addWidget(self._empty_label)

        outer.addWidget(body, 1)
        root.addWidget(self._frame, 1)

        self._timer = QTimer(self)
        self._timer.setInterval(WATCH_MS)
        self._timer.timeout.connect(self._tick)

        self._geom_timer = QTimer(self)
        self._geom_timer.setSingleShot(True)
        self._geom_timer.setInterval(600)
        self._geom_timer.timeout.connect(self._notify_geometry)

        self._update_summary()

    # -- window management (title bar, maximize/restore, geometry) ---------
    def _is_maximized(self):
        return bool(self._maximized) or self.isMaximized() or self.isFullScreen()

    def toggle_maximize(self):
        if self._is_maximized():
            self.restore_down()
        else:
            self.maximize_to_screen()

    def maximize_to_screen(self):
        if self.isMaximized() or self.isFullScreen():
            self.showNormal()
        if not self._maximized:
            self._normal_geometry = self.geometry()
        self._maximized = True
        screen = None
        try:
            screen = self.screen() or QApplication.primaryScreen()
        except Exception:
            screen = None
        if screen is not None:
            self.setGeometry(screen.availableGeometry())
        self._title_bar.set_maximized(True)
        self._sync_all_geometry()
        self._notify_geometry(immediate=True)

    def restore_down(self):
        if self.isMaximized() or self.isFullScreen():
            self.showNormal()
        was_maximized = self._maximized
        self._maximized = False
        geo = self._normal_geometry
        if geo is not None and was_maximized:
            self.setGeometry(geo)
        self._title_bar.set_maximized(False)
        self._sync_all_geometry()
        self._notify_geometry(immediate=True)

    def geometry_state(self):
        if self._maximized:
            geo = self._normal_geometry or QRect(100, 100, 1280, 800)
        elif self.isMaximized() or self.isFullScreen():
            geo = self.normalGeometry()
        else:
            geo = self.geometry()
        return {
            "x": int(geo.x()), "y": int(geo.y()),
            "w": int(geo.width()), "h": int(geo.height()),
            "maximized": bool(self._is_maximized()),
        }

    def restore_geometry(self, state):
        if not isinstance(state, dict):
            return False
        try:
            w = max(self.minimumWidth(), int(state.get("w", 1280)))
            h = max(self.minimumHeight(), int(state.get("h", 800)))
            x = int(state.get("x", 100))
            y = int(state.get("y", 100))
        except (TypeError, ValueError):
            return False
        geo = self._clamp_to_screen(QRect(x, y, w, h))
        self._normal_geometry = geo
        self._maximized = False
        self.setGeometry(geo)
        self._title_bar.set_maximized(False)
        if state.get("maximized"):
            self.maximize_to_screen()
        return True

    @staticmethod
    def _clamp_to_screen(geo):
        screens = []
        try:
            screens = QApplication.screens() or []
        except Exception:
            screens = []
        for scr in screens:
            area = scr.availableGeometry()
            inter = area.intersected(geo)
            if inter.width() >= 80 and inter.height() >= 40:
                x = min(max(geo.x(), area.x() - geo.width() + 120), area.right() - 120)
                y = min(max(geo.y(), area.y()), area.bottom() - 40)
                return QRect(int(x), int(y), int(geo.width()), int(geo.height()))
        primary = None
        try:
            primary = QApplication.primaryScreen()
        except Exception:
            primary = None
        if primary is None:
            return geo
        area = primary.availableGeometry()
        w = max(420, min(geo.width(), area.width()))
        h = max(300, min(geo.height(), area.height()))
        return QRect(area.x() + (area.width() - w) // 2, area.y() + (area.height() - h) // 2, w, h)

    def _schedule_geometry_notify(self):
        if self._on_geometry_changed is None:
            return
        try:
            self._geom_timer.start()
        except Exception:
            pass

    def _notify_geometry(self, immediate=False):
        if self._on_geometry_changed is None:
            return
        try:
            state = self.geometry_state()
        except Exception:
            return
        try:
            self._on_geometry_changed(state)
        except Exception:
            pass

    def _ensure_taskbar(self):
        try:
            ensure_taskbar_window(int(self.winId()))
        except Exception:
            pass

    # -- frameless window resize (edge grab band) --------------------------
    def _edges_at(self, pos):
        edges = Qt.Edge(0)
        m = RESIZE_MARGIN
        if pos.x() <= m:
            edges |= Qt.Edge.LeftEdge
        elif pos.x() >= self.width() - m:
            edges |= Qt.Edge.RightEdge
        if pos.y() <= m:
            edges |= Qt.Edge.TopEdge
        elif pos.y() >= self.height() - m:
            edges |= Qt.Edge.BottomEdge
        return edges

    @staticmethod
    def _cursor_for_edges(edges):
        left = bool(edges & Qt.Edge.LeftEdge)
        right = bool(edges & Qt.Edge.RightEdge)
        top = bool(edges & Qt.Edge.TopEdge)
        bottom = bool(edges & Qt.Edge.BottomEdge)
        if (left and top) or (right and bottom):
            return Qt.CursorShape.SizeFDiagCursor
        if (right and top) or (left and bottom):
            return Qt.CursorShape.SizeBDiagCursor
        if left or right:
            return Qt.CursorShape.SizeHorCursor
        if top or bottom:
            return Qt.CursorShape.SizeVerCursor
        return None

    def mouseMoveEvent(self, event):
        if not self._is_maximized() and event.buttons() == Qt.MouseButton.NoButton:
            cursor = self._cursor_for_edges(self._edges_at(event.position().toPoint()))
            if cursor is not None:
                self.setCursor(cursor)
            else:
                self.unsetCursor()
        super().mouseMoveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and not self._is_maximized():
            edges = self._edges_at(event.position().toPoint())
            if edges:
                handle = self.windowHandle()
                if handle is not None:
                    try:
                        handle.startSystemResize(edges)
                        event.accept()
                        return
                    except Exception:
                        pass
        super().mousePressEvent(event)

    def leaveEvent(self, event):
        self.unsetCursor()
        super().leaveEvent(event)

    # -- geometry / columns ------------------------------------------------
    def set_columns(self, columns):
        try:
            cols = max(1, min(MAX_COLUMNS, int(columns)))
        except (TypeError, ValueError):
            return
        if cols != self._columns:
            self._columns = cols
            self.reflow()
            self._update_summary()

    def columns(self):
        return self._columns

    def set_slot_size(self, width, height):
        """Set the fixed portrait size of every embedded Chrome slot."""
        try:
            w = max(SLOT_MIN_WIDTH, min(SLOT_MAX_WIDTH, int(width)))
            h = max(SLOT_MIN_HEIGHT, min(SLOT_MAX_HEIGHT, int(height)))
        except (TypeError, ValueError):
            return
        if (w, h) == (self._slot_w, self._slot_h):
            return
        self._slot_w, self._slot_h = w, h
        for slot in self._slots.values():
            slot.set_slot_size(w, h)
        self.reflow()
        self._sync_all_geometry()

    def slot_size(self):
        return self._slot_w, self._slot_h

    def set_slot_percent(self, width_pct, height_pct):
        """Store percentage metadata without auto-fitting slot pixel size."""
        try:
            self._slot_pct_w = max(SLOT_PCT_MIN, min(SLOT_PCT_MAX, int(width_pct)))
            self._slot_pct_h = max(SLOT_PCT_MIN, min(SLOT_PCT_MAX, int(height_pct)))
        except (TypeError, ValueError):
            return

    def slot_percent(self):
        return self._slot_pct_w, self._slot_pct_h

    def _apply_slot_percent(self):
        """Auto-fit is intentionally disabled; slots keep their fixed size."""
        return

    def has_slots(self):
        return bool(self._slots)

    def slot_keys(self):
        return list(self._slots.keys())

    def slot_for_owner(self, owner):
        return [key for key, own in self._owners.items() if own == owner]

    def slot(self, key):
        return self._slots.get(key)

    def _match_keys(self, owner_or_key):
        if owner_or_key in self._slots:
            return [owner_or_key]
        return [key for key, own in self._owners.items() if own == owner_or_key]

    # -- add / update ------------------------------------------------------
    def add_slot(self, owner, hwnd=None, driver=None, title="", status=""):
        """Embed a Chrome window as a new grid slot. Returns the slot key."""
        owner = str(owner or "chrome")
        try:
            hwnd = int(hwnd or 0)
        except (TypeError, ValueError):
            hwnd = 0
        if not hwnd or not is_window(hwnd):
            return None
        self._counter += 1
        key = f"{owner}#{self._counter}"
        slot = _ChromeSlot(
            key, title, status,
            self._on_slot_focus, self._on_slot_reload, self._on_slot_close,
            self._container,
        )
        slot.set_slot_size(self._slot_w, self._slot_h)
        self._slots[key] = slot
        self._owners[key] = owner
        slot.attach(hwnd, driver)
        self._grid.addWidget(slot)
        self.reflow()
        self._update_summary()
        return key

    def update_status(self, owner_or_key, status):
        for key in self._match_keys(owner_or_key):
            slot = self._slots.get(key)
            if slot is not None:
                slot.set_status(status)

    def set_title(self, owner_or_key, title):
        for key in self._match_keys(owner_or_key):
            slot = self._slots.get(key)
            if slot is not None:
                slot.set_title(title)

    # -- remove / release --------------------------------------------------
    def remove_slot(self, key, restore=True, close_chrome=False):
        slot = self._slots.pop(key, None)
        if slot is None:
            return False
        self._owners.pop(key, None)
        if self._focused == key:
            self._focused = None
        if close_chrome:
            self._close_chrome(slot)
        elif restore:
            try:
                slot.detach(restore=True)
            except Exception:
                pass
        try:
            self._grid.removeWidget(slot)
            slot.setParent(None)
            slot.deleteLater()
        except Exception:
            pass
        slot.hwnd = 0
        self.reflow()
        self._update_summary()
        return True

    def remove_owner(self, owner, restore=True, close_chrome=False):
        removed = 0
        for key in list(self.slot_for_owner(owner)):
            if self.remove_slot(key, restore=restore, close_chrome=close_chrome):
                removed += 1
        return removed

    def release_all(self, restore=True):
        for key in list(self._slots.keys()):
            self.remove_slot(key, restore=restore, close_chrome=False)

    def kill_all(self):
        count = 0
        for key in list(self._slots.keys()):
            slot = self._slots.get(key)
            if slot is None:
                continue
            hwnd = slot.hwnd
            driver = slot.driver
            slot.record = None
            pid = 0
            try:
                if hwnd and is_window(hwnd):
                    pid = window_pid(hwnd)
            except Exception:
                pid = 0
            if pid and pid != os.getpid():
                try:
                    threading.Thread(target=kill_pid_tree, args=(pid,), daemon=True).start()
                except Exception:
                    pass
            if driver is not None:
                try:
                    threading.Thread(target=self._quit_driver_bg, args=(driver,), daemon=True).start()
                except Exception:
                    pass
            self.remove_slot(key, restore=False, close_chrome=False)
            count += 1
        return count

    @staticmethod
    def _quit_driver_bg(driver):
        try:
            driver.quit()
        except Exception:
            pass

    @staticmethod
    def _refresh_driver_bg(driver):
        try:
            driver.refresh()
        except Exception:
            pass

    def _close_chrome(self, slot):
        hwnd = slot.hwnd
        driver = slot.driver
        try:
            slot.detach(restore=True)
        except Exception:
            pass
        pid = 0
        try:
            if hwnd and is_window(hwnd):
                pid = window_pid(hwnd)
        except Exception:
            pid = 0
        if driver is not None:
            threading.Thread(target=self._quit_driver_bg, args=(driver,), daemon=True).start()
        if hwnd and is_window(hwnd):
            threading.Thread(target=self._force_close_bg, args=(hwnd, pid), daemon=True).start()

    @staticmethod
    def _force_close_bg(hwnd, pid):
        try:
            close_window(hwnd)
        except Exception:
            pass
        deadline = time.time() + 2.5
        while time.time() < deadline:
            if not is_window(hwnd):
                return
            time.sleep(0.2)
        if pid and pid != os.getpid():
            kill_pid_tree(pid)

    # -- layout ------------------------------------------------------------
    def reflow(self):
        """Lay fixed (282x460) slots in the grid (focused slot fills the view)."""
        cols = self._columns
        if self._focused and self._focused in self._slots:
            focused = self._slots[self._focused]
            for slot in self._slots.values():
                if slot is focused:
                    slot.set_flexible(True)
                    self._grid.addWidget(slot, 0, 0, 1, cols)
                    slot.setVisible(True)
                else:
                    slot.set_flexible(False)
                    slot.setVisible(False)
            for r in range(self._grid_rows):
                self._grid.setRowStretch(r, 1 if r == 0 else 0)
            for c in range(self._grid_cols):
                self._grid.setColumnStretch(c, 1 if c < cols else 0)
            self._grid_rows = 1
            self._grid_cols = cols
            self._container.resize(self._scroll.viewport().size())
            QTimer.singleShot(0, self._sync_all_geometry)
            return
        keys = list(self._slots.keys())
        for i, key in enumerate(keys):
            slot = self._slots[key]
            slot.set_flexible(False)
            slot.setVisible(True)
            self._grid.addWidget(slot, i // cols, i % cols)
        rows = max(1, (len(keys) + cols - 1) // cols)
        for r in range(max(rows, self._grid_rows)):
            self._grid.setRowStretch(r, 0)
        for c in range(max(cols, self._grid_cols)):
            self._grid.setColumnStretch(c, 0)
        self._grid_rows = rows
        self._grid_cols = cols
        spacing = self._grid.spacing()
        margins = self._grid.contentsMargins()
        total_w = (margins.left() + margins.right()
                   + cols * self._slot_w + max(0, cols - 1) * spacing)
        total_h = (margins.top() + margins.bottom()
                   + rows * self._slot_h + max(0, rows - 1) * spacing)
        self._container.resize(max(total_w, self._scroll.viewport().width()),
                               max(total_h, self._scroll.viewport().height()))
        QTimer.singleShot(0, self._sync_all_geometry)

    def _sync_all_geometry(self):
        for slot in list(self._slots.values()):
            try:
                slot.sync_geometry()
            except Exception:
                pass

    def refresh(self):
        for key in list(self._slots.keys()):
            slot = self._slots.get(key)
            if slot is None:
                continue
            if slot.hwnd and not is_window(slot.hwnd):
                self.remove_slot(key, restore=False)
            else:
                slot.sync_geometry()
        self.reflow()
        self._update_summary()

    def _tick(self):
        if not self.isVisible():
            return
        for key in list(self._slots.keys()):
            slot = self._slots.get(key)
            if slot is None:
                continue
            if slot.hwnd and not is_window(slot.hwnd):
                self.remove_slot(key, restore=False)
            else:
                slot.enforce_geometry()
        self._update_summary()

    def _update_summary(self):
        n = len(self._slots)
        self._summary_label.setText(
            f"\U0001F5A5\uFE0F Chrome Manager \u2014 {n} Chrome session(s) \u00B7 {self._columns} col"
        )
        self._empty_label.setVisible(n == 0)
        self._scroll.setVisible(n > 0)

    # -- slot buttons ------------------------------------------------------
    def _on_slot_focus(self, key):
        self._focused = None if self._focused == key else key
        self.reflow()

    def _on_slot_reload(self, key):
        slot = self._slots.get(key)
        if slot is None:
            return
        driver = slot.driver
        if driver is not None:
            threading.Thread(target=self._refresh_driver_bg, args=(driver,), daemon=True).start()
        elif slot.hwnd and is_window(slot.hwnd):
            focus_window(slot.hwnd)

    def _on_slot_close(self, key):
        self.remove_slot(key, close_chrome=True)

    # -- lifecycle ---------------------------------------------------------
    def showEvent(self, event):
        super().showEvent(event)
        self._ensure_taskbar()
        self._title_bar.set_maximized(self._is_maximized())
        self._timer.start()
        QTimer.singleShot(0, self.refresh)

    def hideEvent(self, event):
        self._timer.stop()
        super().hideEvent(event)

    def closeEvent(self, event):
        self.release_all(restore=True)
        self._timer.stop()
        try:
            self._geom_timer.stop()
        except Exception:
            pass
        self._notify_geometry()
        super().closeEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        QTimer.singleShot(0, self._sync_all_geometry)
        self._schedule_geometry_notify()

    def eventFilter(self, obj, event):
        return super().eventFilter(obj, event)

    def moveEvent(self, event):
        super().moveEvent(event)
        self._schedule_geometry_notify()

    def changeEvent(self, event):
        super().changeEvent(event)
        try:
            if event.type() == QEvent.Type.WindowStateChange:
                self._title_bar.set_maximized(self._is_maximized())
                QTimer.singleShot(0, self._sync_all_geometry)
        except Exception:
            pass

    def stop(self):
        self._timer.stop()