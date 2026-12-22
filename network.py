# TaskLight · network.py
# Original work by somore100 · https://github.com/somore100/tasklight
# Copyright (c) 2026 somore100 · SPDX-License-Identifier: LicenseRef-TaskLight-1.0

"""
network.py — Network control module
Linux:   tc netem (iproute2) via sudo/pkexec
Windows: clumsy.exe
"""
import os, sys, subprocess, threading, time, platform, shutil

PLATFORM = platform.system().lower()

class NetState:
    limiter_active  = False
    blocker_active  = False
    monitor_active  = False
    setup_done      = False
    interface       = ""
    ping_history    = []   # last 60 RTT ms values, None=timeout
    ping_current    = None
    ping_min        = None
    ping_avg        = None
    ping_max        = None

net_state = NetState()

# ── interface detection ───────────────────────────────────────────────────────

def detect_interfaces():
    """Returns [(name, is_default, ip), ...] sorted default-first."""
    ifaces  = []
    default = ""

    if PLATFORM == "linux":
        try:
            out = subprocess.check_output(
                ["ip","route","show","default"], stderr=subprocess.DEVNULL
            ).decode()
            for line in out.splitlines():
                parts = line.split()
                if "dev" in parts:
                    default = parts[parts.index("dev")+1]; break
        except: pass

        try:
            out = subprocess.check_output(
                ["ip","-o","-4","addr","show"], stderr=subprocess.DEVNULL
            ).decode()
            for line in out.splitlines():
                parts = line.split()
                if len(parts) >= 4:
                    name = parts[1]
                    ip   = parts[3].split("/")[0]
                    if name != "lo":
                        ifaces.append((name, name==default, ip))
        except: pass

        ifaces.sort(key=lambda x: (not x[1], x[0]))

    elif PLATFORM == "windows":
        try:
            out = subprocess.check_output(
                ["netsh","interface","show","interface"],
                stderr=subprocess.DEVNULL
            ).decode(errors="ignore")
            for line in out.splitlines()[3:]:
                parts = line.split()
                if len(parts) >= 4 and parts[1]=="Connected":
                    ifaces.append((" ".join(parts[3:]), False, ""))
        except: pass

    return ifaces or [("unknown", True, "")]

def get_default_interface():
    for name, is_def, ip in detect_interfaces():
        if is_def: return name
    return ""

# ── setup check ───────────────────────────────────────────────────────────────

def check_setup():
    info = {
        "os": PLATFORM,
        "tc_available":     False,
        "clumsy_available": False,
        "is_admin":         False,
        "interfaces":       detect_interfaces(),
        "default_iface":    get_default_interface(),
        "ready":            False,
        "missing":          [],
    }

    if PLATFORM == "linux":
        try:
            subprocess.check_output(["which","tc"], stderr=subprocess.DEVNULL)
            info["tc_available"] = True
        except: info["missing"].append("tc  (install: sudo apt install iproute2)")

        try:
            if helper_installed():
                r = subprocess.run(["sudo","-n",HELPER_PATH,"status"],
                                   capture_output=True, timeout=3)
            else:
                r = subprocess.run(["sudo","-n","tc","qdisc","show"],
                                   capture_output=True, timeout=2)
            info["is_admin"] = (r.returncode == 0)
        except: pass

        if not info["is_admin"]:
            info["missing"].append("passwordless network helper  (click 'Run setup automatically')")
        info["ready"] = info["tc_available"]

    elif PLATFORM == "windows":
        for p in ["clumsy.exe",
                  r"C:\clumsy\clumsy.exe",
                  r"C:\Program Files\clumsy\clumsy.exe"]:
            if os.path.exists(p):
                info["clumsy_available"] = True; break
        try:
            import ctypes
            info["is_admin"] = bool(ctypes.windll.shell32.IsUserAnAdmin())
        except: pass
        if not info["clumsy_available"]:
            info["missing"].append("clumsy.exe  (see instructions)")
        if not info["is_admin"]:
            info["missing"].append("Administrator privileges")
        info["ready"] = info["clumsy_available"] and info["is_admin"]

    return info

