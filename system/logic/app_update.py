import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from urllib.parse import urlparse

from PySide6.QtCore import QObject, QThread, Signal

APP_VERSION = "1.0.0.2"
GITHUB_OWNER = "METMENGJONG"
GITHUB_REPO = "NEXUS-FBFARM"
RELEASES_API = "https://api.github.com/repos/{owner}/{repo}/releases/latest"
ALLOWED_HOSTS = {"github.com", "api.github.com", "objects.githubusercontent.com", "github-releases.githubusercontent.com"}
# Optional: set a base64/raw Ed25519 public key hex to require signature verification.
ED25519_PUBLIC_KEY_HEX = ""
UPDATE_DIR_NAME = "NEXUS-FBFARM"
REQUEST_TIMEOUT = 20


def is_frozen():
    return bool(getattr(sys, "frozen", False) or globals().get("__compiled__"))


def app_base_dir():
    """Writable app dir (next to EXE when frozen, source root in dev)."""
    if is_frozen():
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def resource_base_dir():
    """Read-only bundled resource dir (Nuitka onefile extracts next to __file__)."""
    return os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def app_executable_path():
    if is_frozen():
        return sys.executable
    return os.path.abspath(os.path.join(app_base_dir(), "main.py"))


def updates_temp_dir():
    path = os.path.join(tempfile.gettempdir(), UPDATE_DIR_NAME, "updates")
    os.makedirs(path, exist_ok=True)
    return path


def _host_allowed(url):
    try:
        u = urlparse(str(url or "").strip())
    except Exception:
        return False
    if u.scheme.lower() != "https":
        return False
    host = (u.hostname or "").lower()
    return host in ALLOWED_HOSTS or host.endswith(".githubusercontent.com")


def _urlopen(url, timeout=REQUEST_TIMEOUT, headers=None):
    if not _host_allowed(url):
        raise ValueError(f"Blocked URL (HTTPS/pinned host required): {url}")
    req = urllib.request.Request(url, headers=headers or {"User-Agent": f"NEXUS-FBFARM/{APP_VERSION}"})
    return urllib.request.urlopen(req, timeout=timeout)


def _read_json(url):
    with _urlopen(url, headers={"User-Agent": f"NEXUS-FBFARM/{APP_VERSION}", "Accept": "application/vnd.github+json"}) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def normalize_version(value):
    v = str(value or "").strip()
    if v.lower().startswith("v"):
        v = v[1:]
    return v


def version_tuple(value):
    parts = []
    for part in re.split(r"[.+\-]", normalize_version(value)):
        if part.isdigit():
            parts.append(int(part))
        else:
            m = re.match(r"(\d+)", part)
            if m:
                parts.append(int(m.group(1)))
    return tuple(parts or [0])


def is_newer_version(latest, current=APP_VERSION):
    return version_tuple(latest) > version_tuple(current)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_sha256_text(text, asset_name=None):
    # Accept formats: "<hash>  filename" or "<hash> filename" or single-line hash.
    lines = [ln.strip() for ln in str(text or "").splitlines() if ln.strip()]
    if not lines:
        return None
    if asset_name:
        wanted = os.path.basename(asset_name).lower()
        for ln in lines:
            parts = ln.split()
            if len(parts) >= 2 and parts[-1].lstrip("*").lower() == wanted:
                return parts[0].lower()
    # fallback: first token that looks like sha256
    for ln in lines:
        token = ln.split()[0].strip().lower()
        if re.fullmatch(r"[a-f0-9]{64}", token):
            return token
    return None


def _pick_asset(assets, names=(), suffixes=()):
    lower_names = {n.lower() for n in names}
    for asset in assets or []:
        name = str(asset.get("name") or "")
        if name.lower() in lower_names:
            return asset
    for asset in assets or []:
        name = str(asset.get("name") or "").lower()
        if any(name.endswith(s.lower()) for s in suffixes):
            return asset
    return None


