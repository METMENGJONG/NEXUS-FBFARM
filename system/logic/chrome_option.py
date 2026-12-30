import ctypes
import json
import os
import sys
import time
from ctypes import wintypes

from selenium.webdriver.chrome.options import Options

from system.logic.ip_geo import get_ip_geo


def _is_frozen():
    return bool(getattr(sys, "frozen", False) or globals().get("__compiled__"))


def _app_base_dir():
    if _is_frozen():
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


BASE_DIR = _app_base_dir()
CONFIG_FILE = os.path.join(BASE_DIR, "config", "setting.json")

WINDOW_WIDTH = 390
WINDOW_HEIGHT = 825
DEFAULT_GAP_X = 5
DEFAULT_GAP_Y = 5
DEFAULT_MIN_WINDOW_WIDTH = 500
DEFAULT_TASKBAR_H = 40
DEFAULT_FIT_MODE = "grid"
DEFAULT_SCALE_FACTOR = "0.7"
DEFAULT_GRID_COLUMNS = 4

_DRIVER_HWNDS = {}
_DPI_SCALE = 1.0


class RECT(ctypes.Structure):
    _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG),
                ("right", wintypes.LONG), ("bottom", wintypes.LONG)]


def _enable_dpi_awareness():
    if os.name != "nt":
        return False
    try:
        if ctypes.windll.user32.SetProcessDpiAwarenessContext(-4):
            return True
    except Exception:
        pass
    try:
        if ctypes.windll.shcore.SetProcessDpiAwareness(2) == 0:
            return True
    except Exception:
        pass
    try:
        return bool(ctypes.windll.user32.SetProcessDPIAware())
    except Exception:
        return False


_DPI_AWARE = _enable_dpi_awareness()


def get_chrome_option(key=None, default=None):
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            cfg = json.load(f)
        options = cfg.get("chrome_option", {})
        if key is None:
            return options
        return options.get(key, default)
    except Exception:
        return default


def build_chrome_options(user_data_dir, ua=None, lang=None, timezone=None,
                         scale_factor=DEFAULT_SCALE_FACTOR, proxy=None, geolocation=None,
                         webgl_renderer=None, webgl_vendor=None,
                         extra_args=None, prefs=None):
    options = Options()
    options.page_load_strategy = "eager"
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument(f"--user-data-dir={user_data_dir}")
    options.add_argument("--no-first-run")
    options.add_argument("--disable-blink-features=AutomationControlled")
    options.add_experimental_option("detach", True)
    options.add_experimental_option("excludeSwitches", ["enable-automation"])
    options.add_experimental_option("useAutomationExtension", False)

    geo = get_ip_geo()
    lang = lang or (geo or {}).get("locale")
    timezone = timezone or (geo or {}).get("timezone")
    geolocation = geolocation or (
        f"{geo['latitude']},{geo['longitude']},{geo.get('accuracy', 50)}" if geo else None
    )

    if ua:
        options.add_argument(f"--user-agent={ua}")
    if lang:
        options.add_argument(f"--lang={lang}")
    if timezone:
        options.add_argument(f"--timezone={timezone}")
    if geolocation:
        # Format: "latitude,longitude,accuracy" (accuracy is optional)
        options.add_argument(f"--geolocation-override={geolocation}")
    use_gl = (f"--use-gl={webgl_renderer}"
              if webgl_renderer in ['desktop', 'egl', 'swiftshader'] else None)
    if use_gl:
        options.add_argument(use_gl)
    if webgl_vendor:
        # Set WebGL vendor via command line
        options.add_argument(f"--webgl-vendor={webgl_vendor}")
    if proxy:
        options.add_argument(f"--proxy-server={proxy}")

    options.add_argument("--window-position=0,0")
    options.add_argument(f"--window-size={WINDOW_WIDTH},{WINDOW_HEIGHT}")
    options.add_argument(f"--force-device-scale-factor={scale_factor}")
    options.add_argument("--disable-notifications")
    options.add_argument("--disable-gpu")
    options.add_argument("--disable-web-security")
    options.add_argument("--disable-infobars")
    options.add_argument("--popup-blocking")
    options.add_argument("--ignore-certificate-errors")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--disable-extensions")

    if extra_args:
        use_gl_seen = bool(use_gl)
        seen_args = set(options.arguments)
        for arg in extra_args:
            if arg.startswith("--use-gl="):
                if use_gl_seen:
                    continue
                use_gl_seen = True
            if arg in seen_args:
                continue
            seen_args.add(arg)
            options.add_argument(arg)

    if prefs:
        options.add_experimental_option("prefs", prefs)

    return options


def _win32_work_area():
    if os.name != "nt":
        return None
    work = RECT()
    ok = ctypes.windll.user32.SystemParametersInfoW(
        0x0030, ctypes.sizeof(work), ctypes.byref(work), 0)
    if not ok:
        return None
    w, h = work.right - work.left, work.bottom - work.top
    return (work.left, work.top, w, h) if w > 0 and h > 0 else None