def get_setup_instructions(info):
    if info["os"] == "linux":
        user = os.environ.get("USER","user")
        return [
            "Step 1 — install iproute2 (usually already present):",
            f"  sudo apt install iproute2",
            "",
            "Step 2 — click 'Run setup automatically' below.",
            "  It installs a small root-owned helper",
            f"  ({HELPER_PATH}) that can only add/clear",
            "  delay/loss rules, plus a sudoers rule for that helper alone.",
            "  You'll be asked for your password once via pkexec.",
            "",
            "  Without setup, each change asks for your password",
            "  through a graphical prompt.",
        ]
    else:
        return [
            "Step 1 — download clumsy (free, open source):",
            "  https://jagt.github.io/clumsy/",
            "",
            "Step 2 — place clumsy.exe in one of:",
            r"  C:\clumsy\clumsy.exe",
            r"  C:\Program Files\clumsy\clumsy.exe",
            "  (or same folder as TaskLight.exe)",
            "",
            "Step 3 — run TaskLight as Administrator",
            "  Right-click TaskLight → Run as administrator",
        ]

# ── root helper (Linux) ───────────────────────────────────────────────────────
# Instead of granting passwordless root `tc` with ANY arguments, setup installs
# one small root-owned helper that only knows three validated operations.
# sudoers then allows that helper only.

HELPER_PATH  = "/usr/local/libexec/tasklight-netctl"
SUDOERS_PATH = "/etc/sudoers.d/tasklight-netctl"

_HELPER_SRC = r"""#!/usr/bin/python3
# tasklight-netctl — fixed-purpose tc wrapper (installed root:root 0755)
import os, re, subprocess, sys

def die(msg):
    print(msg, file=sys.stderr); sys.exit(2)

TC = next((p for p in ("/usr/sbin/tc", "/sbin/tc", "/usr/bin/tc") if os.path.exists(p)), None)
if not TC: die("tc not found")

def iface(name):
    if not re.fullmatch(r"[A-Za-z0-9_.:-]{1,15}", name) or not os.path.isdir("/sys/class/net/" + name):
        die("invalid interface")
    return name

def num(v, lo, hi):
    if not re.fullmatch(r"\d{1,5}(\.\d{1,2})?", v) or not (lo <= float(v) <= hi):
        die("value out of range")
    return v

def tc(*a):
    return subprocess.run([TC, *a], capture_output=True)

a = sys.argv[1:]
if len(a) == 2 and a[0] == "clear":
    tc("qdisc", "del", "dev", iface(a[1]), "root"); sys.exit(0)
if len(a) == 2 and a[0] == "block":
    d = iface(a[1]); tc("qdisc", "del", "dev", d, "root")
    r = tc("qdisc", "add", "dev", d, "root", "netem", "loss", "100%")
elif len(a) == 5 and a[0] == "limit":
    d = iface(a[1]); tc("qdisc", "del", "dev", d, "root")
    cmd = ["qdisc", "add", "dev", d, "root", "netem", "delay",
           num(a[2], 0, 10000) + "ms", num(a[3], 0, 10000) + "ms", "distribution", "normal"]
    loss = num(a[4], 0, 100)
    if float(loss) > 0: cmd += ["loss", loss + "%"]
    r = tc(*cmd)
elif a == ["status"]:
    print("ok"); sys.exit(0)
else:
    die("usage: clear IFACE | block IFACE | limit IFACE DELAY_MS JITTER_MS LOSS_PCT | status")
sys.stderr.write(r.stderr.decode(errors="ignore")); sys.exit(r.returncode)
"""

_SETUP_SCRIPT = r"""set -e
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
printf '%s' "$1" > "$tmp/helper"
printf '%s\n' "$2" > "$tmp/sudoers"
visudo -cf "$tmp/sudoers" >/dev/null
install -d -m 755 -o root -g root /usr/local/libexec
install -m 755 -o root -g root "$tmp/helper" /usr/local/libexec/tasklight-netctl
install -m 440 -o root -g root "$tmp/sudoers" /etc/sudoers.d/tasklight-netctl
rm -f /etc/sudoers.d/tasklight-tc
echo done
"""

def helper_installed():
    return os.path.isfile(HELPER_PATH) and os.access(HELPER_PATH, os.X_OK)

