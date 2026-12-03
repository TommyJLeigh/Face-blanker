"""Virtual camera support, without needing OBS.

A meeting app (Google Meet, Zoom, Teams...) can only show a picture that comes
from a camera device. So Face Blanker presents itself as one: it takes your
real camera, blanks the faces, and feeds the result to a virtual camera that
you pick once in the meeting app.

Windows: the packaged app bundles the open-source (MIT) "Unity Capture"
DirectShow virtual camera. Registering a camera device needs administrator
approval, so there is a one-time "Set up virtual camera" step. OBS's virtual
camera also works if you already have OBS.
"""
import os
import shutil
import sys

try:
    import pyvirtualcam
except Exception:  # not installed / unsupported platform
    pyvirtualcam = None

HOME_DIR = os.path.join(os.path.expanduser("~"), ".faceblank", "vcam")


class NoVirtualCamera(RuntimeError):
    pass


def supported():
    return pyvirtualcam is not None


def can_install():
    """The one-click installer exists on Windows packaged builds (or when the
    vcam folder sits beside the source)."""
    return sys.platform == "win32" and _bundled_dir() is not None


def _bundled_dir():
    cands = []
    if getattr(sys, "_MEIPASS", None):
        cands.append(os.path.join(sys._MEIPASS, "vcam"))
    here = os.path.dirname(os.path.abspath(__file__))
    cands.append(os.path.join(os.path.dirname(here), "vcam"))
    for c in cands:
        if os.path.isfile(os.path.join(c, "Install.bat")):
            return c
    return None


def open_camera(width, height, fps):
    """Open whichever virtual camera is installed. Returns (camera, swap_rgb):
    swap_rgb is True when frames must be sent as RGB instead of BGR."""
    if pyvirtualcam is None:
        raise NoVirtualCamera("Virtual camera isn't available in this build.")
    first = None
    for fmt, swap in ((pyvirtualcam.PixelFormat.BGR, False),
                      (pyvirtualcam.PixelFormat.RGB, True)):
        try:
            return pyvirtualcam.Camera(width=width, height=height, fps=fps,
                                       fmt=fmt), swap
        except Exception as e:
            first = first or e
    raise NoVirtualCamera(str(first))


def friendly_error(err):
    if can_install():
        return ("No virtual camera is installed yet. Press 'Set up virtual "
                "camera' below (one-time, asks for administrator approval), "
                "then press Start again.")
    if sys.platform == "win32":
        return ("No virtual camera is installed. Install OBS Studio and "
                "start its virtual camera once, then press Start again.")
    return f"Virtual camera unavailable: {err}"


def _run_elevated(batch_name):
    """Copy the bundled files to a permanent per-user folder (the camera
    registration points at that path, so it must not move) and run the .bat
    with a Windows administrator prompt."""
    if sys.platform != "win32":
        raise RuntimeError("Virtual camera setup is only available on Windows.")
    src = _bundled_dir()
    if src is None:
        raise RuntimeError("The virtual camera files aren't in this build.")
    os.makedirs(HOME_DIR, exist_ok=True)
    shutil.copytree(src, HOME_DIR, dirs_exist_ok=True)
    bat = os.path.join(HOME_DIR, batch_name)
    if not os.path.isfile(bat):
        raise RuntimeError(f"{batch_name} is missing from the bundle.")
    import ctypes
    params = f'/c cd /d "{HOME_DIR}" && call "{bat}"'
    rc = ctypes.windll.shell32.ShellExecuteW(
        None, "runas", "cmd.exe", params, HOME_DIR, 1)
    if rc <= 32:
        raise RuntimeError("The administrator prompt was cancelled or blocked.")


def install():
    _run_elevated("Install.bat")


def uninstall():
    _run_elevated("Uninstall.bat")
