"""One switch that decides whether this program may touch the internet.

Everything that can make a network request (update checks, update downloads,
model downloads) calls require() first. While ALLOWED is False it raises, so
Offline really means offline, even if some other code path tries.
"""
import json
import os

ALLOWED = False
_SETTINGS = os.path.join(os.path.expanduser("~"), ".faceblank", "settings.json")


class Offline(RuntimeError):
    pass


def require():
    if not ALLOWED:
        raise Offline("Offline mode: turn Online on to use the internet.")


def set_allowed(value):
    global ALLOWED
    ALLOWED = bool(value)


def load_online():
    """Saved choice from last time. Defaults to OFF (also on any read error)."""
    try:
        with open(_SETTINGS, "r", encoding="utf-8") as f:
            return bool(json.load(f).get("online", False))
    except Exception:
        return False


def save_online(value):
    try:
        os.makedirs(os.path.dirname(_SETTINGS), exist_ok=True)
        with open(_SETTINGS, "w", encoding="utf-8") as f:
            json.dump({"online": bool(value)}, f)
    except Exception:
        pass