def run_auto_setup_linux():
    """Installs the fixed-purpose helper + a sudoers rule limited to it via
    pkexec (one password prompt). The sudoers file is validated with visudo
    first, and replaces the older broad `tc` rule. Returns (success, message)."""
    import re, getpass
    user = getpass.getuser()
    if not re.fullmatch(r"[a-z_][a-z0-9_-]*\$?", user):
        return False, f"Unsupported user name for sudoers rule: {user!r}"
    if not shutil.which("tc") and not any(os.path.exists(p) for p in ("/usr/sbin/tc","/sbin/tc","/usr/bin/tc")):
        return False, "tc not found — install iproute2 first"
    line = f"{user} ALL=(root) NOPASSWD: {HELPER_PATH}"
    try:
        result = subprocess.run(
            ["pkexec", "bash", "-c", _SETUP_SCRIPT, "tasklight-setup", _HELPER_SRC, line],
            capture_output=True, timeout=60
        )
        if result.returncode == 0:
            return True, "Setup complete — network control works without a password"
        return False, result.stderr.decode(errors="ignore").strip() or "pkexec failed"
    except Exception as e:
        return False, str(e)

# ── privileged execution (Linux) ──────────────────────────────────────────────

# Session-cached sudo password — user authenticates once per session
_sudo_password = None

def set_sudo_password(pw):
    global _sudo_password
    _sudo_password = pw

def clear_sudo_password():
    global _sudo_password
    _sudo_password = None

def _priv(helper_args, tc_args):
    """Run a network operation as root.
    With the helper installed: sudo -n helper (no prompt), else pkexec helper.
    Without it: legacy path (sudo -n tc / cached password / pkexec tc)."""
    global _sudo_password
    if helper_installed():
        try:
            r = subprocess.run(["sudo", "-n", HELPER_PATH] + helper_args,
                               capture_output=True, timeout=8)
            if r.returncode == 0:
                return True, ""
        except Exception:
            pass
        try:
            r = subprocess.run(["pkexec", HELPER_PATH] + helper_args,
                               capture_output=True, timeout=30)
            return r.returncode == 0, r.stderr.decode(errors="ignore").strip()
        except Exception as e:
            return False, str(e)

    try:
        r = subprocess.run(["sudo", "-n", "tc"] + tc_args, capture_output=True, timeout=5)
        if r.returncode == 0:
            return True, ""
    except Exception:
        pass
    if _sudo_password:
        try:
            r = subprocess.run(["sudo", "-S", "tc"] + tc_args,
                               input=(_sudo_password + "\n").encode(),
                               capture_output=True, timeout=5)
            if r.returncode == 0:
                return True, ""
            _sudo_password = None
        except Exception:
            pass
    try:
        r = subprocess.run(["pkexec", "tc"] + tc_args, capture_output=True, timeout=30)
        return r.returncode == 0, r.stderr.decode(errors="ignore").strip()
    except Exception as e:
        return False, str(e)

def _clear(iface):
    ok, _ = _priv(["clear", iface], ["qdisc", "del", "dev", iface, "root"])
    return ok

def cleanup_stale(iface=""):
    """Remove a leftover netem rule from a previous crashed run. Only acts if
    the interface's root qdisc is netem (readable without privileges)."""
    if PLATFORM != "linux":
        return
    iface = iface or get_default_interface()
    if not iface or iface == "unknown":
        return
    try:
        out = subprocess.check_output(["tc", "qdisc", "show", "dev", iface],
                                      stderr=subprocess.DEVNULL, timeout=3).decode()
    except Exception:
        return
    if "root" in out and "netem" in out:
        _clear(iface)

def _linux_limiter(iface, delay_ms, loss_ms, pkt_loss):
    args = ["qdisc","add","dev",iface,"root","netem",
            "delay",f"{delay_ms}ms",f"{loss_ms}ms","distribution","normal"]
    if pkt_loss > 0:
        args += ["loss",f"{pkt_loss}%"]
    if not helper_installed():
        _clear(iface)
    return _priv(["limit", iface, str(delay_ms), str(loss_ms), str(pkt_loss)], args)

def _linux_blocker(iface):
    if not helper_installed():
        _clear(iface)
    return _priv(["block", iface], ["qdisc","add","dev",iface,"root","netem","loss","100%"])

# ── clumsy helpers (Windows) ──────────────────────────────────────────────────

_clumsy_proc = None

def _find_clumsy():
    for p in ["clumsy.exe",
              r"C:\clumsy\clumsy.exe",
              r"C:\Program Files\clumsy\clumsy.exe"]:
        if os.path.exists(p): return p
    return None

def _win_stop():
    global _clumsy_proc
    if _clumsy_proc:
        try: _clumsy_proc.terminate()
        except: pass
        _clumsy_proc = None

