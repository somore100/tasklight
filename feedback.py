# TaskLight · feedback.py
# Original work by somore100 · https://github.com/somore100/tasklight
# Copyright (c) 2026 somore100 · SPDX-License-Identifier: LicenseRef-TaskLight-1.0

"""
feedback.py — reusable, GUI-free feedback/report core.

Copy this file (plus feedback_ui.py if you use Tk) into any app:

    from feedback import FeedbackConfig
    cfg = FeedbackConfig("MyApp", "1.2.0", "support@example.com")

No credentials live in the app. Delivery works in two ways:

  1. endpoint_url set  → the report is POSTed as JSON to a relay you control
     (Google Apps Script web app, Formspree, your own server …) which emails
     it to `support_email`. Only the URL ships with the app.
     Payload: {"to", "subject", "body", "app", "version", "type", "title"}
  2. no endpoint       → the user's mail client is opened with the report
     prefilled (mailto:), with Gmail-compose and clipboard as alternatives.
     The user presses Send themselves.

Minimal Google Apps Script relay (deploy as web app, "anyone" access):

    function doPost(e) {
      var d = JSON.parse(e.postData.contents);
      MailApp.sendEmail(d.to, d.subject, d.body);
      return ContentService.createTextOutput("ok");
    }
"""
import json, os, platform, re, subprocess, urllib.request, urllib.parse
import webbrowser
from dataclasses import dataclass

REPORT_TYPES = [
    ("Bug Report",         "BUG"),
    ("Feature Suggestion", "FEATURE"),
    ("General Feedback",   "FEEDBACK"),
    ("Question",           "QUESTION"),
    ("Other",              "OTHER"),
]
TYPE_TAG = dict(REPORT_TYPES)

MAX_TITLE = 120
MAX_DESC  = 5000
MIN_DESC  = 10
MAILTO_SAFE_LEN = 1800   # some platforms truncate longer mailto: links


@dataclass
class FeedbackConfig:
    app_name: str
    app_version: str
    support_email: str
    endpoint_url: str = ""     # optional relay, see module docstring
    timeout: float = 15.0


# ── system information (opt-in, no identifying data) ─────────────────────────

def _run(cmd, timeout=4):
    try:
        return subprocess.check_output(cmd, stderr=subprocess.DEVNULL,
                                       timeout=timeout).decode(errors="ignore")
    except Exception:
        return ""

def _os_name():
    sysname = platform.system()
    if sysname == "Linux":
        try:
            with open("/etc/os-release") as f:
                for line in f:
                    if line.startswith("PRETTY_NAME="):
                        return f"{line.split('=',1)[1].strip().strip(chr(34))} (kernel {platform.release()})"
        except Exception:
            pass
    if sysname == "Windows":
        return f"Windows {platform.release()} ({platform.version()})"
    if sysname == "Darwin":
        return f"macOS {platform.mac_ver()[0]}"
    return f"{sysname} {platform.release()}"

def _cpu():
    if platform.system() == "Linux":
        try:
            with open("/proc/cpuinfo") as f:
                for line in f:
                    if line.lower().startswith("model name"):
                        name = line.split(":", 1)[1].strip()
                        break
                else:
                    name = ""
        except Exception:
            name = ""
    elif platform.system() == "Windows":
        out = _run(["powershell", "-NoProfile", "-Command",
                    "(Get-CimInstance Win32_Processor).Name"])
        name = out.strip().splitlines()[0] if out.strip() else ""
    elif platform.system() == "Darwin":
        name = _run(["sysctl", "-n", "machdep.cpu.brand_string"]).strip()
    else:
        name = ""
    name = name or platform.processor() or "unknown"
    try:
        import psutil
        name += f" ({psutil.cpu_count(logical=False) or '?'} cores / {psutil.cpu_count()} threads)"
    except Exception:
        pass
    return name