def select_release_assets(release):
    assets = release.get("assets") or []
    # Prefer packaged exe/zip; avoid source archives for swap.
    pkg = _pick_asset(assets, suffixes=(".exe", ".zip"))
    if pkg is None:
        # fallback: any asset that is not checksum/signature
        for asset in assets:
            name = str(asset.get("name") or "").lower()
            if name and not name.endswith((".sha256", ".sha256.txt", ".sig", ".asc", ".txt")):
                pkg = asset
                break
    sha = None
    sig = None
    if pkg:
        pkg_name = str(pkg.get("name") or "")
        sha = _pick_asset(assets, names=(
            pkg_name + ".sha256", pkg_name + ".sha256.txt", pkg_name + ".sha256sum", pkg_name + ".sha256sums",
            "SHA256SUMS.txt", "SHA256SUMS", "sha256sums.txt", "checksums.txt",
        ), suffixes=(".sha256", ".sha256.txt"))
        sig = _pick_asset(assets, names=(pkg_name + ".sig", pkg_name + ".asc", "SHA256SUMS.txt.sig", "checksums.txt.sig"), suffixes=(".sig", ".asc"))
    return pkg, sha, sig


def verify_ed25519_signature(message_bytes, signature_bytes, public_key_hex=ED25519_PUBLIC_KEY_HEX):
    key_hex = str(public_key_hex or "").strip()
    if not key_hex:
        return False, "No Ed25519 public key configured"
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    except Exception as e:
        return False, f"Signature verification unavailable: {e}"
    try:
        pub = Ed25519PublicKey.from_public_bytes(bytes.fromhex(key_hex))
        pub.verify(signature_bytes, message_bytes)
        return True, "Signature verified"
    except Exception as e:
        return False, f"Signature verification failed: {e}"


def fetch_latest_release(owner, repo):
    owner = str(owner or "").strip()
    repo = str(repo or "").strip()
    if not owner or not repo:
        raise ValueError("Update repo is not configured (owner/repo missing).")
    url = RELEASES_API.format(owner=owner, repo=repo)
    data = _read_json(url)
    if not isinstance(data, dict):
        raise ValueError("Invalid release response.")
    return data


def download_to_file(url, dest_path, progress_cb=None):
    if not _host_allowed(url):
        raise ValueError(f"Blocked download URL: {url}")
    os.makedirs(os.path.dirname(dest_path), exist_ok=True)
    tmp = dest_path + ".part"
    with _urlopen(url, timeout=120, headers={"User-Agent": f"NEXUS-FBFARM/{APP_VERSION}", "Accept": "application/octet-stream"}) as resp:
        total = int(resp.headers.get("Content-Length") or 0)
        read = 0
        with open(tmp, "wb") as f:
            while True:
                chunk = resp.read(1024 * 256)
                if not chunk:
                    break
                f.write(chunk)
                read += len(chunk)
                if progress_cb:
                    try:
                        progress_cb(read, total)
                    except Exception:
                        pass
    os.replace(tmp, dest_path)
    return dest_path


def check_release(owner=None, repo=None, current_version=APP_VERSION):
    owner = owner or GITHUB_OWNER
    repo = repo or GITHUB_REPO
    release = fetch_latest_release(owner, repo)
    tag = str(release.get("tag_name") or release.get("name") or "").strip()
    latest = normalize_version(tag)
    body = str(release.get("body") or "").strip()
    pkg, sha_asset, sig_asset = select_release_assets(release)
    result = {
        "ok": True,
        "current_version": normalize_version(current_version),
        "latest_version": latest,
        "tag": tag,
        "body": body,
        "has_update": bool(latest and is_newer_version(latest, current_version)),
        "release_url": str(release.get("html_url") or ""),
        "asset_name": str((pkg or {}).get("name") or ""),
        "asset_url": str((pkg or {}).get("browser_download_url") or ""),
        "asset_size": int((pkg or {}).get("size") or 0),
        "sha_name": str((sha_asset or {}).get("name") or ""),
        "sha_url": str((sha_asset or {}).get("browser_download_url") or ""),
        "sig_name": str((sig_asset or {}).get("name") or ""),
        "sig_url": str((sig_asset or {}).get("browser_download_url") or ""),
    }
    if result["has_update"] and not result["asset_url"]:
        raise ValueError("Latest release has no downloadable asset.")
    return result


