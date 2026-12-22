# TaskLight · applog.py
# Original work by somore100 · https://github.com/somore100/tasklight
# Copyright (c) 2026 somore100 · SPDX-License-Identifier: LicenseRef-TaskLight-1.0

"""
applog.py — TaskLight's log file.

Full detail goes to tasklight.log next to settings.json; the terminal only
shows warnings and errors. Never log which keys were typed or preset contents:
this app records input, so the log must stay safe to share in a bug report.
"""
import logging, os, platform, sys, threading
from logging.handlers import RotatingFileHandler
import settings, version

PATH = os.path.join(settings._app_dir(), "tasklight.log")
log  = logging.getLogger("tasklight")


def setup():
    """Call once, before anything else logs. Never raises."""
    if log.handlers: return
    log.setLevel(logging.DEBUG)
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    try:
        fd = os.open(PATH, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        os.close(fd)
        fh = RotatingFileHandler(PATH, maxBytes=512 * 1024, backupCount=2,
                                 encoding="utf-8")
        fh.setFormatter(fmt)
        log.addHandler(fh)
    except OSError as ex:
        print(f"TaskLight: can't write log file {PATH}: {ex}", file=sys.stderr)
    term = logging.StreamHandler()
    term.setLevel(logging.WARNING)
    term.setFormatter(fmt)
    log.addHandler(term)

    def _hook(kind, value, tb):
        log.critical("unhandled error", exc_info=(kind, value, tb))
    sys.excepthook = _hook
    threading.excepthook = lambda a: _hook(a.exc_type, a.exc_value, a.exc_traceback)

    log.info("--- %s %s (%s) starting | %s | python %s | session=%s ---",
             version.APP_NAME, version.APP_VERSION, version.BUILD, platform.platform(),
             platform.python_version(),
             os.environ.get("XDG_SESSION_TYPE", "n/a"))


def tail(max_bytes=64 * 1024):
    try:
        with open(PATH, "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - max_bytes))
            return f.read().decode("utf-8", errors="replace")
    except OSError as ex:
        return f"(no log yet: {ex})"