def _gpu():
    names = []
    if platform.system() == "Linux":
        for line in _run(["lspci"]).splitlines():
            if re.search(r"VGA compatible|3D controller|Display controller", line):
                names.append(line.split(": ", 1)[-1].strip())
        if not names:
            out = _run(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"])
            names = [l.strip() for l in out.splitlines() if l.strip()]
    elif platform.system() == "Windows":
        out = _run(["powershell", "-NoProfile", "-Command",
                    "(Get-CimInstance Win32_VideoController).Name"])
        names = [l.strip() for l in out.splitlines() if l.strip()]
    elif platform.system() == "Darwin":
        for line in _run(["system_profiler", "SPDisplaysDataType"]).splitlines():
            if "Chipset Model:" in line:
                names.append(line.split(":", 1)[1].strip())
    return "; ".join(names) if names else "unknown"

def _ram():
    try:
        import psutil
        return f"{psutil.virtual_memory().total / 2**30:.1f} GB"
    except Exception:
        pass
    try:
        with open("/proc/meminfo") as f:
            kb = int(f.readline().split()[1])
        return f"{kb / 2**20:.1f} GB"
    except Exception:
        return "unknown"

def _display_server():
    if platform.system() != "Linux":
        return ""
    return (os.environ.get("XDG_SESSION_TYPE")
            or ("wayland" if os.environ.get("WAYLAND_DISPLAY") else
                "x11" if os.environ.get("DISPLAY") else "unknown"))

def collect_sysinfo(cfg):
    """Hardware/software specs only. No hostname, username, serials or IPs."""
    info = {
        "Application":  f"{cfg.app_name} {cfg.app_version}",
        "OS":           _os_name(),
        "Architecture": platform.machine() or "unknown",
        "CPU":          _cpu(),
        "GPU":          _gpu(),
        "RAM":          _ram(),
        "Python":       platform.python_version(),
    }
    ds = _display_server()
    if ds:
        info["Display server"] = ds
    return info


# ── validation / formatting ──────────────────────────────────────────────────

def validate(report_type, title, description):
    """Returns a list of problems (empty = valid)."""
    errors = []
    if report_type not in TYPE_TAG:
        errors.append("Choose a report type.")
    title = (title or "").strip()
    if not title:
        errors.append("Title is required.")
    elif len(title) > MAX_TITLE:
        errors.append(f"Title is too long (max {MAX_TITLE} characters).")
    description = (description or "").strip()
    if len(description) < MIN_DESC:
        errors.append(f"Description is required (at least {MIN_DESC} characters).")
    elif len(description) > MAX_DESC:
        errors.append(f"Description is too long (max {MAX_DESC} characters).")
    return errors

def _one_line(s):
    return re.sub(r"\s+", " ", s or "").strip()

def build_subject(cfg, report_type, title):
    return f"[{cfg.app_name}] [{TYPE_TAG[report_type]}] {_one_line(title)}"

def build_body(cfg, report_type, name, title, description, sysinfo=None):
    lines = [
        f"App:         {cfg.app_name}",
        f"Version:     {cfg.app_version}",
        f"Report type: {report_type}",
        f"Name:        {_one_line(name) or '(not provided)'}",
        f"Title:       {_one_line(title)}",
        "",
        "--- Description ---",
        description.strip(),
        "",
        "--- System information ---",
    ]
    if sysinfo:
        width = max(len(k) for k in sysinfo)
        lines += [f"{k.ljust(width)} : {v}" for k, v in sysinfo.items()]
    else:
        lines.append("(not included by the user)")
    return "\n".join(lines)


# ── delivery ─────────────────────────────────────────────────────────────────

def mailto_url(cfg, subject, body):
    q = urllib.parse.urlencode({"subject": subject, "body": body},
                               quote_via=urllib.parse.quote)
    return f"mailto:{cfg.support_email}?{q}"

def gmail_url(cfg, subject, body):
    q = urllib.parse.urlencode({"view": "cm", "fs": "1", "to": cfg.support_email,
                                "su": subject, "body": body})
    return f"https://mail.google.com/mail/?{q}"

def send_via_endpoint(cfg, report_type, title, subject, body):
    """POST to the relay. Returns (ok, message)."""
    payload = json.dumps({
        "to": cfg.support_email, "subject": subject, "body": body,
        "app": cfg.app_name, "version": cfg.app_version,
        "type": TYPE_TAG[report_type], "title": _one_line(title),
    }).encode()
    req = urllib.request.Request(cfg.endpoint_url, data=payload, method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=cfg.timeout) as r:
            if 200 <= r.status < 300:
                return True, "Thanks! Your report was sent."
            return False, f"The server answered with status {r.status}."
    except Exception as e:
        return False, f"Couldn't send the report: {e}"

def open_mail_client(cfg, subject, body):
    """Open the default mail app. Returns (ok, message)."""
    url = mailto_url(cfg, subject, body)
    if len(url) > MAILTO_SAFE_LEN:
        # keep the link short enough to survive; full text is on the clipboard
        short = body[:600].rstrip() + "\n\n[Report shortened — paste the full text copied to your clipboard]"
        url = mailto_url(cfg, subject, short)
    try:
        ok = webbrowser.open(url)
    except Exception:
        ok = False
    if ok:
        return True, "Opened your email app — press Send there to deliver the report."
    return False, "Couldn't open an email app. Use “Open Gmail” or “Copy report” instead."

def open_gmail(cfg, subject, body):
    try:
        return bool(webbrowser.open(gmail_url(cfg, subject, body)))
    except Exception:
        return False