def prepare_update(result, progress_cb=None):
    asset_url = str(result.get("asset_url") or "")
    asset_name = os.path.basename(str(result.get("asset_name") or "update.bin")) or "update.bin"
    if not _host_allowed(asset_url):
        raise ValueError("Blocked update asset URL.")
    work = updates_temp_dir()
    pkg_path = os.path.join(work, asset_name)
    download_to_file(asset_url, pkg_path, progress_cb=progress_cb)

    expected_sha = None
    sha_text = None
    sha_url = str(result.get("sha_url") or "")
    if sha_url:
        if not _host_allowed(sha_url):
            raise ValueError("Blocked checksum URL.")
        sha_path = os.path.join(work, os.path.basename(result.get("sha_name") or "SHA256SUMS.txt"))
        download_to_file(sha_url, sha_path)
        sha_text = open(sha_path, "rb").read()
        expected_sha = parse_sha256_text(sha_text.decode("utf-8", errors="replace"), asset_name=asset_name)
    if not expected_sha:
        raise ValueError("Release checksum missing. Update aborted (SHA-256 required).")
    actual = sha256_file(pkg_path)
    if actual.lower() != expected_sha.lower():
        try:
            os.remove(pkg_path)
        except Exception:
            pass
        raise ValueError(f"SHA-256 mismatch. Expected {expected_sha}, got {actual}.")

    sig_url = str(result.get("sig_url") or "")
    if sig_url:
        if not _host_allowed(sig_url):
            raise ValueError("Blocked signature URL.")
        sig_path = os.path.join(work, os.path.basename(result.get("sig_name") or (os.path.basename(sha_url) + ".sig")))
        download_to_file(sig_url, sig_path)
        sig_bytes = open(sig_path, "rb").read()
        message = sha_text if sha_text is not None else (expected_sha + "  " + asset_name + "\n").encode("utf-8")
        ok, msg = verify_ed25519_signature(message, sig_bytes)
        if not ok:
            raise ValueError(msg)
    elif ED25519_PUBLIC_KEY_HEX:
        # public key configured but no signature asset: fail closed
        raise ValueError("Release signature missing but signature verification is enabled.")

    result = dict(result)
    result["package_path"] = pkg_path
    result["sha256"] = actual
    return result


def _ps_quote(value):
    return "'" + str(value).replace("'", "''") + "'"


