# TaskLight · settings.py
# Original work by somore100 · https://github.com/somore100/tasklight
# Copyright (c) 2026 somore100 · SPDX-License-Identifier: LicenseRef-TaskLight-1.0

import json, os, sys
from config import DEFAULTS

def _app_dir():
    """
    Returns a WRITABLE directory for settings.json and presets/.

    Priority:
      1. AppImage: $APPIMAGE env var → directory next to the .AppImage file
      2. Frozen exe (Windows): next to the .exe
      3. Script: next to main.py
      4. Fallback: ~/.tasklight/
    """
    # AppImage sets $APPIMAGE to the actual .AppImage file path
    appimage_path = os.environ.get("APPIMAGE", "")
    if appimage_path and os.path.isfile(appimage_path):
        return os.path.dirname(os.path.abspath(appimage_path))

    if getattr(sys, "frozen", False):
        # PyInstaller build — sys.executable is the app binary.
        # macOS: never write inside the .app bundle.
        candidate = os.path.dirname(sys.executable)
        if sys.platform != "darwin" and os.access(candidate, os.W_OK):
            return candidate
        # installed from .deb/.rpm/.dmg → user directory below. (Don't use
        # __file__: it is PyInstaller's temp dir and is deleted on exit.)
    else:
        # Running as script
        candidate = os.path.dirname(os.path.abspath(__file__))
        if os.access(candidate, os.W_OK):
            return candidate

    # Last resort: ~/.tasklight/
    fallback = os.path.join(os.path.expanduser("~"), ".tasklight")
    os.makedirs(fallback, exist_ok=True)
    return fallback


_PATH = os.path.join(_app_dir(), "settings.json")
_data = {}


def atomic_write(path, data: bytes):
    """Write via temp file + rename (never leaves a half-written file) with
    owner-only permissions."""
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
    tmp = f"{path}.tmp{os.getpid()}"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except Exception:
        try: os.unlink(tmp)
        except OSError: pass
        raise


def load():
    global _data
    _data = dict(DEFAULTS)
    if os.path.exists(_PATH):
        try:
            with open(_PATH) as f:
                _data.update(json.load(f))
        except Exception:
            # corrupt file: keep a copy so presets aren't silently overwritten
            try: os.replace(_PATH, _PATH + ".corrupt")
            except OSError: pass


def save():
    try:
        atomic_write(_PATH, json.dumps(_data, indent=2).encode())
    except Exception:
        pass


def get(key):
    return _data.get(key, DEFAULTS.get(key))


def set(key, value):
    if key in _data and _data[key] == value:
        return   # unchanged: skip the disk write
    _data[key] = value
    save()


def get_preset_folder():
    folder = get("preset_folder")
    if not folder:
        folder = os.path.join(_app_dir(), "presets")
    os.makedirs(folder, exist_ok=True)
    return folder