def _win32_metrics():
    if os.name != "nt":
        return "win32=unavailable"
    u = ctypes.windll.user32
    virtual = (u.GetSystemMetrics(76), u.GetSystemMetrics(77),
               u.GetSystemMetrics(78), u.GetSystemMetrics(79))
    return (f"dpi_aware={_DPI_AWARE} GetSystemMetrics_VIRTUAL={virtual} "
            f"SPI_GETWORKAREA={_win32_work_area()}")


def _work_areas(driver, monitor_index=0):
    global _DPI_SCALE
    try:
        from PySide6.QtWidgets import QApplication
        screens = QApplication.screens()
        if screens:
            areas = []
            for screen in screens:
                try:
                    scale = float(screen.devicePixelRatio()) if _DPI_AWARE else 1.0
                except Exception:
                    scale = 1.0
                _DPI_SCALE = scale if scale > 0 else 1.0
                try:
                    geom = screen.availableGeometry()
                    if geom.width() > 0 and geom.height() > 0:
                        areas.append(tuple(int(round(v * scale)) for v in
                                           (geom.x(), geom.y(), geom.width(), geom.height())))
                        continue
                except Exception:
                    pass
                geom = screen.geometry()
                areas.append(tuple(int(round(v * scale)) for v in
                                   (geom.x(), geom.y(), geom.width(),
                                    max(1, geom.height() - DEFAULT_TASKBAR_H))))
            idx = max(0, int(monitor_index))
            if idx >= len(areas):
                idx = 0
            return areas[idx:] + areas[:idx]
    except Exception:
        pass
    win32_area = _win32_work_area()
    if win32_area:
        return [win32_area]
    try:
        w = int(driver.execute_script("return screen.availWidth") or 0)
        h = int(driver.execute_script("return screen.availHeight") or 0)
        if w > 0 and h > 0:
            return [(0, 0, w, h)]
        w = int(driver.execute_script("return screen.width") or 0)
        h = int(driver.execute_script("return screen.height") or 0)
        return [(0, 0, w or 1920, max(1, (h or 1080) - DEFAULT_TASKBAR_H))]
    except Exception:
        return [(0, 0, 1920, 1080 - DEFAULT_TASKBAR_H)]


def _driver_token(driver):
    return f"__tiling_{id(driver):x}__"


def _tag_driver_title(driver):
    token = _driver_token(driver)
    try:
        original = driver.title
        driver.execute_script("document.title = arguments[0]", f"{original} {token}")
        return original, token
    except Exception:
        return "", token


def _restore_driver_title(driver, original):
    if original is None:
        return
    try:
        driver.execute_script("document.title = arguments[0]", original)
    except Exception:
        pass


def _enum_chrome_windows():
    if os.name != "nt":
        return []
    user32 = ctypes.windll.user32
    windows = []
    EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def callback(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        cls = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, cls, 256)
        if cls.value != "Chrome_WidgetWin_1":
            return True
        rect = RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return True
        w, h = rect.right - rect.left, rect.bottom - rect.top
        if w <= 0 or h <= 0 or rect.left <= -10000 or rect.top <= -10000:
            return True
        title_buf = ctypes.create_unicode_buffer(512)
        user32.GetWindowTextW(hwnd, title_buf, 512)
        windows.append((hwnd, (rect.left, rect.top, w, h), title_buf.value))
        return True

    user32.EnumWindows(EnumWindowsProc(callback), 0)
    return windows


def _get_hwnd_rect(hwnd):
    rect = RECT()
    if not ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return None
    return (rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top)


def _find_chrome_hwnd(driver, token=None):
    key = id(driver)
    hwnd = _DRIVER_HWNDS.get(key)
    if hwnd is not None:
        rect = _get_hwnd_rect(hwnd)
        if rect:
            return hwnd, rect, ""
        _DRIVER_HWNDS.pop(key, None)
    token = (token or _driver_token(driver)).lower()
    for _ in range(6):
        for candidate, rect, title in _enum_chrome_windows():
            if token in title.lower():
                _DRIVER_HWNDS[key] = candidate
                return candidate, rect, title
        time.sleep(0.05)
    return None


def _driver_window_rect(driver, token=None):
    driver_rect = None
    try:
        rect = driver.get_window_rect()
        if rect and rect.get("width", 0) > 0:
            driver_rect = (rect["x"], rect["y"], rect["width"], rect["height"])
    except Exception:
        pass
    found = _find_chrome_hwnd(driver, token)
    if found:
        hwnd, win32_rect, title = found
        actual_w = max(driver_rect[2], win32_rect[2]) if driver_rect else win32_rect[2]
        return actual_w, hwnd, win32_rect, title, driver_rect
    actual_w = driver_rect[2] if driver_rect else 0
    return actual_w, None, None, "", driver_rect


def _apply_window_rect(driver, x, y, w, h):
    try:
        driver.set_window_rect(x=x, y=y, width=w, height=h)
        return
    except Exception:
        pass
    driver.set_window_size(w, h)
    driver.set_window_position(x, y)


