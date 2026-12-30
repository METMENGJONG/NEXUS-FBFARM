import json
import os
import re
import ssl
import subprocess
import sys
import urllib.request
import zipfile
import io
import shutil
import winreg


def _is_frozen():
    return bool(getattr(sys, "frozen", False) or globals().get("__compiled__"))


def _app_base_dir():
    if _is_frozen():
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def _resource_base_dir():
    return os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


APP_BASE_DIR = _app_base_dir()
RESOURCE_BASE_DIR = _resource_base_dir()
DRIVER_DIR = os.path.join(APP_BASE_DIR, "system", "driver")
RESOURCE_DRIVER_DIR = os.path.join(RESOURCE_BASE_DIR, "system", "driver")
DRIVER_PATH = os.path.join(DRIVER_DIR, "chromedriver.exe")
RESOURCE_DRIVER_PATH = os.path.join(RESOURCE_DRIVER_DIR, "chromedriver.exe")


def _ssl_ctx():
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


def _driver_path_for_read():
    for p in (DRIVER_PATH, RESOURCE_DRIVER_PATH):
        if p and os.path.exists(p):
            return p
    return DRIVER_PATH


def get_version():
    path = _driver_path_for_read()
    if not os.path.exists(path):
        return None
    try:
        result = subprocess.run(
            [path, "--version"],
            capture_output=True, text=True, timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        output = (result.stdout or "").strip() or (result.stderr or "").strip()
        match = re.search(r"ChromeDriver\s+(\S+)", output)
        return match.group(1) if match else (output or None)
    except Exception:
        return None


def _get_chrome_version():
    candidates = [
        os.path.join(os.environ.get("PROGRAMFILES", r"C:\Program Files"), "Google", "Chrome", "Application", "chrome.exe"),
        os.path.join(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"), "Google", "Chrome", "Application", "chrome.exe"),
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Google", "Chrome", "Application", "chrome.exe"),
    ]
    for path in candidates:
        if os.path.exists(path):
            try:
                result = subprocess.run(
                    [path, "--version"],
                    capture_output=True, text=True, timeout=10,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                out = ((result.stdout or "") + " " + (result.stderr or "")).strip()
                m = re.search(r"(\d+\.\d+\.\d+\.\d+)", out)
                if m:
                    return m.group(1)
            except Exception:
                pass
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Google\Chrome\BLBeacon") as k:
            v, _ = winreg.QueryValueEx(k, "version")
            if v:
                return str(v)
    except Exception:
        pass
    return None


def _fetch_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30, context=_ssl_ctx()) as resp:
        return json.loads(resp.read().decode())


def _resolve_download_url(chrome_version):
    if chrome_version:
        major = chrome_version.split(".")[0]
        try:
            data = _fetch_json("https://googlechromelabs.github.io/chrome-for-testing/latest-versions-per-milestone-with-downloads.json")
            milestone = data.get("milestones", {}).get(str(major), {})
            downloads = milestone.get("downloads", {}).get("chromedriver", [])
            win64 = next((d for d in downloads if d.get("platform") == "win64"), None)
            if win64:
                return win64["url"], milestone.get("version")
        except Exception:
            pass
    data = _fetch_json("https://googlechromelabs.github.io/chrome-for-testing/last-known-good-versions-with-downloads.json")
    stable = data.get("channels", {}).get("Stable", {})
    downloads = stable.get("downloads", {}).get("chromedriver", [])
    win64 = next((d for d in downloads if d.get("platform") == "win64"), None)
    if not win64:
        raise Exception("No win64 ChromeDriver download found")
    return win64["url"], stable.get("version")


def update(force=False):
    chrome_version = _get_chrome_version()
    current = get_version()

    driver_url, target_version = _resolve_download_url(chrome_version)
    if not force and current and target_version and (current == target_version or current.startswith(target_version)):
        return current

    req = urllib.request.Request(driver_url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=120, context=_ssl_ctx()) as resp:
        zip_data = resp.read()

    os.makedirs(DRIVER_DIR, exist_ok=True)
    tmp_path = os.path.join(DRIVER_DIR, "chromedriver.exe.tmp")
    with zipfile.ZipFile(io.BytesIO(zip_data)) as zf:
        member = next((n for n in zf.namelist() if n.endswith("chromedriver.exe")), None)
        if not member:
            raise Exception("chromedriver.exe not found in zip")
        with zf.open(member) as src, open(tmp_path, "wb") as dst:
            shutil.copyfileobj(src, dst)
    os.replace(tmp_path, DRIVER_PATH)

    return get_version() or target_version