def _win_limiter(delay_ms, pkt_loss):
    global _clumsy_proc
    c = _find_clumsy()
    if not c: return False, "clumsy.exe not found"
    _win_stop()
    args = [c,"--filter","outbound","--lag","on","--lag-time",str(delay_ms),"--lag-chance","100"]
    if pkt_loss > 0:
        args += ["--drop","on","--drop-chance",str(int(pkt_loss))]
    try:
        _clumsy_proc = subprocess.Popen(args)
        return True, ""
    except Exception as e:
        return False, str(e)

def _win_blocker():
    global _clumsy_proc
    c = _find_clumsy()
    if not c: return False, "clumsy.exe not found"
    _win_stop()
    try:
        _clumsy_proc = subprocess.Popen(
            [c,"--filter","outbound","--drop","on","--drop-chance","100"])
        return True, ""
    except Exception as e:
        return False, str(e)

# ── public API ────────────────────────────────────────────────────────────────

import atexit
def _atexit_cleanup():
    try: stop_all(wait=True)
    except Exception: pass
atexit.register(_atexit_cleanup)

def apply_limiter(iface, delay_ms, loss_ms, pkt_loss):
    if PLATFORM == "linux":
        res = _linux_limiter(iface, delay_ms, loss_ms, pkt_loss)
    else:
        res = _win_limiter(delay_ms, pkt_loss)
    net_state.limiter_active = bool(res and res[0])
    if net_state.limiter_active and iface: net_state.interface = iface
    return res

def stop_limiter(iface):
    net_state.limiter_active = False
    if PLATFORM == "linux" and iface:
        threading.Thread(target=_clear, args=(iface,), daemon=True).start()
    else: _win_stop()

def apply_blocker(iface):
    res = _linux_blocker(iface) if PLATFORM == "linux" else _win_blocker()
    net_state.blocker_active = bool(res and res[0])
    if net_state.blocker_active and iface: net_state.interface = iface
    return res

def stop_blocker(iface):
    net_state.blocker_active = False
    if PLATFORM == "linux" and iface:
        threading.Thread(target=_clear, args=(iface,), daemon=True).start()
    else: _win_stop()

def toggle_blocker(iface):
    if net_state.blocker_active: stop_blocker(iface)
    else: apply_blocker(iface)


def stop_all(iface="", wait=False):
    """wait=True runs the cleanup before returning (needed on quit, where a
    background thread would be killed before tc finishes)."""
    iface = iface or net_state.interface
    # only run cleanup if something was actually activated
    if not net_state.limiter_active and not net_state.blocker_active:
        net_state.limiter_active = False
        net_state.blocker_active = False
        return
    net_state.limiter_active = False
    net_state.blocker_active = False
    if PLATFORM == "linux" and iface:
        if wait: _clear(iface)
        else: threading.Thread(target=_clear, args=(iface,), daemon=True).start()
    elif PLATFORM == "windows":
        _win_stop()

# ── ping monitor ──────────────────────────────────────────────────────────────

def _ping_once(host):
    try:
        if PLATFORM == "windows":
            out = subprocess.check_output(
                ["ping","-n","1","-w","1000",host],
                stderr=subprocess.DEVNULL, timeout=3
            ).decode(errors="ignore")
        else:
            out = subprocess.check_output(
                ["ping","-c","1","-W","1",host],
                stderr=subprocess.DEVNULL, timeout=3
            ).decode()
        for line in out.splitlines():
            if "time=" in line.lower():
                for part in line.split():
                    if "time=" in part.lower():
                        val = part.split("=")[-1].replace("ms","").strip("<")
                        try: return float(val)
                        except: pass
    except: pass
    return None

def start_monitor(host="8.8.8.8", interval=1.0):
    net_state.monitor_active = True
    net_state.ping_history   = []

    def _loop():
        while net_state.monitor_active:
            rtt = _ping_once(host)
            net_state.ping_current = rtt
            net_state.ping_history.append(rtt)
            if len(net_state.ping_history) > 60:
                net_state.ping_history.pop(0)
            valid = [x for x in net_state.ping_history if x is not None]
            if valid:
                net_state.ping_min = min(valid)
                net_state.ping_max = max(valid)
                net_state.ping_avg = sum(valid)/len(valid)
            else:
                net_state.ping_min = None
                net_state.ping_avg = None
                net_state.ping_max = None
            time.sleep(interval)

    threading.Thread(target=_loop, daemon=True).start()

def stop_monitor():
    net_state.monitor_active = False