def _log_placement(slot, cols, requested, monitor_rect, detail, driver=None, token=None):
    x, y, w, h = requested
    actual_w, hwnd, win32_rect, title, driver_rect = (
        _driver_window_rect(driver, token) if driver is not None else (0, None, None, "", None))
    win32_str = (f"hwnd=0x{hwnd:X} rect={win32_rect} title={title!r}"
                 if hwnd is not None else "no Chrome_WidgetWin_1 found")
    print(f"[tiling] slot={slot} cols={cols} {detail} actual_width={actual_w}", flush=True)
    print(f"  requested=(x={x}, y={y}, width={w}, height={h})", flush=True)
    print(f"  driver_rect={driver_rect}", flush=True)
    print(f"  win32_GetWindowRect={win32_str}", flush=True)
    print(f"  monitor_work_area={monitor_rect} | dpi_scale={_DPI_SCALE} | {_win32_metrics()}", flush=True)


def _chrome_dsf():
    """Device scale factor Chrome was launched with (--force-device-scale-factor)."""
    try:
        dsf = float(get_chrome_option("scale_factor", DEFAULT_SCALE_FACTOR) or 1.0)
    except (TypeError, ValueError):
        dsf = 1.0
    return dsf if 0.3 <= dsf <= 3.0 else 1.0


def _window_layout(slot, cols, win_w, win_h, gap_x, gap_y, area, chrome_dsf=None):
    """Compute the window rect for a grid slot, guaranteed inside the monitor.

    Chrome's window bounds are DIPs: with --force-device-scale-factor the physical
    size is ``dip * dsf``. The monitor work area is physical pixels, so it is
    converted to DIP space before the grid is applied; the slot wraps inside the
    monitor instead of drifting off-screen (which made browsers "invisible" for
    larger table rows).
    """
    dsf = float(chrome_dsf) if chrome_dsf else _chrome_dsf()
    if not (0.3 <= dsf <= 3.0):
        dsf = 1.0
    monitor_x, monitor_y, mon_w, mon_h = area
    mon_x_dip = monitor_x / dsf
    mon_y_dip = monitor_y / dsf
    mon_w_dip = mon_w / dsf
    mon_h_dip = mon_h / dsf

    # Shrink oversized windows so they always fit inside the work area.
    if mon_w_dip > 300 and win_w > mon_w_dip - 2 * gap_x:
        win_w = max(200, int(mon_w_dip - 2 * gap_x))
    if mon_h_dip > 300 and win_h > mon_h_dip - 2 * gap_y:
        win_h = max(200, int(mon_h_dip - 2 * gap_y))

    # Chrome adds its own frame/border beyond the requested width (~24 DIP), so the
    # column stride must include it - otherwise neighbouring windows overlap.
    frame_dip = 24
    step_x = win_w + frame_dip + gap_x
    step_y = win_h + gap_y
    max_cols = max(1, int((mon_w_dip + gap_x) // step_x))
    max_rows = max(1, int((mon_h_dip + gap_y) // step_y))
    cols_eff = max(1, min(cols, max_cols))
    per_page = max(1, cols_eff * max_rows)
    within = slot % per_page
    col = within % cols_eff
    row = within // cols_eff
    x = mon_x_dip + gap_x + col * step_x
    y = mon_y_dip + gap_y + row * step_y
    x = max(mon_x_dip, min(x, mon_x_dip + mon_w_dip - (win_w + frame_dip)))
    y = max(mon_y_dip, min(y, mon_y_dip + mon_h_dip - win_h))
    return int(round(x)), int(round(y)), win_w, win_h, dsf


def position_window(driver, idx, grid_columns=DEFAULT_GRID_COLUMNS, monitor_index=0,
                    fit_mode=None, min_window_width=None, gap_x=DEFAULT_GAP_X,
                    gap_y=DEFAULT_GAP_Y, debug=None, chrome_dsf=None):
    cols = max(1, min(20, int(grid_columns)))
    slot = max(0, int(idx))
    if min_window_width is None:
        min_window_width = get_chrome_option("min_window_width", DEFAULT_MIN_WINDOW_WIDTH)
    win_w = max(WINDOW_WIDTH, DEFAULT_MIN_WINDOW_WIDTH, int(min_window_width))
    win_h = WINDOW_HEIGHT
    gap_x = max(0, int(gap_x))
    gap_y = max(0, int(gap_y))

    area = _work_areas(driver, monitor_index)[0]
    x, y, win_w, win_h, dsf = _window_layout(slot, cols, win_w, win_h, gap_x, gap_y, area, chrome_dsf)

    if debug is None:
        debug = bool(get_chrome_option("debug_tiling", False)) or os.environ.get("FB_TILING_DEBUG") == "1"

    original = None
    token = None
    if debug:
        original, token = _tag_driver_title(driver)
    _apply_window_rect(driver, x, y, win_w, win_h)
    if debug:
        _log_placement(slot, cols,
                       (x, y, win_w, win_h), area,
                       f"stride={win_w + gap_x} dsf={dsf}", driver, token)
        _restore_driver_title(driver, original)
