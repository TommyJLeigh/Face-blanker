"""Self-update from GitHub Releases.

Flow: ask GitHub for the latest release, compare versions, download the zip
for this operating system, then hand off to a tiny helper script that waits
for the app to exit, swaps the files in place and relaunches it.
Only works for the packaged app; when run from source it just reports.
"""
import json
import os
import platform
import re
import subprocess
import sys
import tempfile
import time
import uuid
import urllib.request
import zipfile

from faceblank import netgate
from faceblank.version import __version__

REPO = "TommyJLeigh/Face-blanker"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{REPO}/releases/latest"
ASSETS = {"Windows": "FaceBlanker-Windows.zip", "Darwin": "FaceBlanker-macOS.zip"}


def is_packaged():
    return bool(getattr(sys, "frozen", False))


def parse_version(v):
    nums = re.findall(r"\d+", v or "")
    return tuple(int(n) for n in nums[:3]) or (0,)


def is_newer(latest, current):
    a, b = parse_version(latest), parse_version(current)
    n = max(len(a), len(b))
    return a + (0,) * (n - len(a)) > b + (0,) * (n - len(b))


def check_latest():
    """Return (version, download_url, notes) for the newest release, or raise."""
    netgate.require()
    req = urllib.request.Request(API, headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": "FaceBlanker-updater"})
    with urllib.request.urlopen(req, timeout=10) as r:
        data = json.load(r)
    asset_name = ASSETS.get(platform.system())
    url = None
    for a in data.get("assets", []):
        if a.get("name") == asset_name:
            url = a.get("browser_download_url")
    return data.get("tag_name", ""), url, data.get("body") or ""


def update_available():
    """(True, version, url, notes) if a newer release exists, else (False, ...)."""
    version, url, notes = check_latest()
    return (bool(url) and is_newer(version, __version__)), version, url, notes


def download(url, progress=None):
    netgate.require()
    dest_dir = tempfile.mkdtemp(prefix="faceblank-update-")
    zpath = os.path.join(dest_dir, "update.zip")
    req = urllib.request.Request(url, headers={"User-Agent": "FaceBlanker-updater"})
    with urllib.request.urlopen(req, timeout=30) as r, open(zpath, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        while True:
            chunk = r.read(256 * 1024)
            if not chunk:
                break
            f.write(chunk)
            done += len(chunk)
            if progress and total:
                progress(100 * done / total)
    extract = os.path.join(dest_dir, "new")
    with zipfile.ZipFile(zpath) as z:
        z.extractall(extract)
    return extract


def _install_target():
    """The folder (Windows) or .app bundle (macOS) that is currently running."""
    exe = os.path.abspath(sys.executable)
    if platform.system() == "Darwin":
        # .../FaceBlanker.app/Contents/MacOS/FaceBlanker
        return os.path.dirname(os.path.dirname(os.path.dirname(exe)))
    return os.path.dirname(exe)


LOG_DIR = os.path.join(os.path.expanduser("~"), ".faceblank")


def _log(msg):
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        with open(os.path.join(LOG_DIR, "update.log"), "a",
                  encoding="utf-8") as f:
            f.write(msg + "\n")
    except Exception:
        pass


def _log_has(token):
    try:
        with open(os.path.join(LOG_DIR, "update.log"), "r",
                  encoding="utf-8", errors="replace") as f:
            return any(("helper started " + token) in line for line in f)
    except Exception:
        return False


def windows_script(src, target, exe, token="x"):
    """Batch file that swaps the files in after the app has exited and then
    relaunches it. Deliberately plain: no labels, no (...) blocks (the user's
    folder may contain parentheses), no timeout command (needs a console
    input), bounded retries, and everything logged."""
    def q(path):                 # quote for cmd, and neutralise % in paths
        return '"' + path.replace("%", "%%") + '"'

    lines = [
        "@echo off",
        "chcp 65001 >nul",
        "title Updating Face Blanker",
        'set "LOG=%USERPROFILE%\\.faceblank\\update.log"',
        "echo Updating Face Blanker, please wait...",
        f'echo [%date% %time%] helper started {token} >> "%LOG%"',
        "ping -n 4 127.0.0.1 >nul",
        # /R:60 /W:1 = if a file is still locked, retry for up to a minute
        f"robocopy {q(src)} {q(target)} /E /R:60 /W:1 /NP >> \"%LOG%\" 2>&1",
        "set RC=%ERRORLEVEL%",
        'echo [%date% %time%] robocopy exit code %RC% >> "%LOG%"',
        "if %RC% GEQ 8 echo Update failed. Details are in "
        "%USERPROFILE%\\.faceblank\\update.log",
        "if %RC% GEQ 8 pause",
        f"cd /d {q(target)}",
        f'start "" {q(exe)}',
    ]
    return "\r\n".join(lines) + "\r\n"


def apply_and_restart(extracted):
    """Spawn the helper that swaps files after this process exits. The caller
    must quit the app right after this returns True."""
    if not is_packaged():
        return False
    pid = os.getpid()
    target = _install_target()
    system = platform.system()
    script_dir = os.path.dirname(extracted)

    if system == "Windows":
        src = os.path.join(extracted, "FaceBlanker")
        if not os.path.isdir(src):
            raise RuntimeError("The downloaded update has an unexpected layout.")
        exe = os.path.join(target, os.path.basename(sys.executable))
        bat = os.path.join(script_dir, "apply_update.bat")
        os.makedirs(LOG_DIR, exist_ok=True)
        token = uuid.uuid4().hex[:10]
        _log(f"applying update: src={src} target={target} exe={exe} token={token}")
        # Bytes with explicit CRLF: text mode on Windows would double the CR.
        with open(bat, "wb") as f:
            f.write(windows_script(src, target, exe, token).encode("utf-8"))
        # A folder like "C:\Users\Tommy (user)" (space AND parentheses) makes a
        # plain `cmd /c "path"` lose its quotes and fail. `/s` plus doubled
        # quotes makes cmd strip only the outer pair and keep the path intact.
        # Passed as one string so Python doesn't re-quote it.
        CREATE_NEW_CONSOLE = 0x00000010   # visible window so problems are seen
        proc = subprocess.Popen(f'cmd.exe /d /s /c ""{bat}""',
                                creationflags=CREATE_NEW_CONSOLE,
                                close_fds=True)
        # Only let the app close once the helper has proven it is running.
        deadline = time.time() + 10
        while time.time() < deadline:
            if _log_has(token):
                return True
            if proc.poll() is not None and not _log_has(token):
                break
            time.sleep(0.2)
        raise RuntimeError(
            "The update helper didn't start, so nothing was changed and the "
            "app is still your current version. Details: " +
            os.path.join(LOG_DIR, "update.log"))

    if system == "Darwin":
        src = os.path.join(extracted, "FaceBlanker.app")
        if not os.path.isdir(src):
            return False
        sh = os.path.join(script_dir, "apply_update.sh")
        with open(sh, "w") as f:
            f.write(
                "#!/bin/sh\n"
                f"while kill -0 {pid} 2>/dev/null; do sleep 1; done\n"
                f'rm -rf "{target}"\n'
                f'mv "{src}" "{target}"\n'
                f'xattr -cr "{target}" 2>/dev/null\n'
                f'open "{target}"\n')
        subprocess.Popen(["/bin/sh", sh], start_new_session=True, close_fds=True)
        return True

    return False