def spawn_windows_swap_helper(package_path, target_exe, app_pid, relaunch_path=None, cwd=None, expected_sha256=""):
    if not is_frozen():
        raise ValueError("Auto-install is supported only for packaged EXE builds.")
    package_path = os.path.abspath(package_path)
    target_exe = os.path.abspath(target_exe)
    relaunch_path = os.path.abspath(relaunch_path or target_exe)
    cwd = os.path.abspath(cwd or os.path.dirname(target_exe))
    if not os.path.exists(package_path):
        raise ValueError("Downloaded update package not found.")
    if os.path.basename(package_path).lower() == os.path.basename(target_exe).lower() and os.path.dirname(package_path).lower() == os.path.dirname(target_exe).lower():
        raise ValueError("Update package path conflicts with target executable.")

    work = updates_temp_dir()
    script = os.path.join(work, "apply_update.ps1")
    log_path = os.path.join(work, "update.log")
    backup = target_exe + ".bak"
    ext = os.path.splitext(package_path)[1].lower()
    # Script: wait for PID, backup, copy/extract, relaunch, rollback on failure.
    expected_sha256 = str(expected_sha256 or '').strip().lower()
    ps = f"""
$ErrorActionPreference = 'Stop'
$log = {_ps_quote(log_path)}
function Log($m) {{ $ts = Get-Date -Format s; "[$ts] $m" | Out-File -FilePath $log -Append -Encoding utf8 }}
try {{
  Log 'Updater started'
  $pidToWait = {int(app_pid)}
  for ($i=0; $i -lt 240; $i++) {{
    $p = Get-Process -Id $pidToWait -ErrorAction SilentlyContinue
    if (-not $p) {{ break }}
    Start-Sleep -Milliseconds 500
  }}
  $target = {_ps_quote(target_exe)}
  $pkg = {_ps_quote(package_path)}
  $backup = {_ps_quote(backup)}
  $relaunch = {_ps_quote(relaunch_path)}
  $cwd = {_ps_quote(cwd)}
  $expected = {_ps_quote(expected_sha256)}
  if (-not (Test-Path -LiteralPath $pkg)) {{ throw 'Package missing' }}
  if ($expected) {{
    $actual = (Get-FileHash -LiteralPath $pkg -Algorithm SHA256).Hash.ToLower()
    if ($actual -ne $expected) {{ throw "SHA-256 mismatch before swap. Expected $expected got $actual" }}
    Log 'Package hash verified'
  }}
  if (Test-Path -LiteralPath $target) {{
    Copy-Item -LiteralPath $target -Destination $backup -Force
    Log 'Backup created'
  }}
  if ({str(ext == '.exe').lower()}) {{
    Copy-Item -LiteralPath $pkg -Destination $target -Force
  }} elseif ({str(ext == '.zip').lower()}) {{
    $extract = Join-Path {_ps_quote(work)} 'extract'
    if (Test-Path -LiteralPath $extract) {{ Remove-Item -LiteralPath $extract -Recurse -Force }}
    Expand-Archive -LiteralPath $pkg -DestinationPath $extract -Force
    $newExe = Get-ChildItem -LiteralPath $extract -Recurse -File -Filter '*.exe' | Select-Object -First 1
    if (-not $newExe) {{ throw 'No EXE found in zip package' }}
    Copy-Item -LiteralPath $newExe.FullName -Destination $target -Force
  }} else {{
    throw "Unsupported package type: {ext}"
  }}
  Log 'Update applied'
  Start-Process -FilePath $relaunch -WorkingDirectory $cwd
  Log 'Relaunched'
}} catch {{
  Log ("ERROR: " + $_.Exception.Message)
  try {{
    if (Test-Path -LiteralPath {_ps_quote(backup)}) {{
      Copy-Item -LiteralPath {_ps_quote(backup)} -Destination {_ps_quote(target_exe)} -Force
      Log 'Rollback restored'
      Start-Process -FilePath {_ps_quote(relaunch_path)} -WorkingDirectory {_ps_quote(cwd)}
    }}
  }} catch {{
    Log ("ROLLBACK ERROR: " + $_.Exception.Message)
  }}
}}
"""
    with open(script, "w", encoding="utf-8") as f:
        f.write(ps)
    creationflags = 0x08000000  # CREATE_NO_WINDOW
    subprocess.Popen(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script],
        cwd=work,
        creationflags=creationflags,
        close_fds=True,
    )
    return {"script": script, "log": log_path, "backup": backup}


class UpdateCheckWorker(QObject):
    finished = Signal(dict)
    failed = Signal(str)

    def __init__(self, owner, repo, current_version=APP_VERSION):
        super().__init__()
        self.owner = owner
        self.repo = repo
        self.current_version = current_version

    def run(self):
        try:
            result = check_release(self.owner, self.repo, self.current_version)
            self.finished.emit(result)
        except Exception as e:
            self.failed.emit(str(e))


class UpdateDownloadWorker(QObject):
    progress = Signal(int, int)
    finished = Signal(dict)
    failed = Signal(str)

    def __init__(self, result):
        super().__init__()
        self.result = dict(result or {})

    def run(self):
        try:
            result = prepare_update(self.result, progress_cb=lambda r, t: self.progress.emit(int(r), int(t)))
            self.finished.emit(result)
        except Exception as e:
            self.failed.emit(str(e))
