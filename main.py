# TaskLight · main.py
# Original work by somore100 · https://github.com/somore100/tasklight
# Copyright (c) 2026 somore100 · SPDX-License-Identifier: LicenseRef-TaskLight-1.0

"""TaskLight V5 — main.py"""
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import atexit, threading, os, sys, time
import version, feedback, feedback_ui, applog, log_ui
import mouse_accel, mouse_accel_input
import crosshair, crosshair_overlay
import macro_builder_ui
from tkinter import colorchooser
import settings, state, config, recorder, player, humanizer, presets, network, fps, duplicator, sysmon, injector, session_switch, hotkeys
from network import net_state as _ns
from sysmon import sys_state as _ss
from fps import fps_state as _fs2
from duplicator import dup_state as _ds

# ── boot ──────────────────────────────────────────────────────────────────────
settings.load()
applog.setup()
injector.setup()   # detect evdev/uinput or fall back to pyautogui
state.ghost_mode_active = bool(settings.get("ghost_mode"))

# ── theme ─────────────────────────────────────────────────────────────────────
THEMES = {
    "dark":  {"bg":"#161616","bg2":"#202020","bg3":"#1a1a1a","bg4":"#2a2a2a",
              "fg":"#d0d0d0","fg2":"#777777","fg3":"#3a3a3a",
              "red":"#c05050","blue":"#4a8fc4","green":"#50a870",
              "orange":"#c48840","accent":"#4a8fc4","sep":"#252525"},
    "light": {"bg":"#f0f0f0","bg2":"#e2e2e2","bg3":"#d8d8d8","bg4":"#c8c8c8",
              "fg":"#111111","fg2":"#555555","fg3":"#aaaaaa",
              "red":"#b02020","blue":"#1a5a9a","green":"#1a7a40",
              "orange":"#9a5800","accent":"#1a5a9a","sep":"#cccccc"},
}
_tw = []
_ttk_style = None  # set after root created

def T(k): return THEMES[settings.get("theme")][k]
def _reg(w,p,k): _tw.append((w,p,k)); return w

def _apply_ttk_style():
    """Style ttk widgets to match current theme."""
    global _ttk_style
    if _ttk_style is None: return
    bg=T("bg2"); fg=T("fg"); bg3=T("bg3")
    _ttk_style.configure("Vertical.TScrollbar",
                         background=bg3, troughcolor=T("bg"),
                         bordercolor=T("bg"), arrowcolor=fg,
                         darkcolor=bg3, lightcolor=bg3)
    _ttk_style.map("Vertical.TScrollbar",
                   background=[("active",T("bg4")),("!active",bg3)])

def apply_theme():
    for w,p,k in _tw:
        try: w.config(**{p:T(k)})
        except: pass
    _apply_ttk_style()

def set_theme(name):
    settings.set("theme",name)
    apply_theme()

# ── hotkeys ───────────────────────────────────────────────────────────────────
# GlobalListener (hotkeys.py) delivers already-normalized lowercase key-name
# strings ("a", "f6", "ctrl", "shift", ...) regardless of backend, so this
# code never has to know whether evdev or pynput is behind it.
_mods = set()
_MOD  = {"ctrl","shift","alt","cmd","super"}
def _kn(key): return key.lower() if isinstance(key,str) else ""
def _is_mod(k): return any(m in _kn(k) for m in _MOD)
def _cur_mods(): return frozenset(m for m in _MOD if any(m in p for p in _mods))
def _parse(hk):
    parts=[p.strip().lower() for p in hk.split("+")]
    mods=frozenset(p for p in parts if p in _MOD)
    keys=[p for p in parts if p not in _MOD]
    return mods, keys[-1] if keys else ""
def _matches(hk,key,loose=False):
    """loose=True: extra held modifiers are tolerated (used for Stop/Quit so a
    stuck or macro-held Shift/Ctrl can't disable the emergency keys)."""
    if not hk: return False   # empty keybind = disabled (see "Clear all keybinds")
    mods,main=_parse(hk)
    if not main: return False
    cur=_cur_mods()
    return (mods<=cur if loose else cur==mods) and _kn(key)==main

# ── QUIT (always first) ───────────────────────────────────────────────────────
def emergency_quit():
    state.quit_flag=state.stop_flag=True
    state.is_recording=state.is_playing=False
    mouse_accel_input.engine.stop()   # give the mouse back first
    try: _xhair.hide()
    except NameError: pass
    humanizer.stop_jitter_solo(); humanizer.stop_clicker_solo()
    duplicator.stop_solo(); fps.stop_monitor(); sysmon.stop()
    injector.close()
    # always stop network features on exit
    iface = ""
    try: iface = _iface_var.get()
    except: pass
    network.stop_all(iface, wait=True)
    settings.save()
    try: root.destroy()
    except: pass
    sys.exit(0)

# ── core ──────────────────────────────────────────────────────────────────────
_ml=_kl=None
def toggle_record(from_button=False):
    if state.is_recording:
        _finish_recording(from_button,"hk_record"); return
    if not _stop_playback(): return       # never record our own playback
    global _ml,_kl
    _ml,_kl=recorder.start_recording(); set_status("recording")

def _finish_recording(from_button,hk):
    """from_button: stopped by clicking in the window, else by the hotkey `hk`."""
    global _ml,_kl
    if _ml is None: return
    if from_button: recorder.trim_stop_click(state.events)
    else:           recorder.trim_stop_hotkey(state.events,settings.get(hk))
    recorder.stop_recording(_ml,_kl); _ml=_kl=None
    state.current_preset_name=""
    set_status("idle",f"({len(state.events)} events)")
    _refresh_mini()

def _stop_playback():
    """True once nothing is playing."""
    if _play_thread and _play_thread.is_alive():
        state.stop_flag=True
        _play_thread.join(1.0)
        if _play_thread.is_alive(): return False
    return True

_play_thread=None
_builder=None      # the on-screen macro builder, created with the Playback settings

def _activity():
    if state.is_recording: return "recording"
    if _play_thread and _play_thread.is_alive(): return "playing"
    return None

def open_builder():
    if state.is_recording: _finish_recording(True,"hk_record")
    if not _stop_playback(): return
    reason=_builder.open()
    if reason:
        messagebox.showerror("TaskLight",f"The on-screen builder is unavailable:\n{reason}")

def _say_how_to_stop():
    key=(settings.get("hk_stop") or "").upper()
    pause=(settings.get("hk_pause") or "").upper()
    button="■ on the toolbar" if _builder and _builder.is_open else "■ Stop in TaskLight"
    text=f"Playing: press {key} to stop, or click {button}" if key else f"Playing: click {button} to stop"
    if pause: text+=f"  ·  {pause} pauses"
    try: macro_builder_ui.show_banner(root,text,state.events)
    except Exception as ex: applog.log.warning("stop note not shown: %s",ex)

def start_playback(from_button=False):
    global _play_thread
    if state.is_recording: _finish_recording(from_button,"hk_play")
    if not state.events: set_status("idle","nothing recorded"); return
    if _play_thread and _play_thread.is_alive():
        if not state.stop_flag:                 # already playing: Play resumes a pause
            if state.pause_flag: toggle_pause()
            return
        _play_thread.join(0.5)                  # stop requested: let it wind down
        if _play_thread.is_alive(): return
    state.stop_flag=state.pause_flag=False      # a previous Stop must not block this run
    _push_settings(); set_status("playing")
    delay=_builder.before_play() if _builder else 0   # its markers must not catch the clicks
    _say_how_to_stop()
    def _run():
        try:
            if delay: time.sleep(delay)
            speed=_sf(speed_var.get(),1.0)
            loops=0 if infinite_var.get() else _si(loop_var.get(),1)
            player.play(speed=speed,loop=loops)
        finally:
            if not state.stop_flag: set_status("idle")
    _play_thread=threading.Thread(target=_run,daemon=True)
    _play_thread.start()

def toggle_pause():
    if _activity()!="playing" or state.stop_flag: return
    state.pause_flag=not state.pause_flag
    key=(settings.get("hk_pause") or "").upper()
    on=f"press {key}" if key else "press Play"
    if not state.pause_flag:
        set_status("playing"); text="Playing"
    else:
        text=f"Paused: {on} to go on"
        set_status("playing",text)
    try: macro_builder_ui.show_banner(root,text,state.events,ms=2500)
    except Exception as ex: applog.log.warning("pause note not shown: %s",ex)

def stop_all(from_button=False):
    if state.is_recording: _finish_recording(from_button,"hk_stop")
    state.stop_flag    = True
    state.pause_flag   = False
    state.is_recording = False
    state.is_playing   = False
    # release held keys after a short delay
    def _release():
        time.sleep(0.15)
        try: injector.release_all()
        except: pass
    threading.Thread(target=_release, daemon=True).start()
    set_status("stopped")

def _sf(v,d=1.0):
    try: return float(v)
    except: return d
def _si(v,d=1):
    try: return int(v)
    except: return d

def _push_settings():
    s=settings.set
    for k,v in [
        ("speed",speed_var.get()),("loops",loop_var.get()),
        ("infinite",infinite_var.get()),("human_enabled",human_var.get()),
        ("delay_addon",delay_addon_var.get()),("delay_min",delay_min_var.get()),
        ("delay_max",delay_max_var.get()),("smooth_addon",smooth_addon_var.get()),
        ("smooth_steps",smooth_steps_var.get()),("jitter_addon",jitter_addon_var.get()),
        ("jitter_px",jitter_px_var.get()),("jitter_max",jitter_max_var.get()),
        ("jitter_aggression",jitter_agg_var.get()),
        ("clicker_addon",clicker_addon_var.get()),
        ("clicker_cps_base",cps_base_var.get()),("clicker_cps_loss",cps_loss_var.get()),
        ("clicker_cps_min",cps_min_var.get()),("clicker_cps_max",cps_max_var.get()),
        ("clicker_hold_min",hold_min_var.get()),("clicker_hold_max",hold_max_var.get()),
        ("clicker_burst_chance",burst_chance_var.get()),
        ("clicker_burst_min",burst_min_var.get()),("clicker_burst_max",burst_max_var.get()),
        ("clicker_slip_chance",slip_var.get()),("failsafe",failsafe_var.get()),
        ("net_ping_host",host_var.get()),("net_show_mini_ping",show_mini_ping_var.get()),
        ("dup_enabled",dup_enabled_var.get()),("dup_addon",dup_addon_var.get()),
        ("dup_count",dup_count_var.get()),("dup_gap_ms",dup_gap_var.get()),
        ("dup_mode",dup_mode_var.get()),("dup_use_jitter",dup_jitter_var.get()),
        ("dup_button",dup_btn_var.get()),("clicker_button",clicker_btn_var.get()),
        ("fps_show_mini",fps_show_mini_var.get()),("fps_prefer_gpu",fps_prefer_gpu_var.get()),
        ("sysmon_enabled",sysmon_enabled_var.get()),("sysmon_interval",sysmon_interval_var.get()),
        ("sysmon_show_cpu",sysmon_cpu_var.get()),("sysmon_show_ram",sysmon_ram_var.get()),
        ("sysmon_show_gpu",sysmon_gpu_var.get()),("sysmon_show_disk",sysmon_disk_var.get()),
        ("sysmon_show_net",sysmon_net_var.get()),("sysmon_show_temp",sysmon_temp_var.get()),
        ("sysmon_show_mini",sysmon_mini_var.get()),("sysmon_show_cores",sysmon_cores_var.get()),
    ]: s(k,v)
    for k,var in _kb_vars.items():
        val=var.get().strip().lower()
        if val: s(k,val)

# ── hotkey listener ───────────────────────────────────────────────────────────
def _on_press(key):
    if _is_mod(key): _mods.add(_kn(key)); return

    # if we're capturing a keybind, let the capture listener handle it
    # but still allow stop (F8 default) as emergency escape from capture
    try: capturing = _kb_capturing[0]
    except NameError: capturing = None
    if capturing:
        # only allow stop hotkey to escape capture mode
        if _matches(settings.get("hk_stop"), key, loose=True):
            _kb_capturing[0] = None
            _kb_held_mods.clear()
            root.after(0, stop_all)
        return   # block all other hotkeys during capture

    acts={
        "hk_quit":emergency_quit,"hk_record":toggle_record,
        "hk_play":start_playback,"hk_stop":stop_all,"hk_pause":toggle_pause,
        "hk_jitter_solo":lambda:(_jitter_hk()),
        "hk_clicker_solo":lambda:(_clicker_hk()),
        "hk_net_blocker":lambda:(_blocker_hk()),
        "hk_dup_solo":lambda:(_dup_hk()),
        "hk_ghost":lambda:(_ghost_hk()),
        "hk_show":lambda:(toggle_window()),
        "hk_crosshair":lambda:(toggle_crosshair()),
    }
    for hk,fn in acts.items():
        if _matches(settings.get(hk),key,loose=hk in ("hk_stop","hk_quit")):
            root.after(0,fn); return
def _on_release(key): _mods.discard(_kn(key))
def _jitter_hk():  humanizer.toggle_jitter_solo();  _refresh_mini()
def _clicker_hk(): humanizer.toggle_clicker_solo(); _refresh_mini()
def _dup_hk():     _toggle_dup_solo()
def toggle_ghost_mode():
    state.ghost_mode_active = not state.ghost_mode_active
    settings.set("ghost_mode", state.ghost_mode_active)
    try: ghost_var.set(state.ghost_mode_active)
    except NameError: pass
    _refresh_mini()
def _ghost_hk(): toggle_ghost_mode()
def _blocker_hk():
    iface=_iface_var.get()
    if iface: network.toggle_blocker(iface); _refresh_mini(); _refresh_blocker_ui()

_hkl=hotkeys.GlobalListener(on_press=_on_press,on_release=_on_release)
_hkl.start()
applog.log.info("hotkey backend=%s %s",hotkeys.BACKEND,hotkeys.BACKEND_WARNING)

# ── root ──────────────────────────────────────────────────────────────────────
root=tk.Tk()
root.report_callback_exception=lambda kind,value,tb: applog.log.error(
    "error in a window action",exc_info=(kind,value,tb))
# remove a netem rule left behind by a previous crash (background, non-blocking)
threading.Thread(target=network.cleanup_stale,
                 args=(settings.get("net_iface") or "",),daemon=True).start()
root.title("TaskLight")
root.minsize(320,200)
root.configure(bg=T("bg"))
root.attributes("-topmost",settings.get("always_on_top"))
root.protocol("WM_DELETE_WINDOW",emergency_quit)
_reg(root,"bg","bg")

# init ttk style
import tkinter.ttk as _ttk_mod
_ttk_style = _ttk_mod.Style(root)
_ttk_style.theme_use("clam")
_apply_ttk_style()

# placeholder for _iface_var (used in emergency_quit)
_iface_var=tk.StringVar(value=settings.get("net_iface") or "")

# ── status ────────────────────────────────────────────────────────────────────
_SI={"idle":"●","recording":"⏺","playing":"▶","stopped":"■",
     "jitter solo":"◈","clicker solo":"◈","saved":"✓","error":"✗"}
_SC={"idle":"fg2","recording":"red","playing":"blue","stopped":"orange",
     "jitter solo":"green","clicker solo":"green","saved":"green","error":"red"}
def set_status(k,extra=""):
    icon=_SI.get(k,"●"); color=T(_SC.get(k,"fg2"))
    status_var.set(f"{icon}  {k.title()}{'  '+extra if extra else ''}")
    status_lbl.config(fg=color)

# ── widget factories ──────────────────────────────────────────────────────────
def Wf(p,bk="bg",**kw):
    f=tk.Frame(p,bg=T(bk),**kw); _reg(f,"bg",bk); return f
def Wl(p,text,sz=9,ck="fg2",anchor="w",**kw):
    w=tk.Label(p,text=text,font=("Helvetica",sz),bg=T("bg"),fg=T(ck),anchor=anchor,**kw)
    _reg(w,"bg","bg"); _reg(w,"fg",ck); return w
def We(p,var,w=7,bk="bg2"):
    # use bg3 for entries so they're darker than panels, not stark white
    entry_bg = "bg3" if bk=="bg2" else bk
    e=tk.Entry(p,textvariable=var,width=w,bg=T(entry_bg),fg=T("fg"),
               insertbackground=T("accent"),relief="flat",font=("Helvetica",10),
               highlightthickness=1,highlightbackground=T("fg3"),
               highlightcolor=T("accent"),disabledbackground=T("bg2"),
               disabledforeground=T("fg3"))
    _reg(e,"bg",entry_bg);_reg(e,"fg","fg")
    _reg(e,"insertbackground","accent")
    _reg(e,"highlightbackground","fg3")
    _reg(e,"highlightcolor","accent")
    return e
def Wc(p,text,var,cmd=None,sz=9,bk="bg"):
    kw=dict(bg=T(bk),fg=T("fg"),selectcolor=T("bg2"),activebackground=T(bk),
            activeforeground=T("fg"),font=("Helvetica",sz),anchor="w",relief="flat",bd=0)
    if cmd: kw["command"]=cmd
    w=tk.Checkbutton(p,text=text,variable=var,**kw)
    _reg(w,"bg",bk);_reg(w,"fg","fg");_reg(w,"selectcolor","bg2");_reg(w,"activebackground",bk)
    return w

def Wrb(parent, text, var, val, cmd=None, bk="bg2", sz=8):
    """Themed radiobutton."""
    w=tk.Radiobutton(parent,text=text,variable=var,value=val,
                     bg=T(bk),fg=T("fg"),selectcolor=T("bg3"),
                     activebackground=T(bk),activeforeground=T("fg"),
                     font=("Helvetica",sz),relief="flat",bd=0)
    if cmd: w.config(command=cmd)
    _reg(w,"bg",bk);_reg(w,"fg","fg")
    _reg(w,"selectcolor","bg3");_reg(w,"activebackground",bk)
    return w
def Wb(p,text,cmd,bg="bg2",fg="fg",hover="bg3",sz=10,**kw):
    b=tk.Button(p,text=text,command=cmd,bg=T(bg),fg=T(fg),
                activebackground=T(hover),activeforeground=T(fg),
                relief="flat",font=("Helvetica",sz,"bold"),cursor="hand2",bd=0,**kw)
    _reg(b,"bg",bg);_reg(b,"fg",fg);_reg(b,"activebackground",hover)
    b.bind("<Enter>",lambda _:b.config(bg=T(hover)))
    b.bind("<Leave>",lambda _:b.config(bg=T(bg)))
    return b
def Wsep(p):
    f=tk.Frame(p,bg=T("sep"),height=1); _reg(f,"bg","sep")
    f.pack(fill="x",pady=2); return f

# ── collapsible section ───────────────────────────────────────────────────────
class Section:
    all=[]
    def __init__(self,parent,title,key,padx=10):
        self._key=key; self._open=bool(settings.get(key)); self._px=padx
        self.title=title
        self.box=Wf(parent); self.box.pack(fill="x")
        Section.all.append(self)
        self.hdr=Wf(self.box); self.hdr.pack(fill="x",padx=padx,pady=(4,0))
        self._arr=tk.Label(self.hdr,text="▼" if self._open else "▶",
                           font=("Helvetica",8),cursor="hand2",bg=T("bg"),fg=T("fg3"))
        _reg(self._arr,"bg","bg");_reg(self._arr,"fg","fg3")
        self._arr.pack(side="left",padx=(0,4))
        lbl=tk.Label(self.hdr,text=title.upper(),font=("Helvetica",8,"bold"),
                     cursor="hand2",bg=T("bg"),fg=T("fg3"))
        _reg(lbl,"bg","bg");_reg(lbl,"fg","fg3"); lbl.pack(side="left")
        self.body=Wf(self.box)
        if self._open: self.body.pack(fill="x",padx=padx,pady=(1,3),after=self.hdr)
        for w in (self.hdr,self._arr,lbl): w.bind("<Button-1>",self._toggle)
    def expand(self,open_):
        """Show or hide the body (does not change the saved state)."""
        self._open=open_; self._arr.config(text="▼" if open_ else "▶")
        if open_: self.body.pack(fill="x",padx=self._px,pady=(1,3),after=self.hdr)
        else:     self.body.pack_forget()
    def _toggle(self,_=None):
        self._open=not self._open; settings.set(self._key,self._open)
        if self._open:
            self.body.pack(fill="x",padx=self._px,pady=(1,3),after=self.hdr); self._arr.config(text="▼")
        else:
            self.body.pack_forget(); self._arr.config(text="▶")

# ══════════════════════════════════════════════════════════════════════════════
#  TITLE BAR
# ══════════════════════════════════════════════════════════════════════════════
title_row=Wf(root); title_row.pack(fill="x",pady=(8,2),padx=8)
tl=tk.Label(title_row,text="TaskLight",font=("Helvetica",13,"bold"),
            bg=T("bg"),fg=T("fg"))
_reg(tl,"bg","bg"); _reg(tl,"fg","fg"); tl.pack(side="left",padx=4)

def _fit_mini():
    """Mini mode: size the window to its content (no empty black area)."""
    if settings.get("mini_mode"):
        root.minsize(320,1)      # the full-window minimum would leave empty space
        root.update_idletasks()
        h=root.winfo_reqheight()
        if root.winfo_height()!=h or root.winfo_width()!=320:
            root.geometry(f"320x{h}")

def _fit_full():
    """Full view: tall enough to be usable, never taller than the screen."""
    root.update_idletasks()
    w=max(400,root.winfo_reqwidth())
    h=min(660,root.winfo_screenheight()-120)
    root.geometry(f"{w}x{h}")

def toggle_mini():
    mini=not settings.get("mini_mode"); settings.set("mini_mode",mini)
    if mini: full_outer.pack_forget(); mini_btn.config(text="⊞"); _fit_mini()
    else:    root.minsize(320,200); full_outer.pack(fill="both",expand=True); _fit_full(); mini_btn.config(text="⊟")
    _refresh_mini()

# ── frameless window (own drag area + close button instead of the WM title bar)
_drag={"x":0,"y":0}
def _drag_start(ev): _drag["x"],_drag["y"]=ev.x_root-root.winfo_x(),ev.y_root-root.winfo_y()
def _drag_move(ev):  root.geometry(f"+{ev.x_root-_drag['x']}+{ev.y_root-_drag['y']}")

def _apply_frameless(on):
    try:
        root.withdraw(); root.overrideredirect(bool(on)); root.deiconify()
        if on: close_btn.pack(side="right",padx=2,before=mini_btn)
        else:  close_btn.pack_forget()
        root.attributes("-topmost",bool(settings.get("always_on_top")))
    except Exception: pass

def toggle_window():
    """Hide the window (TaskLight keeps running; hotkeys still work) or show it."""
    try:
        if root.state()=="withdrawn":
            root.deiconify(); root.lift()
            root.attributes("-topmost",bool(settings.get("always_on_top")))
            applog.log.info("window shown")
        else:
            root.withdraw(); applog.log.info("window hidden")
    except Exception as ex:
        applog.log.warning("show/hide failed: %s",ex)

def hide_now():
    """Hide only if there is a hotkey to bring the window back."""
    if not settings.get("hk_show"):
        messagebox.showinfo("TaskLight","Set a 'Show / hide window' key in Keybinds first, "
                            "otherwise you could not get the window back.")
        return
    toggle_window()

def toggle_aot():
    v=not settings.get("always_on_top"); settings.set("always_on_top",v)
    root.attributes("-topmost",v)
    aot_btn.config(fg=T("accent") if v else T("fg3"))

def set_layout(name):
    settings.set("layout",name)
    _rebuild_human_layout()

for text,cmd,attr_name in [
    ("⊟",toggle_mini,"mini_btn"),
    ("📌",toggle_aot,"aot_btn"),
]:
    b=tk.Button(title_row,text=text,command=cmd,bg=T("bg"),fg=T("fg2"),
                relief="flat",font=("Helvetica",11),cursor="hand2",
                activebackground=T("bg"),bd=0)
    _reg(b,"bg","bg");_reg(b,"fg","fg2");_reg(b,"activebackground","bg")
    b.pack(side="right",padx=2)
    globals()[attr_name]=b

aot_btn.config(fg=T("accent") if settings.get("always_on_top") else T("fg3"))
close_btn=tk.Button(title_row,text="✕",command=lambda:emergency_quit(),bg=T("bg"),fg=T("red"),
                    relief="flat",font=("Helvetica",11,"bold"),cursor="hand2",
                    activebackground=T("bg"),bd=0)
for _w in (title_row,tl):
    _w.bind("<ButtonPress-1>",_drag_start); _w.bind("<B1-Motion>",_drag_move)

status_var=tk.StringVar(value="●  Idle")
status_lbl=tk.Label(root,textvariable=status_var,font=("Helvetica",9),
                    bg=T("bg"),fg=T("fg2"),anchor="w")
_reg(status_lbl,"bg","bg");_reg(status_lbl,"fg","fg2")
status_lbl.pack(fill="x",padx=12,pady=(0,2))

# version, at the right end of the status line (visible in mini mode too)
_build="" if version.BUILD=="source" else f"  ·  {version.BUILD}"
ver_lbl=tk.Label(status_lbl,text=f"v{version.APP_VERSION}{_build}",font=("Helvetica",7),
                 bg=T("bg"),fg=T("fg3"),bd=0,pady=0)
_reg(ver_lbl,"bg","bg"); _reg(ver_lbl,"fg","fg3")
ver_lbl.place(relx=1.0,rely=0.5,anchor="e")

# ── mini indicators row ───────────────────────────────────────────────────────
mini_row=Wf(root); mini_row.pack(fill="x",padx=12,pady=(0,1))

# second line — system stats
sys_mini_lbl=tk.Label(root,text="",font=("Courier",8),bg=T("bg"),fg=T("fg2"),anchor="w")
_reg(sys_mini_lbl,"bg","bg"); _reg(sys_mini_lbl,"fg","fg2")
sys_mini_lbl.pack(fill="x",padx=12,pady=(0,3))
_mini_labels={}
for key,text,col in [
    ("jitter","◈ Jitter","green"),("clicker","◈ Clicker","green"),
    ("dup","◈ Dup","green"),("ghost","👻 Ghost","accent"),
    ("blocker","⛔ Blocked","red"),("ping","◎ --","blue"),("fps",None,"green")]:
    lbl=tk.Label(mini_row,text="",font=("Helvetica",8),bg=T("bg"),fg=T(col))
    _reg(lbl,"bg","bg");_reg(lbl,"fg",col)
    _mini_labels[key]=lbl

def _refresh_mini():
    # build list of (label_widget, text) for active items only
    items=[]
    if state.jitter_solo_active:   items.append((_mini_labels["jitter"],"◈ Jitter"))
    if state.clicker_solo_active:  items.append((_mini_labels["clicker"],"◈ Clicker"))
    if _ds.solo_active:            items.append((_mini_labels["dup"],"◈ Dup"))
    if state.ghost_mode_active:    items.append((_mini_labels["ghost"],"👻 Ghost"))
    if _ns.blocker_active:         items.append((_mini_labels["blocker"],"⛔ Blocked"))
    if _ns.monitor_active and show_mini_ping_var.get():
        rtt=_ns.ping_current
        items.append((_mini_labels["ping"],f"◎ {rtt:.0f}ms" if rtt is not None else "◎ --"))
    if _fs2.active and settings.get("fps_show_mini"):
        cur=_fs2.current
        items.append((_mini_labels["fps"],f"{cur:.0f}fps" if cur is not None else "--fps"))

    # hide all first
    for lbl in _mini_labels.values():
        lbl.pack_forget()
        lbl.config(text="")

    # pack only active ones, left to right, no gaps
    for lbl,text in items:
        lbl.config(text=text)
        lbl.pack(side="left",padx=(0,8))
    # Tk doesn't shrink a frame when its last child is removed
    if not items: mini_row.config(height=1)

    # system stats line
    if _ss.active and settings.get("sysmon_show_mini"):
        sys_mini_lbl.config(text=sysmon.mini_str(
            show_cpu  = settings.get("sysmon_show_cpu"),
            show_ram  = settings.get("sysmon_show_ram"),
            show_gpu  = settings.get("sysmon_show_gpu"),
            show_disk = settings.get("sysmon_show_disk"),
            show_net  = settings.get("sysmon_show_net"),
            show_temp = settings.get("sysmon_show_temp"),
        ))
    else:
        sys_mini_lbl.config(text="")
    if sys_mini_lbl.cget("text"):
        sys_mini_lbl.pack(fill="x",padx=12,pady=(0,3),after=mini_row)
    else:
        sys_mini_lbl.pack_forget()
    try: _fit_mini()
    except Exception: pass

Wsep(root)

# ── main buttons ──────────────────────────────────────────────────────────────
btn_row=Wf(root); btn_row.pack(fill="x",padx=10,pady=4)
rb=Wb(btn_row,"⏺  Record",lambda:toggle_record(from_button=True),pady=6,padx=4)
pb=Wb(btn_row,"▶  Play",  lambda:start_playback(from_button=True),pady=6,padx=4)
sb=Wb(btn_row,"■  Stop",  lambda:stop_all(from_button=True),pady=6,padx=4)
rb.config(fg=T("red"),activeforeground=T("red")); _reg(rb,"fg","red")
pb.config(fg=T("blue"),activeforeground=T("blue")); _reg(pb,"fg","blue")
bb=Wb(btn_row,"✚  Build",open_builder,pady=6,padx=4)
for i,b in enumerate([rb,pb,sb,bb]):
    b.grid(row=0,column=i,sticky="ew",padx=2); btn_row.columnconfigure(i,weight=1)
Wsep(root)

# ── scrollable container ──────────────────────────────────────────────────────
full_outer=Wf(root); full_outer.pack(fill="both",expand=True)
_canvas=tk.Canvas(full_outer,bg=T("bg"),highlightthickness=0,bd=0)
_reg(_canvas,"bg","bg")
_sb=ttk.Scrollbar(full_outer,orient="vertical",command=_canvas.yview)
_canvas.configure(yscrollcommand=_sb.set)
_sb.pack(side="right",fill="y"); _canvas.pack(side="left",fill="both",expand=True)
_inner=Wf(_canvas); _cwin=_canvas.create_window((0,0),window=_inner,anchor="nw")
def _fit_scroll():
    # never smaller than the window: Tk would let you scroll into empty space
    height=max(_inner.winfo_reqheight(),_canvas.winfo_height())
    _canvas.configure(scrollregion=(0,0,_canvas.winfo_width(),height))
def _on_fc(e): _fit_scroll()
def _on_cc(e): _canvas.itemconfig(_cwin,width=e.width); _fit_scroll()
_inner.bind("<Configure>",_on_fc); _canvas.bind("<Configure>",_on_cc)
def _scroll(e):
    if e.num==4 or e.delta>0:   _canvas.yview_scroll(-1,"units")
    elif e.num==5 or e.delta<0: _canvas.yview_scroll(1,"units")
root.bind("<MouseWheel>",_scroll); root.bind("<Button-4>",_scroll); root.bind("<Button-5>",_scroll)
_dy=[0]
def _mp(e): _dy[0]=e.y_root
def _md(e): dy=_dy[0]-e.y_root; _dy[0]=e.y_root; _canvas.yview_scroll(int(dy/5),"units")
root.bind("<Button-2>",_mp); root.bind("<B2-Motion>",_md)

# ══════════════════════════════════════════════════════════════════════════════
#  PLAYBACK
# ══════════════════════════════════════════════════════════════════════════════
sec_pb=Section(_inner,"Playback","sec_playback")
b=sec_pb.body
r0=Wf(b); r0.pack(fill="x",pady=2)
Wl(r0,"Speed").pack(side="left")
speed_var=tk.StringVar(value=settings.get("speed"))
We(r0,speed_var,5).pack(side="left",padx=(4,14))
Wl(r0,"Loops").pack(side="left")
loop_var=tk.StringVar(value=settings.get("loops"))
We(r0,loop_var,5).pack(side="left",padx=(4,0))
r1=Wf(b); r1.pack(fill="x",pady=2)
infinite_var=tk.BooleanVar(value=settings.get("infinite"))
Wc(r1,"Infinite loop",infinite_var).pack(side="left")
failsafe_var=tk.BooleanVar(value=settings.get("failsafe"))
Wc(r1,"Failsafe (corner stop)",failsafe_var).pack(side="left",padx=(14,0))
Wsep(_inner)

# ── on-screen macro builder ───────────────────────────────────────────────────
builder_hide_var=tk.BooleanVar(value=settings.get("builder_hide_running"))
builder_hide_var.trace_add("write",
    lambda *_: settings.set("builder_hide_running",builder_hide_var.get()))
def _builder_set(events,start_pos):
    state.events=events; state.start_pos=start_pos
    set_status("idle",f"({len(events)} events)")
def _builder_save(name,events):
    presets.save_inapp(name,events)
    set_status("saved",f"'{name}' in-app"); _refresh_load_list()
def _builder_saved():
    _refresh_load_list()
    return [(f"{name}  [in-app]" if fmt=="inapp" else f"{name}  [{fmt}]",(name,path,fmt))
            for name,path,fmt in _load_items]
def _builder_load(key):
    name,path,fmt=key
    evts=presets.load_inapp(name) if fmt=="inapp" else presets.load_file(path)
    _builder_set(evts,None); state.current_preset_name=name; preset_name_var.set(name)
_builder=macro_builder_ui.Builder(root,T,lambda:(state.events,state.start_pos),_builder_set,
    _activity,run=lambda:start_playback(from_button=True),
    stop_key=lambda:settings.get("hk_stop"),speed_var=speed_var,loop_var=loop_var,
    infinite_var=infinite_var,hide_var=builder_hide_var,
    stop=lambda:stop_all(from_button=True),pause=toggle_pause,paused=lambda:state.pause_flag,save=_builder_save,prefs=settings,
    saved=_builder_saved,load=_builder_load)

# ══════════════════════════════════════════════════════════════════════════════
#  HUMAN MODE
# ══════════════════════════════════════════════════════════════════════════════
sec_hm=Section(_inner,"Human Mode","sec_human")
hb=sec_hm.body
human_var=tk.BooleanVar(value=settings.get("human_enabled"))
ht=Wf(hb); ht.pack(fill="x",pady=(0,6))
Wc(ht,"Enable human mode",human_var,sz=10).pack(side="left")

ghost_hk_disp=(settings.get("hk_ghost") or "no key").upper()
ghost_var=tk.BooleanVar(value=state.ghost_mode_active)
def _ghost_toggle_from_ui():
    state.ghost_mode_active = ghost_var.get()
    settings.set("ghost_mode", state.ghost_mode_active)
    _refresh_mini()
Wc(ht,f"👻 Ghost mode [{ghost_hk_disp}] (clicks suppressed)",ghost_var,
   cmd=_ghost_toggle_from_ui,sz=10).pack(side="left",padx=(12,0))

def _mf(p):
    f=tk.Frame(p,bg=T("bg2"),highlightthickness=1,highlightbackground=T("bg3"))
    _reg(f,"bg","bg2");_reg(f,"highlightbackground","bg3"); return f
def _mt(p,text,ck="accent"):
    l=tk.Label(p,text=text,font=("Helvetica",9,"bold"),bg=T("bg2"),fg=T(ck),anchor="w")
    _reg(l,"bg","bg2");_reg(l,"fg",ck); l.pack(fill="x",padx=6,pady=(4,2))
def _mr(p,pairs):
    f=tk.Frame(p,bg=T("bg2")); _reg(f,"bg","bg2"); f.pack(fill="x",padx=6,pady=1)
    for lbl,var,w in pairs:
        l=tk.Label(f,text=lbl,font=("Helvetica",8),bg=T("bg2"),fg=T("fg2"))
        _reg(l,"bg","bg2");_reg(l,"fg","fg2"); l.pack(side="left")
        e=We(f,var,w,bk="bg3"); e.pack(side="left",padx=(2,10))
def _mc(p,text,var,cmd=None):
    f=tk.Frame(p,bg=T("bg2")); _reg(f,"bg","bg2"); f.pack(fill="x",padx=6,pady=1)
    return Wc(f,text,var,cmd=cmd,bk="bg2")

delay_addon_var  =tk.BooleanVar(value=settings.get("delay_addon"))
delay_min_var    =tk.StringVar(value=settings.get("delay_min"))
delay_max_var    =tk.StringVar(value=settings.get("delay_max"))
smooth_addon_var =tk.BooleanVar(value=settings.get("smooth_addon"))
smooth_steps_var =tk.StringVar(value=settings.get("smooth_steps"))
jitter_addon_var =tk.BooleanVar(value=settings.get("jitter_addon"))
jitter_px_var    =tk.StringVar(value=settings.get("jitter_px"))
jitter_max_var   =tk.StringVar(value=settings.get("jitter_max"))
jitter_agg_var   =tk.StringVar(value=settings.get("jitter_aggression"))
clicker_addon_var=tk.BooleanVar(value=settings.get("clicker_addon"))
clicker_btn_var  =tk.StringVar(value=settings.get("clicker_button") or "left")
cps_base_var     =tk.StringVar(value=settings.get("clicker_cps_base"))
cps_loss_var     =tk.StringVar(value=settings.get("clicker_cps_loss"))
cps_min_var      =tk.StringVar(value=settings.get("clicker_cps_min"))
cps_max_var      =tk.StringVar(value=settings.get("clicker_cps_max"))
hold_min_var     =tk.StringVar(value=settings.get("clicker_hold_min"))
hold_max_var     =tk.StringVar(value=settings.get("clicker_hold_max"))
burst_chance_var =tk.StringVar(value=settings.get("clicker_burst_chance"))
burst_min_var    =tk.StringVar(value=settings.get("clicker_burst_min"))
burst_max_var    =tk.StringVar(value=settings.get("clicker_burst_max"))
slip_var         =tk.StringVar(value=settings.get("clicker_slip_chance"))

def _build_delay(p):
    f=_mf(p); f.pack(fill="both",expand=True,padx=2,pady=2)
    _mt(f,"① Random Delay","blue")
    _mc(f,"Addon (playback)",delay_addon_var).pack(side="left")
    _mr(f,[("min s",delay_min_var,5),("max s",delay_max_var,5)])
    def _reset():
        D=settings.DEFAULTS
        delay_min_var.set(str(D["delay_min"])); delay_max_var.set(str(D["delay_max"]))
    tk.Button(f,text="Reset defaults",command=_reset,bg=T("bg2"),fg=T("fg3"),
              activebackground=T("bg3"),relief="flat",font=("Helvetica",7),
              cursor="hand2",bd=0).pack(anchor="e",padx=6,pady=(0,6))

def _build_smooth(p):
    f=_mf(p); f.pack(fill="both",expand=True,padx=2,pady=2)
    _mt(f,"② Smooth Move","blue")
    _mc(f,"Addon (playback)",smooth_addon_var).pack(side="left")
    _mr(f,[("steps",smooth_steps_var,4)])
    def _reset(): smooth_steps_var.set(str(settings.DEFAULTS["smooth_steps"]))
    tk.Button(f,text="Reset defaults",command=_reset,bg=T("bg2"),fg=T("fg3"),
              activebackground=T("bg3"),relief="flat",font=("Helvetica",7),
              cursor="hand2",bd=0).pack(anchor="e",padx=6,pady=(0,6))

def _build_jitter(p):
    f=_mf(p); f.pack(fill="both",expand=True,padx=2,pady=2)
    _mt(f,"③ Jitter","accent")
    _mc(f,"Addon (playback)",jitter_addon_var).pack(side="left")
    hk=settings.get("hk_jitter_solo").upper()
    jbv=tk.BooleanVar(value=state.jitter_solo_active)
    def _jt(): humanizer.toggle_jitter_solo(); _refresh_mini()
    _mc(f,f"Solo [{hk}] (clicks only)",jbv,cmd=_jt).pack(side="left")
    _mr(f,[("px",jitter_px_var,4),("max",jitter_max_var,4)])
    _mr(f,[("aggression 1-10",jitter_agg_var,3)])
    tk.Label(f,text="Solo mode offsets click position only (not cursor movement)",
             bg=T("bg2"),fg=T("fg3"),font=("Helvetica",7),anchor="w",wraplength=200
             ).pack(fill="x",padx=6)
    def _reset():
        D=settings.DEFAULTS
        jitter_px_var.set(str(D["jitter_px"])); jitter_max_var.set(str(D["jitter_max"]))
        jitter_agg_var.set(str(D["jitter_aggression"]))
    tk.Button(f,text="Reset defaults",command=_reset,bg=T("bg2"),fg=T("fg3"),
              activebackground=T("bg3"),relief="flat",font=("Helvetica",7),
              cursor="hand2",bd=0).pack(anchor="e",padx=6,pady=(0,6))

def _build_clicker(p):
    f=_mf(p); f.pack(fill="both",expand=True,padx=2,pady=2)
    _mt(f,"④ Click Humanizer","accent")
    _mc(f,"Addon (playback)",clicker_addon_var).pack(side="left")
    hk=settings.get("hk_clicker_solo").upper()
    cbv=tk.BooleanVar(value=state.clicker_solo_active)
    def _ct(): humanizer.toggle_clicker_solo(); _refresh_mini()
    _mc(f,f"Solo [{hk}]",cbv,cmd=_ct).pack(side="left")

    # button selector
    br=tk.Frame(f,bg=T("bg2")); _reg(br,"bg","bg2"); br.pack(fill="x",padx=6,pady=(2,0))
    tk.Label(br,text="Button:",bg=T("bg2"),fg=T("fg2"),font=("Helvetica",8)).pack(side="left")
    for label,val in [("Left","left"),("Right","right"),("Both","both")]:
        Wrb(br,label,clicker_btn_var,val,
            cmd=lambda: settings.set("clicker_button",clicker_btn_var.get())
            ).pack(side="left",padx=(4,0))
    _mr(f,[("CPS base",cps_base_var,4),("± loss",cps_loss_var,4)])
    _mr(f,[("hold min s",hold_min_var,5),("hold max s",hold_max_var,5)])
    _mr(f,[("burst %",burst_chance_var,4),("burst min s",burst_min_var,5)])
    _mr(f,[("burst max s",burst_max_var,5),("slip",slip_var,5)])

    # advanced toggle
    adv_var=tk.BooleanVar(value=False)
    adv_frame=tk.Frame(f,bg=T("bg2")); _reg(adv_frame,"bg","bg2")

    def _tog_adv():
        if adv_var.get(): adv_frame.pack(fill="x",padx=6,pady=1,after=adv_chk)
        else: adv_frame.pack_forget()

    adv_chk=tk.Checkbutton(f,text="Advanced (CPS clamp)",variable=adv_var,command=_tog_adv,
                            bg=T("bg2"),fg=T("fg3"),selectcolor=T("bg3"),
                            activebackground=T("bg2"),activeforeground=T("fg3"),
                            font=("Helvetica",7),anchor="w",relief="flat",bd=0)
    _reg(adv_chk,"bg","bg2"); adv_chk.pack(fill="x",padx=6,pady=(2,0))

    # advanced content
    tk.Label(adv_frame,text="Hard clamp so CPS never goes out of range:",
             bg=T("bg2"),fg=T("fg3"),font=("Helvetica",7),anchor="w"
             ).pack(fill="x")
    ar=tk.Frame(adv_frame,bg=T("bg2")); _reg(ar,"bg","bg2"); ar.pack(fill="x")
    for lbl,var in [("CPS min",cps_min_var),("CPS max",cps_max_var)]:
        tk.Label(ar,text=lbl,bg=T("bg2"),fg=T("fg2"),font=("Helvetica",8)).pack(side="left")
        We(ar,var,4,"bg3").pack(side="left",padx=(2,10))

    # tips
    tip=tk.Label(f,text="hold=press dur  burst=hesitation pause  loss=CPS variance  slip=missed click",
                 font=("Helvetica",7),bg=T("bg2"),fg=T("fg3"),
                 justify="left",anchor="w",wraplength=240)
    _reg(tip,"bg","bg2");_reg(tip,"fg","fg3"); tip.pack(fill="x",padx=6,pady=(2,0))

    # defaults button
    def _reset_clicker():
        D=settings.DEFAULTS
        for var,key in [(cps_base_var,"clicker_cps_base"),(cps_loss_var,"clicker_cps_loss"),
                        (cps_min_var,"clicker_cps_min"),(cps_max_var,"clicker_cps_max"),
                        (hold_min_var,"clicker_hold_min"),(hold_max_var,"clicker_hold_max"),
                        (burst_chance_var,"clicker_burst_chance"),(burst_min_var,"clicker_burst_min"),
                        (burst_max_var,"clicker_burst_max"),(slip_var,"clicker_slip_chance")]:
            var.set(str(D[key]))
    tk.Button(f,text="Reset defaults",command=_reset_clicker,
              bg=T("bg2"),fg=T("fg3"),activebackground=T("bg3"),
              relief="flat",font=("Helvetica",7),cursor="hand2",bd=0
              ).pack(anchor="e",padx=6,pady=(0,6))

_hm_layout=Wf(hb); _hm_layout.pack(fill="x")

def _rebuild_human_layout():
    for w in _hm_layout.winfo_children(): w.destroy()
    if settings.get("layout")=="horizontal":
        lc=Wf(_hm_layout); rc=Wf(_hm_layout)
        lc.pack(side="left",fill="both",expand=True)
        rc.pack(side="left",fill="both",expand=True)
        _build_delay(lc); _build_smooth(lc)
        _build_jitter(rc); _build_clicker(rc)
    else:
        _build_delay(_hm_layout); _build_smooth(_hm_layout)
        _build_jitter(_hm_layout); _build_clicker(_hm_layout)

_rebuild_human_layout()
Wsep(_inner)

# ══════════════════════════════════════════════════════════════════════════════
#  PRESETS
# ══════════════════════════════════════════════════════════════════════════════
# ── mouse acceleration ────────────────────────────────────────────────────────
sec_accel=Section(_inner,"Mouse Acceleration  🖱","sec_accel")
ab=sec_accel.body
_accel=mouse_accel_input.engine
accel_on_var=tk.BooleanVar(value=settings.get("accel_enabled"))
accel_curve_var=tk.StringVar(value=settings.get("accel_curve"))
_accel_vars={}

def _accel_apply(*_):
    for key,var in _accel_vars.items(): settings.set(key,var.get().strip())
    settings.set("accel_curve",accel_curve_var.get())
    _accel.config=mouse_accel.AccelConfig.from_settings(settings.get)

def _accel_toggle():
    on=accel_on_var.get()
    settings.set("accel_enabled",on)
    if on: _accel.start()
    else:  _accel.stop()

Wc(ab,"Speed up the pointer when you move fast",accel_on_var,cmd=_accel_toggle,sz=10).pack(fill="x")
accel_status=Wl(ab,"",sz=8,ck="fg3",wraplength=270,justify="left"); accel_status.pack(fill="x",pady=(0,4))
for _label,_key,_hint in [
        ("Pointer speed","accel_sensitivity","How far it moves when you move slowly. 1 = unchanged."),
        ("Fast-move boost","accel_max","The most a fast flick is multiplied by. 2 = twice as far."),
        ("Boost starts at","accel_threshold","Mouse speed where the boost begins. Higher = only quicker moves."),
        ("How quickly","accel_strength","How soon the full boost is reached. Higher = sooner."),
        ("Smoothing (ms)","accel_smoothing","Evens out jumpy boosting. Higher = steadier but slower to react.")]:
    _row=Wf(ab); _row.pack(fill="x",pady=(3,0))
    Wl(_row,_label,width=16).pack(side="left")
    _accel_vars[_key]=tk.StringVar(value=settings.get(_key))
    We(_row,_accel_vars[_key],7).pack(side="left")
    _accel_vars[_key].trace_add("write",_accel_apply)
    Wl(ab,_hint,sz=7,ck="fg3",wraplength=270,justify="left").pack(fill="x")
_row=Wf(ab); _row.pack(fill="x",pady=(5,0))
Wl(_row,"Boost feel",width=16).pack(side="left")
for _label,_val in [("Gentle","smooth"),("Steady","linear"),("Late","power")]:
    Wrb(_row,_label,accel_curve_var,_val,cmd=_accel_apply,bk="bg").pack(side="left",padx=(0,4))
_CURVE_HINTS={"smooth":"Gentle: eases in and out, no sudden change. Good for most people.",
              "linear":"Steady: the boost grows evenly with your speed.",
              "power":"Late: little boost at medium speed, most of it on fast flicks."}
_curve_hint=Wl(ab,"",sz=7,ck="fg3",wraplength=270,justify="left"); _curve_hint.pack(fill="x",pady=(0,3))
def _show_curve_hint(*_): _curve_hint.config(text=_CURVE_HINTS.get(accel_curve_var.get(),""))
accel_curve_var.trace_add("write",_show_curve_hint); _show_curve_hint()

def _accel_reset():
    for key,var in _accel_vars.items(): var.set(settings.DEFAULTS[key])
    accel_curve_var.set(settings.DEFAULTS["accel_curve"]); _accel_apply()
Wb(ab,"Reset defaults",_accel_reset,pady=3).pack(anchor="w",pady=(2,2))
Wl(ab,"Affects your real mouse everywhere, not macro playback. Linux only; touchpads are not changed. "
      "Your desktop's own acceleration is added on top: set its mouse acceleration off (flat) "
      "for this curve alone. Online games' anti-cheat "
      "may treat a virtual mouse as cheating.",
   sz=8,ck="fg3",wraplength=270,justify="left").pack(fill="x",pady=(2,2))
_accel_apply()

def _accel_poll():
    accel_status.config(text=_accel.status())
    root.after(1000,_accel_poll)

# ── crosshair overlay ─────────────────────────────────────────────────────────
sec_xh=Section(_inner,"Crosshair  ✛","sec_crosshair")
xb=sec_xh.body
_xhair=crosshair_overlay.Overlay(root)
xh_on_var=tk.BooleanVar(value=settings.get("crosshair_enabled"))
xh_style_var=tk.StringVar(value=settings.get("crosshair_style"))
_xh_vars={}

def _xh_config(): return crosshair.CrosshairConfig.from_settings(settings.get)

def _xh_status(): xh_status.config(text=_xhair.status())

def _xh_preview():
    cfg=_xh_config(); outline,fill=crosshair.shapes(cfg)
    xh_preview.delete("all")
    for color,rects in ((crosshair.OUTLINE_COLOR,outline),(cfg.color,fill)):
        for x,y,w,h in rects:   # drawn at twice the size
            xh_preview.create_rectangle(70+2*x,45+2*y,70+2*(x+w),45+2*(y+h),fill=color,width=0)

def _xh_apply(*_):
    for key,var in _xh_vars.items(): settings.set(key,var.get().strip())
    settings.set("crosshair_style",xh_style_var.get())
    _xh_preview()
    if xh_on_var.get(): _xhair.show(_xh_config())
    _xh_status()

def _xh_toggle():
    on=xh_on_var.get()
    settings.set("crosshair_enabled",on)
    if on: _xhair.show(_xh_config())
    else:  _xhair.hide()
    _xh_status()

def toggle_crosshair():
    xh_on_var.set(not xh_on_var.get()); _xh_toggle()

_xh_hk=(settings.get("hk_crosshair") or "no key").upper()
Wc(xb,f"Show crosshair [{_xh_hk}]",xh_on_var,cmd=_xh_toggle,sz=10).pack(fill="x")
xh_status=Wl(xb,"",sz=8,ck="fg3",wraplength=270,justify="left"); xh_status.pack(fill="x",pady=(0,4))
xh_preview=tk.Canvas(xb,width=140,height=90,bg="#303030",highlightthickness=0)
xh_preview.pack(anchor="w")
Wl(xb,"Preview, twice the real size",sz=8,ck="fg3").pack(fill="x",pady=(0,4))

for _title,_styles in [("Style",[("Cross","cross"),("T","t"),("X","x")]),
                       ("",[("Chevron","chevron"),("Circle","circle")]),
                       ("",[("Square","square"),("Dot","dot")])]:
    _row=Wf(xb); _row.pack(fill="x",pady=1)
    Wl(_row,_title,width=16).pack(side="left")
    for _label,_val in _styles:
        Wrb(_row,_label,xh_style_var,_val,cmd=_xh_apply,bk="bg").pack(side="left",padx=(0,4))

_row=Wf(xb); _row.pack(fill="x",pady=1)
Wl(_row,"Colour",width=16).pack(side="left")
for _c in ("#00ff00","#ff3030","#00ffff","#ffff00","#ffffff","#ff00ff"):
    tk.Button(_row,bg=_c,activebackground=_c,width=1,relief="flat",bd=0,cursor="hand2",
              command=lambda c=_c:_xh_vars["crosshair_color"].set(c)).pack(side="left",padx=1)
def _xh_pick():
    color=colorchooser.askcolor(color=_xh_config().color,title="Crosshair colour")[1]
    if color: _xh_vars["crosshair_color"].set(color)

def _xh_slider(row,var,lo,hi):
    """Slider beside a number box. The box may hold more than the slider's
    range, so the slider only writes when it is moved."""
    def shown():
        try: return max(lo,min(hi,int(float(var.get()))))
        except (ValueError,OverflowError): return None
    def moved(value):
        value=int(round(float(value)))
        if value!=shown(): var.set(str(value))
    scale=ttk.Scale(row,from_=lo,to=hi,orient="horizontal",length=90,command=moved)
    def follow(*_):
        if shown() is not None and int(round(scale.get()))!=shown(): scale.set(shown())
    var.trace_add("write",follow); follow()
    scale.pack(side="left",padx=(6,0))

_XH_RANGES={"crosshair_size":(1,60),"crosshair_thickness":(1,12),"crosshair_gap":(0,30),
            "crosshair_dot":(0,20),"crosshair_outline":(0,5),
            "crosshair_offset_x":(-300,300),"crosshair_offset_y":(-300,300)}
for _label,_key in [("Colour code","crosshair_color"),("Size","crosshair_size"),
                    ("Thickness","crosshair_thickness"),("Centre gap","crosshair_gap"),
                    ("Centre dot","crosshair_dot"),("Outline","crosshair_outline"),
                    ("Move right (px)","crosshair_offset_x"),("Move down (px)","crosshair_offset_y")]:
    _row=Wf(xb); _row.pack(fill="x",pady=1)
    Wl(_row,_label,width=14).pack(side="left")
    _xh_vars[_key]=tk.StringVar(value=settings.get(_key))
    We(_row,_xh_vars[_key],8 if _key=="crosshair_color" else 5).pack(side="left")
    if _key in _XH_RANGES: _xh_slider(_row,_xh_vars[_key],*_XH_RANGES[_key])
    if _key=="crosshair_color":
        Wb(_row,"Pick…",_xh_pick,pady=1,sz=8).pack(side="left",padx=(4,0))
    _xh_vars[_key].trace_add("write",_xh_apply)

def _xh_reset():
    for key,var in _xh_vars.items(): var.set(settings.DEFAULTS[key])
    xh_style_var.set(settings.DEFAULTS["crosshair_style"]); _xh_apply()
Wb(xb,"Reset defaults",_xh_reset,pady=3).pack(anchor="w",pady=(2,2))
Wl(xb,"Clicks pass through it. In a windowed game, use the move boxes to line it up with the "
      "game's centre. A native Wayland app in fullscreen may cover it. Check your game's rules "
      "before using an overlay online.",
   sz=8,ck="fg3",wraplength=270,justify="left").pack(fill="x",pady=(2,2))
_xh_preview(); _xh_status()

def _xh_tick():
    _xhair.tick(); _xh_status()
    root.after(1000,_xh_tick)

sec_ps=Section(_inner,"Presets  💾","sec_presets")
pb2=sec_ps.body
pm_var=tk.StringVar(value=settings.get("preset_mode"))
pmr=Wf(pb2); pmr.pack(fill="x",pady=(0,6))
Wl(pmr,"Mode:",ck="fg2").pack(side="left")
for label,val in [("Simple","simple"),("Power","power")]:
    def _pm(v=val): pm_var.set(v); settings.set("preset_mode",v); _refresh_preset_ui()
    Wrb(pmr,label,pm_var,val,cmd=_pm,bk="bg",sz=9).pack(side="left",padx=6)

nr=Wf(pb2); nr.pack(fill="x",pady=2)
Wl(nr,"Name:").pack(side="left")
preset_name_var=tk.StringVar()
We(nr,preset_name_var,16).pack(side="left",padx=(4,0))
size_lbl=tk.Label(pb2,text="",font=("Helvetica",8),bg=T("bg"),fg=T("fg3"),
                  anchor="w",wraplength=280,justify="left")
_reg(size_lbl,"bg","bg");_reg(size_lbl,"fg","fg3"); size_lbl.pack(fill="x",pady=(2,0))

sr=Wf(pb2); sr.pack(fill="x",pady=4)
def _save_ia():
    name=preset_name_var.get().strip()
    if not name: set_status("error","enter a name"); return
    warn=presets.save_inapp(name,state.events)
    size_lbl.config(text=warn); set_status("saved",f"'{name}' in-app"); _refresh_load_list()
def _save_json():
    name=preset_name_var.get().strip()
    if not name: set_status("error","enter a name"); return
    folder=filedialog.askdirectory(title="Save to folder") if settings.get("preset_mode")=="power" else None
    if settings.get("preset_mode")=="power" and not folder: return
    path,sz=presets.save_json(name,state.events,folder)
    size_lbl.config(text=f"Saved {sz} → {path}"); set_status("saved",f"'{name}' .json")
def _save_gz():
    name=preset_name_var.get().strip()
    if not name: set_status("error","enter a name"); return
    folder=filedialog.askdirectory(title="Save to folder") if settings.get("preset_mode")=="power" else None
    if settings.get("preset_mode")=="power" and not folder: return
    path,sz,ratio=presets.save_gz(name,state.events,folder)
    size_lbl.config(text=f"Saved {sz} compressed {ratio} → {path}"); set_status("saved",f"'{name}' .gz")
Wb(sr,"Save in-app",_save_ia,padx=4,pady=4).pack(side="left",padx=(0,3))
Wb(sr,"Save .json", _save_json,padx=4,pady=4).pack(side="left",padx=(0,3))
Wb(sr,"Save .gz",   _save_gz,padx=4,pady=4).pack(side="left")
Wsep(pb2)

lhr=Wf(pb2); lhr.pack(fill="x")
Wl(lhr,"Saved presets:",ck="fg2").pack(side="left")
def _import():
    path=filedialog.askopenfilename(title="Import preset",
         filetypes=[("TaskLight","*.json *.tljson.gz"),("All","*.*")])
    if not path: return
    try:
        evts=presets.load_file(path); state.events=evts
        set_status("idle",f"loaded {len(evts)} events")
    except Exception as e: set_status("error",str(e))
Wb(lhr,"Import file…",_import,padx=4,pady=2).pack(side="right")

lf=Wf(pb2); lf.pack(fill="x",pady=4)
preset_lb=tk.Listbox(lf,height=5,bg=T("bg2"),fg=T("fg"),selectbackground=T("accent"),
                     selectforeground=T("bg"),font=("Helvetica",9),relief="flat",bd=0,
                     highlightthickness=1,highlightbackground=T("bg3"))
_reg(preset_lb,"bg","bg2");_reg(preset_lb,"fg","fg");_reg(preset_lb,"selectbackground","accent")
_reg(preset_lb,"highlightbackground","bg3")
preset_lb.pack(side="left",fill="both",expand=True)
ttk.Scrollbar(lf,orient="vertical",command=preset_lb.yview).pack(side="right",fill="y")
_load_items=[]

def _refresh_load_list():
    global _load_items; preset_lb.delete(0,"end"); _load_items=[]
    for name in presets.list_inapp():
        _load_items.append((name,"inapp","inapp"))
        preset_lb.insert("end",f"📦 {name}  [in-app]")
    for name,path,sz,fmt in presets.list_files():
        icon="🗜" if fmt=="gz" else "📄"
        _load_items.append((name,path,fmt))
        preset_lb.insert("end",f"{icon} {name}  ({sz})")

def _load_sel():
    sel=preset_lb.curselection()
    if not sel: return
    name,path,fmt=_load_items[sel[0]]
    try:
        evts=presets.load_inapp(name) if fmt=="inapp" else presets.load_file(path)
        state.events=evts; state.current_preset_name=name
        preset_name_var.set(name); set_status("idle",f"loaded '{name}' ({len(evts)} events)")
    except Exception as e: set_status("error",str(e))

def _del_sel():
    sel=preset_lb.curselection()
    if not sel: return
    name,path,fmt=_load_items[sel[0]]
    if not messagebox.askyesno("Delete",f"Delete preset '{name}'?"): return
    if fmt=="inapp": presets.delete_inapp(name)
    else:
        try: os.remove(path)
        except: pass
    _refresh_load_list()

lbr=Wf(pb2); lbr.pack(fill="x",pady=2)
Wb(lbr,"Load",_load_sel,padx=6,pady=3).pack(side="left",padx=(0,3))
Wb(lbr,"Delete",_del_sel,padx=6,pady=3,fg="red").pack(side="left")
Wb(lbr,"⟳ Refresh",_refresh_load_list,padx=6,pady=3).pack(side="right")

ar=Wf(pb2); ar.pack(fill="x",pady=(6,2))
Wl(ar,"Auto-load:",ck="fg2").pack(side="left")
auto_var=tk.StringVar(value=settings.get("auto_load_preset"))
We(ar,auto_var,14).pack(side="left",padx=(4,0))
def _set_auto(): settings.set("auto_load_preset",auto_var.get().strip())
Wb(ar,"Set",_set_auto,padx=4,pady=2).pack(side="left",padx=4)

folder_row=Wf(pb2)
folder_var=tk.StringVar(value=settings.get("preset_folder"))
Wl(folder_row,"Folder:").pack(side="left")
We(folder_row,folder_var,18).pack(side="left",padx=(4,4))
def _browse(): d=filedialog.askdirectory(); folder_var.set(d) if d else None; settings.set("preset_folder",d) if d else None
Wb(folder_row,"Browse…",_browse,padx=4,pady=2).pack(side="left")

def _refresh_preset_ui():
    if settings.get("preset_mode")=="power": folder_row.pack(fill="x",pady=2)
    else: folder_row.pack_forget()
    _refresh_load_list()
_refresh_preset_ui()
Wsep(_inner)

# ══════════════════════════════════════════════════════════════════════════════
#  CLICK DUPLICATOR
# ══════════════════════════════════════════════════════════════════════════════
sec_dup=Section(_inner,"Click Duplicator","sec_dup")
db=sec_dup.body

dup_enabled_var =tk.BooleanVar(value=settings.get("dup_enabled"))
dup_addon_var   =tk.BooleanVar(value=settings.get("dup_addon"))
dup_count_var   =tk.StringVar(value=str(settings.get("dup_count")))
dup_gap_var     =tk.StringVar(value=str(settings.get("dup_gap_ms")))
dup_mode_var    =tk.StringVar(value=settings.get("dup_mode"))
dup_jitter_var  =tk.BooleanVar(value=settings.get("dup_use_jitter"))
dup_btn_var     =tk.StringVar(value=settings.get("dup_button") or "same")

dt=Wf(db); dt.pack(fill="x",pady=(0,4))
Wc(dt,"Enable duplicator",dup_enabled_var,sz=10).pack(side="left")

df=tk.Frame(db,bg=T("bg2"),highlightthickness=1,highlightbackground=T("bg3"))
_reg(df,"bg","bg2");_reg(df,"highlightbackground","bg3"); df.pack(fill="x",pady=2)

tk.Label(df,text="When you click → fires N extra clicks in the gap before next click",
         bg=T("bg2"),fg=T("fg3"),font=("Helvetica",7),anchor="w",wraplength=260
         ).pack(fill="x",padx=6,pady=(4,2))

# addon/solo row
dms=Wf(df); dms.config(bg=T("bg2")); _reg(dms,"bg","bg2"); dms.pack(fill="x",padx=6,pady=1)
Wc(dms,"Addon (playback)",dup_addon_var,bk="bg2").pack(side="left")
hk_dup=(settings.get("hk_dup_solo") or "f4").upper()
dup_sv=tk.BooleanVar(value=_ds.solo_active)
def _toggle_dup_solo():
    # asking for solo mode switches the duplicator on
    if not _ds.solo_active: dup_enabled_var.set(True)
    duplicator.toggle_solo()
    dup_sv.set(_ds.solo_active); _refresh_mini()
Wc(dms,f"Solo [{hk_dup}]",dup_sv,cmd=_toggle_dup_solo,bk="bg2").pack(side="left",padx=(8,0))

def _dup_apply(*_):
    for key,var in (("dup_enabled",dup_enabled_var),("dup_addon",dup_addon_var),
                    ("dup_count",dup_count_var),("dup_gap_ms",dup_gap_var),
                    ("dup_mode",dup_mode_var),("dup_use_jitter",dup_jitter_var)):
        value=var.get()
        if value!="": settings.set(key,value)
    if not dup_enabled_var.get() and _ds.solo_active:
        duplicator.stop_solo(); dup_sv.set(False); _refresh_mini()
for _v in (dup_enabled_var,dup_addon_var,dup_count_var,dup_gap_var,dup_mode_var,dup_jitter_var):
    _v.trace_add("write",_dup_apply)

# settings rows
def _dr(pairs):
    f=tk.Frame(df,bg=T("bg2")); _reg(f,"bg","bg2"); f.pack(fill="x",padx=6,pady=1)
    for lbl,var,w in pairs:
        tk.Label(f,text=lbl,bg=T("bg2"),fg=T("fg2"),font=("Helvetica",8)).pack(side="left")
        We(f,var,w,"bg3").pack(side="left",padx=(2,10))

_dr([("Extra clicks (1-4)",dup_count_var,3),("Gap ms",dup_gap_var,5)])

# timing mode
tm=tk.Frame(df,bg=T("bg2")); _reg(tm,"bg","bg2"); tm.pack(fill="x",padx=6,pady=1)
tk.Label(tm,text="Timing:",bg=T("bg2"),fg=T("fg2"),font=("Helvetica",8)).pack(side="left")
for label,val in [("Random (default)","random"),("Even spacing","even")]:
    tk.Radiobutton(tm,text=label,variable=dup_mode_var,value=val,
                   bg=T("bg2"),fg=T("fg"),selectcolor=T("bg3"),
                   activebackground=T("bg2"),activeforeground=T("fg"),
                   font=("Helvetica",8),relief="flat").pack(side="left",padx=(4,0))

Wc(df,"Inherit jitter on duplicated clicks",dup_jitter_var,bk="bg2").pack(anchor="w",padx=6,pady=(2,0))

# button selector
btr=tk.Frame(df,bg=T("bg2")); _reg(btr,"bg","bg2"); btr.pack(fill="x",padx=6,pady=(2,0))
tk.Label(btr,text="Button:",bg=T("bg2"),fg=T("fg2"),font=("Helvetica",8)).pack(side="left")
for label,val in [("Same","same"),("Left","left"),("Right","right"),("Both","both")]:
    Wrb(btr,label,dup_btn_var,val,
        cmd=lambda: settings.set("dup_button",dup_btn_var.get())
        ).pack(side="left",padx=(4,0))

def _reset_dup():
    D=settings.DEFAULTS
    dup_count_var.set(str(D["dup_count"])); dup_gap_var.set(str(D["dup_gap_ms"]))
    dup_mode_var.set(D["dup_mode"]); dup_jitter_var.set(D["dup_use_jitter"])
tk.Button(df,text="Reset defaults",command=_reset_dup,bg=T("bg2"),fg=T("fg3"),
          activebackground=T("bg3"),relief="flat",font=("Helvetica",7),
          cursor="hand2",bd=0).pack(anchor="e",padx=6,pady=(0,6))

Wsep(_inner)

# ══════════════════════════════════════════════════════════════════════════════
#  FPS MONITOR
# ══════════════════════════════════════════════════════════════════════════════
sec_fps=Section(_inner,"FPS Monitor  🎮","sec_fps")
fb=sec_fps.body

fps_show_mini_var  =tk.BooleanVar(value=settings.get("fps_show_mini"))
fps_prefer_gpu_var =tk.BooleanVar(value=settings.get("fps_prefer_gpu"))
fps_region_var     =tk.StringVar(value="Full screen")  # display only

ff=tk.Frame(fb,bg=T("bg2"),highlightthickness=1,highlightbackground=T("bg3"))
_reg(ff,"bg","bg2");_reg(ff,"highlightbackground","bg3"); ff.pack(fill="x",pady=2)

tk.Label(ff,text="Measures visible frame changes in a screen region.",
         bg=T("bg2"),fg=T("fg3"),font=("Helvetica",7),anchor="w",wraplength=260
         ).pack(fill="x",padx=6,pady=(4,2))

# region selector
fr_row=tk.Frame(ff,bg=T("bg2")); _reg(fr_row,"bg","bg2"); fr_row.pack(fill="x",padx=6,pady=2)
tk.Label(fr_row,text="Region:",bg=T("bg2"),fg=T("fg2"),font=("Helvetica",8)).pack(side="left")
fps_region_lbl=tk.Label(fr_row,textvariable=fps_region_var,
                         bg=T("bg2"),fg=T("accent"),font=("Helvetica",8))
_reg(fps_region_lbl,"bg","bg2");_reg(fps_region_lbl,"fg","accent")
fps_region_lbl.pack(side="left",padx=(4,0))

_fps_region=[None]  # [x,y,w,h] or None

def _select_region():
    """Open transparent overlay for region drag-select."""
    overlay=tk.Toplevel()
    overlay.attributes("-fullscreen",True)
    overlay.attributes("-alpha",0.3)
    overlay.attributes("-topmost",True)
    overlay.configure(bg="black")
    overlay.title("Drag to select FPS region — release to confirm")

    canvas=tk.Canvas(overlay,bg="black",cursor="crosshair",
                     highlightthickness=0)
    canvas.pack(fill="both",expand=True)

    _start=[0,0]; _rect=[None]

    def on_press(e):
        _start[0]=e.x; _start[1]=e.y
        if _rect[0]: canvas.delete(_rect[0])

    def on_drag(e):
        if _rect[0]: canvas.delete(_rect[0])
        _rect[0]=canvas.create_rectangle(_start[0],_start[1],e.x,e.y,
                                          outline="#4a8fc4",width=2,fill="")

    def on_release(e):
        x1,y1=min(_start[0],e.x),min(_start[1],e.y)
        x2,y2=max(_start[0],e.x),max(_start[1],e.y)
        w,h=x2-x1,y2-y1
        if w>20 and h>20:
            _fps_region[0]=[x1,y1,w,h]
            fps_region_var.set(f"{w}×{h} at ({x1},{y1})")
        else:
            _fps_region[0]=None
            fps_region_var.set("Full screen")
        overlay.destroy()

    canvas.bind("<ButtonPress-1>",on_press)
    canvas.bind("<B1-Motion>",on_drag)
    canvas.bind("<ButtonRelease-1>",on_release)
    overlay.bind("<Escape>",lambda e: overlay.destroy())

def _use_fullscreen():
    _fps_region[0]=None; fps_region_var.set("Full screen")

tk.Button(fr_row,text="Select region",command=_select_region,
          bg=T("bg3"),fg=T("fg"),activebackground=T("bg4"),
          relief="flat",font=("Helvetica",8),cursor="hand2",padx=6,pady=2
          ).pack(side="left",padx=(8,3))
tk.Button(fr_row,text="Full screen",command=_use_fullscreen,
          bg=T("bg3"),fg=T("fg"),activebackground=T("bg4"),
          relief="flat",font=("Helvetica",8),cursor="hand2",padx=6,pady=2
          ).pack(side="left")

# options
fo=tk.Frame(ff,bg=T("bg2")); _reg(fo,"bg","bg2"); fo.pack(fill="x",padx=6,pady=2)
Wc(fo,"Prefer GPU query if available",fps_prefer_gpu_var,bk="bg2").pack(side="left")
Wc(fo,"Show in mini mode",fps_show_mini_var,bk="bg2").pack(side="left",padx=(10,0))

# stats
fps_stats_var=tk.StringVar(value="cur: --   min: --   avg: --   max: --")
fps_stats_lbl=tk.Label(ff,textvariable=fps_stats_var,bg=T("bg2"),fg=T("accent"),
                        font=("Courier",9),anchor="w")
_reg(fps_stats_lbl,"bg","bg2");_reg(fps_stats_lbl,"fg","accent")
fps_stats_lbl.pack(fill="x",padx=6,pady=2)

fps_method_lbl=tk.Label(ff,text="",bg=T("bg2"),fg=T("fg3"),font=("Helvetica",7),anchor="w")
_reg(fps_method_lbl,"bg","bg2"); fps_method_lbl.pack(fill="x",padx=6)

# sparkline
fps_spark=tk.Canvas(ff,bg=T("bg3"),height=48,highlightthickness=0,bd=0)
_reg(fps_spark,"bg","bg3"); fps_spark.pack(fill="x",padx=6,pady=(0,4))

fps_ind=tk.Label(ff,text="⬤ Inactive",bg=T("bg2"),fg=T("fg3"),font=("Helvetica",8),anchor="w")
_reg(fps_ind,"bg","bg2"); fps_ind.pack(fill="x",padx=6)

def _update_fps_ui():
    if not _fs2.active: return
    cur=_fs2.current; mn=_fs2.minimum; av=_fs2.avg; mx=_fs2.maximum
    def _f(v): return f"{v:.1f}" if v is not None else "--"
    fps_stats_var.set(f"cur:{_f(cur)}   min:{_f(mn)}   avg:{_f(av)}   max:{_f(mx)}")
    fps_method_lbl.config(text=f"method: {_fs2.method}")

    h=_fs2.history; cw=fps_spark.winfo_width() or 270; ch=48
    fps_spark.delete("all")
    valid=[x for x in h if x is not None]
    if valid:
        lo,hi=min(valid),max(valid); rng=max(hi-lo,1.0)
        step=cw/max(len(h)-1,1)
        pts=[(int(i*step),int(ch-((v-lo)/rng*(ch-6))-3)) for i,v in enumerate(h) if v]
        for i in range(len(pts)-1):
            fps_spark.create_line(pts[i][0],pts[i][1],pts[i+1][0],pts[i+1][1],
                                  fill=T("green"),width=1)
        if cur: fps_spark.create_text(cw-4,4,text=f"{cur:.0f}fps",
                                       fill=T("accent"),font=("Helvetica",8),anchor="ne")
    _refresh_mini()
    fps_spark.after(1000,_update_fps_ui)

fbr=tk.Frame(ff,bg=T("bg2")); _reg(fbr,"bg","bg2"); fbr.pack(fill="x",padx=6,pady=(0,8))

def _toggle_fps():
    if not _fs2.active:
        fps.start_monitor(region=_fps_region[0] or None,
                          prefer_gpu=fps_prefer_gpu_var.get())
        fps_btn.config(text="Stop FPS Monitor")
        fps_ind.config(text="⬤ Active",fg=T("green"))
        _update_fps_ui()
    else:
        fps.stop_monitor()
        fps_btn.config(text="Start FPS Monitor")
        fps_ind.config(text="⬤ Inactive",fg=T("fg3"))
        fps_stats_var.set("cur: --   min: --   avg: --   max: --")
        fps_spark.delete("all")
    _refresh_mini()

fps_btn=tk.Button(fbr,text="Start FPS Monitor",command=_toggle_fps,
                  bg=T("bg3"),fg=T("fg"),activebackground=T("bg4"),
                  relief="flat",font=("Helvetica",9,"bold"),cursor="hand2",padx=8,pady=4)
_reg(fps_btn,"bg","bg3");_reg(fps_btn,"fg","fg");_reg(fps_btn,"activebackground","bg4")
fps_btn.pack(side="left")

tk.Label(fbr,text="Tip: smaller region = less CPU",
         bg=T("bg2"),fg=T("fg3"),font=("Helvetica",7)).pack(side="left",padx=(10,0))

Wsep(_inner)

# ══════════════════════════════════════════════════════════════════════════════
#  NETWORK EXTRAS
# ══════════════════════════════════════════════════════════════════════════════
sec_net=Section(_inner,"Extras — Network","sec_network")
nb=sec_net.body

host_var=tk.StringVar(value=settings.get("net_ping_host") or "8.8.8.8")
show_mini_ping_var=tk.BooleanVar(value=settings.get("net_show_mini_ping"))

# not-ready panel
_net_nr=tk.Frame(nb,bg=T("bg2"),padx=10,pady=8); _reg(_net_nr,"bg","bg2")
_net_nr.pack(fill="x",pady=2)
tk.Label(_net_nr,text="⚙  Click 'Set up' to enable network features.",
         bg=T("bg2"),fg=T("fg2"),font=("Helvetica",9),
         wraplength=270,justify="left",anchor="w").pack(fill="x")

# ready panel
_net_rdy=tk.Frame(nb,bg=T("bg")); _reg(_net_rdy,"bg","bg")

# iface display row
ifr=tk.Frame(_net_rdy,bg=T("bg")); _reg(ifr,"bg","bg"); ifr.pack(fill="x",pady=2)
tk.Label(ifr,text="Interface:",bg=T("bg"),fg=T("fg2"),font=("Helvetica",9)).pack(side="left")
iface_lbl=tk.Label(ifr,textvariable=_iface_var,bg=T("bg"),fg=T("accent"),font=("Helvetica",9,"bold"))
_reg(iface_lbl,"bg","bg");_reg(iface_lbl,"fg","accent"); iface_lbl.pack(side="left",padx=(4,0))

def _nf(p,title,color):
    f=tk.Frame(p,bg=T("bg2"),highlightthickness=1,highlightbackground=T("bg3"))
    _reg(f,"bg","bg2");_reg(f,"highlightbackground","bg3"); f.pack(fill="x",pady=2)
    tk.Label(f,text=title,font=("Helvetica",9,"bold"),bg=T("bg2"),fg=T(color),anchor="w"
             ).pack(fill="x",padx=6,pady=(4,2))
    return f

def _ne(p,var,w=5):
    e=tk.Entry(p,textvariable=var,width=w,bg=T("bg3"),fg=T("fg"),
               insertbackground=T("fg"),relief="flat",font=("Helvetica",9),
               highlightthickness=1,highlightbackground=T("bg3"))
    _reg(e,"bg","bg3");_reg(e,"fg","fg"); return e

def _nr2(p,pairs):
    f=tk.Frame(p,bg=T("bg2")); _reg(f,"bg","bg2"); f.pack(fill="x",padx=8,pady=1)
    for lbl,var,w in pairs:
        tk.Label(f,text=lbl,bg=T("bg2"),fg=T("fg2"),font=("Helvetica",8)).pack(side="left")
        _ne(f,var,w).pack(side="left",padx=(2,10))

# ── sudo password (cached for session) ───────────────────────────────────────
pw_row=tk.Frame(_net_rdy,bg=T("bg")); _reg(pw_row,"bg","bg"); pw_row.pack(fill="x",pady=(0,4))
tk.Label(pw_row,text="sudo password:",bg=T("bg"),fg=T("fg2"),font=("Helvetica",8)).pack(side="left")
_sudo_pw_var=tk.StringVar(value="")
_sudo_pw_entry=tk.Entry(pw_row,textvariable=_sudo_pw_var,show="•",width=16,
                         bg=T("bg2"),fg=T("fg"),insertbackground=T("fg"),
                         relief="flat",font=("Helvetica",9),
                         highlightthickness=1,highlightbackground=T("bg3"),
                         highlightcolor=T("accent"))
_reg(_sudo_pw_entry,"bg","bg2");_reg(_sudo_pw_entry,"fg","fg")
_sudo_pw_entry.pack(side="left",padx=(4,6))
_pw_status=tk.Label(pw_row,text="not set",bg=T("bg"),fg=T("fg3"),font=("Helvetica",8))
_reg(_pw_status,"bg","bg"); _pw_status.pack(side="left")

def _save_sudo_pw():
    pw=_sudo_pw_var.get()
    if pw:
        network.set_sudo_password(pw)
        _pw_status.config(text="✓ cached for session",fg=T("green"))
    else:
        network.clear_sudo_password()
        _pw_status.config(text="cleared",fg=T("fg3"))

tk.Button(pw_row,text="Cache",command=_save_sudo_pw,
          bg=T("bg2"),fg=T("fg"),activebackground=T("bg3"),
          relief="flat",font=("Helvetica",8),cursor="hand2",padx=6
          ).pack(side="left")

tk.Label(pw_row,text="(one-time, stays until app closes)",
         bg=T("bg"),fg=T("fg3"),font=("Helvetica",7)).pack(side="left",padx=(4,0))

# ── Limiter ───────────────────────────────────────────────────────────────────
lp=_nf(_net_rdy,"Ping Limiter","accent")
delay_ms_var =tk.StringVar(value="100")
delay_ms_loss=tk.StringVar(value="20")
pkt_loss_v   =tk.StringVar(value="0")
pkt_loss_lv  =tk.StringVar(value="2")
_nr2(lp,[("Base ms",delay_ms_var,5),("± ms",delay_ms_loss,5)])
_nr2(lp,[("Pkt loss %",pkt_loss_v,5),("± %",pkt_loss_lv,5)])
lim_ind=tk.Label(lp,text="⬤ Inactive",bg=T("bg2"),fg=T("fg3"),font=("Helvetica",8),anchor="w")
_reg(lim_ind,"bg","bg2"); lim_ind.pack(fill="x",padx=8)
lim_err=tk.Label(lp,text="",bg=T("bg2"),fg=T("red"),font=("Helvetica",8),anchor="w",wraplength=270)
_reg(lim_err,"bg","bg2"); lim_err.pack(fill="x",padx=8)

def _toggle_lim():
    iface=_iface_var.get()
    if not _ns.limiter_active:
        try: d=int(delay_ms_var.get()); dl=int(delay_ms_loss.get()); pl=float(pkt_loss_v.get())
        except: lim_err.config(text="Invalid values"); return
        ok,err=network.apply_limiter(iface,d,dl,pl)
        if ok:
            lim_ind.config(text=f"⬤ Active  {d}ms ±{dl}ms  loss:{pl}%",fg=T("green"))
            lim_btn.config(text="Stop Limiter"); lim_err.config(text="")
        else: lim_err.config(text=f"Error: {err}"); _ns.limiter_active=False
    else:
        network.stop_limiter(iface)
        lim_ind.config(text="⬤ Inactive",fg=T("fg3")); lim_btn.config(text="Start Limiter")

lim_btn=tk.Button(lp,text="Start Limiter",command=_toggle_lim,
                  bg=T("bg3"),fg=T("fg"),activebackground=T("bg4"),
                  relief="flat",font=("Helvetica",9,"bold"),cursor="hand2",padx=8,pady=4)
_reg(lim_btn,"bg","bg3");_reg(lim_btn,"fg","fg");_reg(lim_btn,"activebackground","bg4")
lim_btn.pack(anchor="w",padx=8,pady=(4,8))

# ── Blocker ───────────────────────────────────────────────────────────────────
blkp=_nf(_net_rdy,"Packet Blocker","red")
hk_blk=(settings.get("hk_net_blocker") or "f3").upper()
tk.Label(blkp,text=f"⚡ Power tool — drops ALL outbound traffic. Hotkey: {hk_blk}",
         bg=T("bg2"),fg=T("red"),font=("Helvetica",8,"bold"),anchor="w",wraplength=270
         ).pack(fill="x",padx=8,pady=(0,1))
tk.Label(blkp,text="⚠  Blocks internet for ALL apps until stopped. Use carefully!",
         bg=T("bg2"),fg=T("orange"),font=("Helvetica",7),anchor="w",wraplength=270
         ).pack(fill="x",padx=8)
blk_ind=tk.Label(blkp,text="⬤ Inactive",bg=T("bg2"),fg=T("fg3"),font=("Helvetica",8),anchor="w")
_reg(blk_ind,"bg","bg2"); blk_ind.pack(fill="x",padx=8)
blk_err=tk.Label(blkp,text="",bg=T("bg2"),fg=T("red"),font=("Helvetica",8),anchor="w",wraplength=270)
_reg(blk_err,"bg","bg2"); blk_err.pack(fill="x",padx=8)

def _refresh_blocker_ui():
    if _ns.blocker_active:
        blk_ind.config(text="⬤ BLOCKED — all outbound traffic dropped",fg=T("red"))
        blk_btn.config(text="Unblock Traffic",fg=T("green"))
    else:
        blk_ind.config(text="⬤ Inactive",fg=T("fg3"))
        blk_btn.config(text="Block Traffic",fg=T("fg"))

def _toggle_blk():
    iface=_iface_var.get()
    if not _ns.blocker_active:
        ok,err=network.apply_blocker(iface)
        if ok: blk_err.config(text="")
        else:  blk_err.config(text=f"Error: {err}"); _ns.blocker_active=False
    else: network.stop_blocker(iface)
    _refresh_blocker_ui(); _refresh_mini()

blk_btn=tk.Button(blkp,text="Block Traffic",command=_toggle_blk,
                  bg=T("bg3"),fg=T("fg"),activebackground=T("bg4"),
                  relief="flat",font=("Helvetica",9,"bold"),cursor="hand2",padx=8,pady=4)
_reg(blk_btn,"bg","bg3");_reg(blk_btn,"fg","fg");_reg(blk_btn,"activebackground","bg4")
blk_btn.pack(anchor="w",padx=8,pady=(4,8))

# ── Ping Monitor ──────────────────────────────────────────────────────────────
monp=_nf(_net_rdy,"Ping Monitor","green")
hr=tk.Frame(monp,bg=T("bg2")); _reg(hr,"bg","bg2"); hr.pack(fill="x",padx=8,pady=2)
tk.Label(hr,text="Host:",bg=T("bg2"),fg=T("fg2"),font=("Helvetica",8)).pack(side="left")
_ne(hr,host_var,16).pack(side="left",padx=(4,0))

stats_var=tk.StringVar(value="cur: --   min: --   avg: --   max: --")
stats_lbl=tk.Label(monp,textvariable=stats_var,bg=T("bg2"),fg=T("accent"),
                   font=("Courier",9),anchor="w")
_reg(stats_lbl,"bg","bg2");_reg(stats_lbl,"fg","accent")
stats_lbl.pack(fill="x",padx=8,pady=2)

spark=tk.Canvas(monp,bg=T("bg3"),height=48,highlightthickness=0,bd=0)
_reg(spark,"bg","bg3"); spark.pack(fill="x",padx=8,pady=(0,4))

mon_ind=tk.Label(monp,text="⬤ Inactive",bg=T("bg2"),fg=T("fg3"),font=("Helvetica",8),anchor="w")
_reg(mon_ind,"bg","bg2"); mon_ind.pack(fill="x",padx=8)

def _update_mon():
    if not _ns.monitor_active: return
    rtt=_ns.ping_current; mn=_ns.ping_min; av=_ns.ping_avg; mx=_ns.ping_max
    def _fmt(v): return f"{v:.0f}" if v is not None else "--"
    stats_var.set(f"cur:{_fmt(rtt)}ms   min:{_fmt(mn)}   avg:{_fmt(av)}   max:{_fmt(mx)}")
    # sparkline
    h=_ns.ping_history; cw=spark.winfo_width() or 270; ch=48
    spark.delete("all")
    valid=[x for x in h if x is not None]
    if valid:
        lo,hi=min(valid),max(valid); rng=max(hi-lo,1.0)
        step=cw/max(len(h)-1,1)
        pts=[]
        for i,v in enumerate(h):
            x=int(i*step)
            y=int(ch-((v-lo)/rng*(ch-6))-3) if v is not None else ch-1
            pts.append((x,y))
        for i in range(len(pts)-1):
            col=T("blue") if h[i] is not None else T("fg3")
            spark.create_line(pts[i][0],pts[i][1],pts[i+1][0],pts[i+1][1],fill=col,width=1)
        # current RTT text
        if rtt is not None:
            spark.create_text(cw-4,4,text=f"{rtt:.0f}ms",fill=T("accent"),
                              font=("Helvetica",8),anchor="ne")
    _refresh_mini()
    spark.after(1000,_update_mon)

mrr=tk.Frame(monp,bg=T("bg2")); _reg(mrr,"bg","bg2"); mrr.pack(fill="x",padx=8,pady=(0,8))

def _toggle_mon():
    if not _ns.monitor_active:
        network.start_monitor(host=host_var.get())
        mon_btn.config(text="Stop Monitor"); mon_ind.config(text="⬤ Active",fg=T("green"))
        _update_mon()
    else:
        network.stop_monitor(); mon_btn.config(text="Start Monitor")
        stats_var.set("cur: --   min: --   avg: --   max: --")
        spark.delete("all"); mon_ind.config(text="⬤ Inactive",fg=T("fg3"))
    _refresh_mini()

mon_btn=tk.Button(mrr,text="Start Monitor",command=_toggle_mon,
                  bg=T("bg3"),fg=T("fg"),activebackground=T("bg4"),
                  relief="flat",font=("Helvetica",9,"bold"),cursor="hand2",padx=8,pady=4)
_reg(mon_btn,"bg","bg3");_reg(mon_btn,"fg","fg");_reg(mon_btn,"activebackground","bg4")
mon_btn.pack(side="left")
Wc(mrr,"Show in mini mode",show_mini_ping_var,bk="bg2").pack(side="left",padx=(10,0))

# ── setup dialog ──────────────────────────────────────────────────────────────
def _open_setup():
    win=tk.Toplevel(); win.title("Network Setup"); win.configure(bg=T("bg"))
    win.attributes("-topmost",True); win.resizable(True,True); win.geometry("500x560")

    tk.Label(win,text="Scanning…",bg=T("bg"),fg=T("fg2"),font=("Helvetica",9)).pack(pady=10)
    win.update(); info=network.check_setup()
    for w in win.winfo_children(): w.destroy()

    tk.Label(win,text="Network Extras Setup",font=("Helvetica",12,"bold"),
             bg=T("bg"),fg=T("fg")).pack(pady=(10,4))

    st=tk.Frame(win,bg=T("bg")); st.pack(fill="x",padx=16,pady=2)
    ok_c=T("green"); bad_c=T("red"); warn_c=T("orange")
    tk.Label(st,text=f"OS: {info['os'].title()}",bg=T("bg"),fg=T("fg2"),
             font=("Helvetica",9)).pack(side="left")
    if info["os"]=="linux":
        for txt,ok in [(f"  tc: {'✓' if info['tc_available'] else '✗'}",info["tc_available"]),
                       (f"  sudo: {'✓' if info['is_admin'] else '⚠ needed'}",info["is_admin"])]:
            tk.Label(st,text=txt,bg=T("bg"),fg=(ok_c if ok else warn_c),
                     font=("Helvetica",9)).pack(side="left")
    else:
        for txt,ok in [(f"  clumsy: {'✓' if info['clumsy_available'] else '✗'}",info["clumsy_available"]),
                       (f"  admin: {'✓' if info['is_admin'] else '✗'}",info["is_admin"])]:
            tk.Label(st,text=txt,bg=T("bg"),fg=(ok_c if ok else bad_c),
                     font=("Helvetica",9)).pack(side="left")

    tk.Frame(win,bg=T("sep"),height=1).pack(fill="x",padx=16,pady=8)
    tk.Label(win,text="Select interface:",bg=T("bg"),fg=T("fg2"),
             font=("Helvetica",9,"bold")).pack(anchor="w",padx=16)

    sel_var=tk.StringVar(value=_iface_var.get() or info["default_iface"])
    for name,is_def,ip in info["interfaces"]:
        lbl=f"  {name}"
        if ip: lbl+=f"  ({ip})"
        if is_def: lbl+="  ← default, recommended"
        tk.Radiobutton(win,text=lbl,variable=sel_var,value=name,
                       bg=T("bg"),fg=T("fg"),selectcolor=T("bg2"),
                       activebackground=T("bg"),activeforeground=T("fg"),
                       font=("Helvetica",9),anchor="w",relief="flat"
                       ).pack(fill="x",padx=24,pady=1)

    ovr=tk.Frame(win,bg=T("bg")); ovr.pack(fill="x",padx=16,pady=2)
    tk.Label(ovr,text="Override:",bg=T("bg"),fg=T("fg3"),font=("Helvetica",8)).pack(side="left")
    ov_var=tk.StringVar()
    tk.Entry(ovr,textvariable=ov_var,width=14,bg=T("bg2"),fg=T("fg"),
             insertbackground=T("fg"),relief="flat",font=("Helvetica",9),
             highlightthickness=1,highlightbackground=T("bg3")).pack(side="left",padx=(4,0))

    tk.Frame(win,bg=T("sep"),height=1).pack(fill="x",padx=16,pady=8)
    tk.Label(win,text="Setup instructions:",bg=T("bg"),fg=T("fg2"),
             font=("Helvetica",9,"bold")).pack(anchor="w",padx=16)

    instr=tk.Frame(win,bg=T("bg2"),padx=10,pady=8); instr.pack(fill="x",padx=16,pady=4)
    for line in network.get_setup_instructions(info):
        mono=line.startswith("  ") and line.strip()
        tk.Label(instr,text=line,bg=T("bg2"),fg=(T("accent") if mono else T("fg2")),
                 font=("Courier" if mono else "Helvetica",8),
                 anchor="w",justify="left").pack(fill="x")

    auto_status=tk.Label(win,text="",bg=T("bg"),fg=T("fg2"),
                          font=("Helvetica",8),wraplength=440,justify="left")
    auto_status.pack(fill="x",padx=16)

    def _auto_setup():
        auto_status.config(text="Running setup via pkexec…",fg=T("orange"))
        win.update()
        ok,msg=network.run_auto_setup_linux()
        auto_status.config(text=msg,fg=(T("green") if ok else T("red")))

    btn_row2=tk.Frame(win,bg=T("bg")); btn_row2.pack(fill="x",padx=16,pady=8)

    if info["os"]=="linux":
        tk.Button(btn_row2,text="Run setup automatically (pkexec)",
                  command=_auto_setup,
                  bg=T("bg3"),fg=T("fg"),activebackground=T("bg4"),
                  relief="flat",font=("Helvetica",9),cursor="hand2",padx=8,pady=4
                  ).pack(side="left",padx=(0,8))

    def _confirm():
        iface=ov_var.get().strip() or sel_var.get()
        _iface_var.set(iface); _ns.interface=iface
        settings.set("net_iface",iface); _ns.setup_done=True
        win.destroy()
        _net_nr.pack_forget(); _net_rdy.pack(fill="x")
        setup_btn.config(text="⚙ Change interface")

    tk.Button(btn_row2,text="Confirm & Enable",command=_confirm,
              bg=T("accent"),fg=T("bg"),activebackground=T("blue"),
              activeforeground=T("bg"),relief="flat",
              font=("Helvetica",10,"bold"),cursor="hand2",padx=10,pady=6
              ).pack(side="left")

setup_btn=Wb(nb,"⚙ Set up",_open_setup,padx=6,pady=3)
setup_btn.pack(anchor="w",pady=(0,4))

# auto-restore if iface was saved
if settings.get("net_iface"):
    _ns.interface=settings.get("net_iface"); _ns.setup_done=True
    _net_nr.pack_forget(); _net_rdy.pack(fill="x")
    setup_btn.config(text="⚙ Change interface")

Wsep(_inner)

# ══════════════════════════════════════════════════════════════════════════════
#  SYSTEM MONITOR
# ══════════════════════════════════════════════════════════════════════════════
sec_sys=Section(_inner,"System Monitor  💻","sec_sysmon")
sb2=sec_sys.body

# vars
sysmon_enabled_var =tk.BooleanVar(value=settings.get("sysmon_enabled"))
sysmon_interval_var=tk.StringVar(value=settings.get("sysmon_interval"))
sysmon_cpu_var     =tk.BooleanVar(value=settings.get("sysmon_show_cpu"))
sysmon_ram_var     =tk.BooleanVar(value=settings.get("sysmon_show_ram"))
sysmon_gpu_var     =tk.BooleanVar(value=settings.get("sysmon_show_gpu"))
sysmon_disk_var    =tk.BooleanVar(value=settings.get("sysmon_show_disk"))
sysmon_net_var     =tk.BooleanVar(value=settings.get("sysmon_show_net"))
sysmon_temp_var    =tk.BooleanVar(value=settings.get("sysmon_show_temp"))
sysmon_mini_var    =tk.BooleanVar(value=settings.get("sysmon_show_mini"))
sysmon_cores_var   =tk.BooleanVar(value=settings.get("sysmon_show_cores"))

if not sysmon.PSUTIL_AVAILABLE:
    tk.Label(sb2,text="⚠  psutil not installed — run: pip install psutil",
             bg=T("bg"),fg=T("orange"),font=("Helvetica",9),anchor="w"
             ).pack(fill="x",pady=4)

# enable + interval row
et=Wf(sb2); et.pack(fill="x",pady=(0,4))
Wc(et,"Enable system monitor",sysmon_enabled_var,sz=10).pack(side="left")
Wl(et,"Interval s:").pack(side="left",padx=(14,4))
We(et,sysmon_interval_var,4).pack(side="left")

# metrics panel
sf=tk.Frame(sb2,bg=T("bg2"),highlightthickness=1,highlightbackground=T("bg3"))
_reg(sf,"bg","bg2");_reg(sf,"highlightbackground","bg3"); sf.pack(fill="x",pady=2)

tk.Label(sf,text="Visible metrics",font=("Helvetica",9,"bold"),
         bg=T("bg2"),fg=T("accent"),anchor="w").pack(fill="x",padx=8,pady=(6,4))

# metric toggles grid
mg=tk.Frame(sf,bg=T("bg2")); _reg(mg,"bg","bg2"); mg.pack(fill="x",padx=8,pady=(0,4))
metrics=[
    ("CPU %",       sysmon_cpu_var),  ("RAM %",      sysmon_ram_var),
    ("GPU %",       sysmon_gpu_var),  ("Disk %",     sysmon_disk_var),
    ("Net MB/s",sysmon_net_var),  ("Temperature",sysmon_temp_var),
    ("Per-core CPU",sysmon_cores_var),("Show in mini",sysmon_mini_var),
]
for i,(label,var) in enumerate(metrics):
    row,col=divmod(i,2)
    f=tk.Frame(mg,bg=T("bg2")); _reg(f,"bg","bg2")
    f.grid(row=row,column=col,sticky="w",padx=(0,16),pady=1)
    Wc(f,label,var,bk="bg2").pack(side="left")
mg.columnconfigure(0,weight=1); mg.columnconfigure(1,weight=1)

# live stats display
tk.Frame(sf,bg=T("bg3"),height=1).pack(fill="x",padx=8,pady=4)

def _make_bar(parent, label, color="accent"):
    """Returns (frame, label_var, bar_canvas, pct_var)"""
    f=tk.Frame(parent,bg=T("bg2")); _reg(f,"bg","bg2"); f.pack(fill="x",padx=8,pady=1)
    tk.Label(f,text=label,width=10,anchor="w",bg=T("bg2"),fg=T("fg2"),
             font=("Helvetica",8)).pack(side="left")
    canvas=tk.Canvas(f,bg=T("bg3"),height=12,highlightthickness=0,bd=0,width=140)
    _reg(canvas,"bg","bg3"); canvas.pack(side="left",padx=(4,6))
    pct_var=tk.StringVar(value="--")
    tk.Label(f,textvariable=pct_var,width=12,anchor="w",bg=T("bg2"),fg=T(color),
             font=("Courier",8)).pack(side="left")
    return canvas, pct_var

def _draw_bar(canvas, pct, color):
    canvas.delete("all")
    if pct is None: return
    w=canvas.winfo_width() or 140
    fill_w=int(w * pct / 100)
    # background
    canvas.create_rectangle(0,0,w,12,fill=T("bg3"),outline="")
    # fill — color based on level
    col=T("green") if pct<60 else (T("orange") if pct<85 else T("red"))
    if fill_w>0:
        canvas.create_rectangle(0,0,fill_w,12,fill=col,outline="")

cpu_canvas, cpu_pct_var = _make_bar(sf,"CPU")
ram_canvas, ram_pct_var = _make_bar(sf,"RAM")
gpu_canvas, gpu_pct_var = _make_bar(sf,"GPU","blue")
dsk_canvas, dsk_pct_var = _make_bar(sf,"Disk")

# extra info label (temp, net, vram)
extra_var=tk.StringVar(value="")
extra_lbl=tk.Label(sf,textvariable=extra_var,bg=T("bg2"),fg=T("fg2"),
                   font=("Courier",8),anchor="w",wraplength=260)
_reg(extra_lbl,"bg","bg2"); extra_lbl.pack(fill="x",padx=8,pady=(2,0))

# per-core row
cores_frame=tk.Frame(sf,bg=T("bg2")); _reg(cores_frame,"bg","bg2")
cores_frame.pack(fill="x",padx=8,pady=(2,0))
_core_labels=[]

sys_ind=tk.Label(sf,text="⬤ Inactive",bg=T("bg2"),fg=T("fg3"),
                  font=("Helvetica",8),anchor="w")
_reg(sys_ind,"bg","bg2"); sys_ind.pack(fill="x",padx=8,pady=(4,0))

def _update_sysmon_ui():
    if not _ss.active: return
    s=_ss

    # CPU
    if sysmon_cpu_var.get() and s.cpu_pct is not None:
        _draw_bar(cpu_canvas,s.cpu_pct,"green")
        t=f" {s.cpu_temp:.0f}°C" if sysmon_temp_var.get() and s.cpu_temp else ""
        cpu_pct_var.set(f"{s.cpu_pct:.1f}%{t}")
    else:
        cpu_pct_var.set("disabled")

    # RAM
    if sysmon_ram_var.get() and s.ram_pct is not None:
        _draw_bar(ram_canvas,s.ram_pct,"green")
        ram_pct_var.set(f"{s.ram_pct:.1f}%  {s.ram_used_gb}/{s.ram_total_gb}GB")
    else:
        ram_pct_var.set("disabled")

    # GPU
    if sysmon_gpu_var.get() and s.gpu_pct is not None:
        _draw_bar(gpu_canvas,s.gpu_pct,"blue")
        vr=f" VRAM:{s.gpu_vram_pct:.0f}%" if s.gpu_vram_pct else ""
        gt=f" {s.gpu_temp:.0f}°C" if sysmon_temp_var.get() and s.gpu_temp else ""
        gpu_pct_var.set(f"{s.gpu_pct:.1f}%{vr}{gt}")
    else:
        gpu_pct_var.set("no GPU" if s.gpu_pct is None else "disabled")

    # Disk
    if sysmon_disk_var.get() and s.disk_pct is not None:
        _draw_bar(dsk_canvas,s.disk_pct,"green")
        rio=f" R:{s.disk_read_mb:.1f}" if s.disk_read_mb else ""
        wio=f" W:{s.disk_write_mb:.1f}MB/s" if s.disk_write_mb else ""
        dsk_pct_var.set(f"{s.disk_pct:.1f}%{rio}{wio}")
    else:
        dsk_pct_var.set("disabled")

    # extra: network
    extras=[]
    if sysmon_net_var.get() and s.net_up_mb is not None:
        extras.append(f"Net ↑{s.net_up_mb:.2f} ↓{s.net_down_mb:.2f} MB/s")
    extra_var.set("  ".join(extras))

    # per-core
    if sysmon_cores_var.get() and s.cpu_per_core:
        for w in cores_frame.winfo_children(): w.destroy()
        _core_labels.clear()
        tk.Label(cores_frame,text="Cores:",bg=T("bg2"),fg=T("fg3"),
                 font=("Helvetica",7)).pack(side="left")
        for i,pct in enumerate(s.cpu_per_core[:16]):
            col=T("green") if pct<60 else (T("orange") if pct<85 else T("red"))
            l=tk.Label(cores_frame,text=f"{pct:.0f}",bg=T("bg2"),fg=col,
                       font=("Courier",7))
            l.pack(side="left",padx=1)
            _core_labels.append(l)

    _refresh_mini()
    sf.after(int(float(sysmon_interval_var.get() or "1")*1000), _update_sysmon_ui)

sbr=tk.Frame(sf,bg=T("bg2")); _reg(sbr,"bg","bg2")
sbr.pack(fill="x",padx=8,pady=(6,8))

def _toggle_sysmon():
    if not _ss.active:
        interval=float(sysmon_interval_var.get() or "1.0")
        sysmon.start(interval=interval)
        sys_btn.config(text="Stop Monitor")
        sys_ind.config(text="⬤ Active",fg=T("green"))
        _update_sysmon_ui()
    else:
        sysmon.stop()
        sys_btn.config(text="Start Monitor")
        sys_ind.config(text="⬤ Inactive",fg=T("fg3"))
        for c,v in [(cpu_canvas,cpu_pct_var),(ram_canvas,ram_pct_var),
                    (gpu_canvas,gpu_pct_var),(dsk_canvas,dsk_pct_var)]:
            c.delete("all"); v.set("--")
        extra_var.set(""); _refresh_mini()

sys_btn=tk.Button(sbr,text="Start Monitor",command=_toggle_sysmon,
                  bg=T("bg3"),fg=T("fg"),activebackground=T("bg4"),
                  relief="flat",font=("Helvetica",9,"bold"),cursor="hand2",padx=8,pady=4)
_reg(sys_btn,"bg","bg3");_reg(sys_btn,"fg","fg");_reg(sys_btn,"activebackground","bg4")
sys_btn.pack(side="left")

if not sysmon.PSUTIL_AVAILABLE:
    tk.Label(sbr,text="pip install psutil",bg=T("bg2"),fg=T("orange"),
             font=("Courier",8)).pack(side="left",padx=(10,0))

Wsep(_inner)

# ══════════════════════════════════════════════════════════════════════════════
#  KEYBINDS
# ══════════════════════════════════════════════════════════════════════════════
sec_kb=Section(_inner,"Keybinds","sec_keybinds")
kbb=sec_kb.body
Wl(kbb,"Supports: f6  ctrl+alt+p  j  num5  numplus  etc.",ck="fg3").pack(fill="x",pady=(0,4))

def _backend_label():
    if hotkeys.BACKEND=="evdev":
        return "⌨ Hotkey backend: evdev (kernel-level — works on X11 and Wayland)"
    return "⌨ Hotkey backend: pynput/X11 (won't fire while a native Wayland app is focused)"

_backend_lbl=tk.Label(kbb,text=_backend_label(),bg=T("bg"),
                       fg=T("fg3") if hotkeys.BACKEND=="evdev" else T("orange"),
                       font=("Helvetica",8),anchor="w",justify="left",wraplength=280)
_reg(_backend_lbl,"bg","bg")
_reg(_backend_lbl,"fg","fg3" if hotkeys.BACKEND=="evdev" else "orange")
_backend_lbl.pack(fill="x",pady=(0,2))
if hotkeys.BACKEND_WARNING:
    _backend_warn_lbl=tk.Label(kbb,text=hotkeys.BACKEND_WARNING,bg=T("bg"),fg=T("orange"),
             font=("Helvetica",8),anchor="w",justify="left",wraplength=280)
    _reg(_backend_warn_lbl,"bg","bg"); _reg(_backend_warn_lbl,"fg","orange")
    _backend_warn_lbl.pack(fill="x",pady=(0,4))

_KB_DEFS=[
    ("hk_quit","Quit  ⚠"),("hk_record","Record"),("hk_play","Play"),("hk_stop","Stop"),("hk_pause","Pause / resume"),
    ("hk_jitter_solo","Jitter solo"),("hk_clicker_solo","Clicker solo"),
    ("hk_net_blocker","Packet blocker"),
    ("hk_dup_solo","Click duplicator solo"),
    ("hk_ghost","Ghost mode (click-through)"),
    ("hk_show","Show / hide window"),
    ("hk_crosshair","Show / hide crosshair"),
]
_kb_vars={}
_kb_buttons={}
_kb_capturing=[None]
_kb_held_mods=set()
_kb_capture_hint=None  # label showing "press Stop to cancel"
_kb_cancel_btn=None    # button shown during capture to cancel without a hotkey

def _kb_on_capture_press(key):
    # key arrives already normalized (lowercase string) from hotkeys.GlobalListener
    name = key if isinstance(key,str) else ""
    if not name: return

    if name in _MOD:
        _kb_held_mods.add(name)
        return

    parts=sorted(_kb_held_mods)+[name]
    combo="+".join(parts)
    capturing=_kb_capturing[0]

    if capturing:
        # warn if assigning quit key — don't block it, just warn
        if capturing == "hk_quit":
            _kb_vars[capturing].set(combo)
            _kb_buttons[capturing].config(text=f"{combo}  ⚠ takes effect after Apply",fg=T("orange"))
        else:
            _kb_vars[capturing].set(combo)
            _kb_buttons[capturing].config(text=combo,fg=T("accent"))
        _kb_capturing[0]=None
        _kb_held_mods.clear()
        if _kb_capture_hint:
            _kb_capture_hint.config(text="")
        if _kb_cancel_btn:
            _kb_cancel_btn.pack_forget()
        # stop listener from within its own callback safely
        global _kb_capture_listener
        if _kb_capture_listener:
            thr=_kb_capture_listener
            _kb_capture_listener=None
            import threading
            threading.Thread(target=thr.stop, daemon=True).start()
        return False

def _kb_on_capture_release(key):
    name = key if isinstance(key,str) else ""
    if name in _MOD:
        _kb_held_mods.discard(name)

_kb_capture_listener=None

def _start_capture(key):
    global _kb_capture_listener
    if _kb_capturing[0]:
        prev=_kb_capturing[0]
        _kb_buttons[prev].config(text=_kb_vars[prev].get() or "...",fg=T("fg2"))
    _kb_capturing[0]=key
    _kb_held_mods.clear()
    _kb_buttons[key].config(text="[ press keys… ]",fg=T("orange"))
    if _kb_capture_hint:
        stop_hk = settings.get("hk_stop") or "no key set"
        _kb_capture_hint.config(text=f"Press {stop_hk.upper()} to cancel capture, or click Cancel below")
    if _kb_cancel_btn:
        _kb_cancel_btn.pack(anchor="w", pady=(0,4), after=_kb_capture_hint)

    if _kb_capture_listener:
        try: _kb_capture_listener.stop()
        except: pass

    _kb_capture_listener=hotkeys.GlobalListener(
        on_press=_kb_on_capture_press,
        on_release=_kb_on_capture_release)
    _kb_capture_listener.start()

Wl(kbb,"Click a button, then press your desired key or combo:",ck="fg3",sz=8
   ).pack(fill="x",pady=(0,2))
_kb_capture_hint=tk.Label(kbb,text="",bg=T("bg"),fg=T("orange"),
                           font=("Helvetica",8),anchor="w")
_reg(_kb_capture_hint,"bg","bg"); _kb_capture_hint.pack(fill="x",pady=(0,4))

def _cancel_capture():
    """Cancel an in-progress keybind capture without needing to know the Stop key."""
    global _kb_capture_listener
    if _kb_capturing[0]:
        prev=_kb_capturing[0]
        _kb_buttons[prev].config(text=_kb_vars[prev].get() or "...",fg=T("fg2"))
        _kb_capturing[0]=None
        _kb_held_mods.clear()
    if _kb_capture_hint: _kb_capture_hint.config(text="")
    _kb_cancel_btn.pack_forget()
    if _kb_capture_listener:
        thr=_kb_capture_listener
        _kb_capture_listener=None
        import threading
        threading.Thread(target=thr.stop, daemon=True).start()

_kb_cancel_btn=tk.Button(kbb,text="✕ Cancel capture",command=_cancel_capture,
                          bg=T("bg2"),fg=T("red"),activebackground=T("bg3"),
                          relief="flat",font=("Helvetica",8,"bold"),cursor="hand2",
                          padx=6,pady=2)
_reg(_kb_cancel_btn,"bg","bg2");_reg(_kb_cancel_btn,"fg","red");_reg(_kb_cancel_btn,"activebackground","bg3")
# not packed initially — only shown while a capture is in progress

for key,label in _KB_DEFS:
    row=Wf(kbb); row.pack(fill="x",pady=2)
    tk.Label(row,text=label,width=20,anchor="w",bg=T("bg"),fg=T("fg2"),
             font=("Helvetica",9)).pack(side="left")
    var=tk.StringVar(value=settings.get(key))
    _kb_vars[key]=var
    cur=var.get() or "..."
    btn=tk.Button(row,text=cur,width=14,
                  bg=T("bg2"),fg=T("fg2"),activebackground=T("bg3"),
                  activeforeground=T("fg"),relief="flat",
                  font=("Helvetica",9),cursor="hand2",anchor="w",padx=6)
    _reg(btn,"bg","bg2");_reg(btn,"fg","fg2");_reg(btn,"activebackground","bg3")
    btn.config(command=lambda k=key: _start_capture(k))
    btn.pack(side="left",padx=(4,0))
    _kb_buttons[key]=btn

    def _reset_one(k=key):
        if _kb_capturing[0]==k: _cancel_capture()
        default=config.DEFAULTS.get(k,"")
        _kb_vars[k].set(default)
        _kb_buttons[k].config(text=default or "...",fg=T("fg2"))
    rst=tk.Button(row,text="↺",width=2,command=_reset_one,
                  bg=T("bg2"),fg=T("fg3"),activebackground=T("bg3"),
                  activeforeground=T("fg"),relief="flat",
                  font=("Helvetica",9),cursor="hand2")
    _reg(rst,"bg","bg2");_reg(rst,"fg","fg3");_reg(rst,"activebackground","bg3")
    rst.pack(side="left",padx=(4,0))

def _apply_kb():
    # cancel any in-progress capture first
    if _kb_capturing[0]:
        prev=_kb_capturing[0]
        _kb_buttons[prev].config(text=_kb_vars[prev].get() or "...",fg=T("fg2"))
        _kb_capturing[0]=None
        _kb_held_mods.clear()
        if _kb_capture_hint: _kb_capture_hint.config(text="")
        if _kb_cancel_btn: _kb_cancel_btn.pack_forget()
    # save all keybinds
    for k,v in _kb_vars.items():
        val=v.get().strip().lower()
        # strip the warning suffix if present
        val=val.split("  ")[0]
        if val or config.DEFAULTS.get(k)=="": settings.set(k,val)
    # update button labels to clean display
    for k,btn in _kb_buttons.items():
        btn.config(text=settings.get(k) or "...",fg=T("fg2"))
    set_status("idle","keybinds saved — restart hotkeys take effect now")

def _reset_all_kb():
    if not messagebox.askyesno("Reset keybinds",
            "Reset every keybind to its factory default? Click Apply "
            "afterward to save."):
        return
    _cancel_capture()
    for k,var in _kb_vars.items():
        default=config.DEFAULTS.get(k,"")
        var.set(default)
        _kb_buttons[k].config(text=default or "...",fg=T("fg2"))

def _clear_all_kb():
    if not messagebox.askyesno("Clear all keybinds",
            "Reset every keybind to empty? This disables all hotkeys until "
            "you set new ones and click Apply."):
        return
    _cancel_capture()
    for k,var in _kb_vars.items():
        var.set("")
        _kb_buttons[k].config(text="...",fg=T("fg2"))
    _apply_kb()

kb_btn_row=Wf(kbb); kb_btn_row.pack(fill="x",pady=(6,2))
Wb(kb_btn_row,"Apply keybinds",_apply_kb,pady=4).pack(side="left",anchor="w")
Wb(kb_btn_row,"Reset all to defaults",_reset_all_kb,bg="bg2",fg="fg2",pady=4
  ).pack(side="left",anchor="w",padx=(8,0))
Wb(kb_btn_row,"Clear all keybinds",_clear_all_kb,bg="bg2",fg="red",pady=4
  ).pack(side="left",anchor="w",padx=(8,0))
Wsep(_inner)

# ══════════════════════════════════════════════════════════════════════════════
#  SESSION MANAGER (X11 / Wayland switcher)
# ══════════════════════════════════════════════════════════════════════════════
sec_sess=Section(_inner,"Session Manager  🖥","sec_session")
sb3=sec_sess.body

_sess_info = session_switch.get_switch_info()
_curr_sess = _sess_info["session"]
_curr_dm   = _sess_info["display_manager"]

# current status row
st_row=Wf(sb3); st_row.pack(fill="x",pady=(0,4))
sess_col = "orange" if _curr_sess=="wayland" else "green" if _curr_sess=="x11" else "fg2"
tk.Label(st_row,text="Session:",bg=T("bg"),fg=T("fg2"),font=("Helvetica",9)).pack(side="left")
tk.Label(st_row,text=f"  {_curr_sess.upper()}",bg=T("bg"),fg=T(sess_col),
         font=("Helvetica",9,"bold")).pack(side="left")
tk.Label(st_row,text=f"   DM: {_curr_dm}",bg=T("bg"),fg=T("fg3"),
         font=("Helvetica",8)).pack(side="left")

if _curr_sess == "wayland":
    warn=tk.Label(sb3,
         text="ℹ  Wayland detected — mouse/keyboard injection uses /dev/uinput and hotkeys use evdev "
              "(needs access to /dev/input and /dev/uinput). X11 still has the best compatibility.",
         bg=T("bg"),fg=T("orange"),font=("Helvetica",8),
         anchor="w",wraplength=270,justify="left")
    warn.pack(fill="x",pady=(0,6))

# mouse injection backend picker
mouse_mode_var=tk.StringVar(value=settings.get("mouse_mode") or "auto")
mouse_status=tk.Label(sb3,text="",bg=T("bg"),fg=T("fg3"),font=("Helvetica",8),
                      anchor="w",wraplength=270,justify="left")

def _mouse_status_text():
    t=f"🖱 Mouse backend in use: {injector.MOUSE_BACKEND}"
    if injector.MOUSE_NOTE: t+=f"\n⚠ {injector.MOUSE_NOTE}"
    return t

def _set_mouse_mode():
    settings.set("mouse_mode",mouse_mode_var.get())
    injector.apply_mouse_mode()
    mouse_status.config(text=_mouse_status_text(),
                        fg=T("orange") if injector.MOUSE_NOTE else T("fg3"))

Wl(sb3,"Mouse injection:",ck="fg2").pack(fill="x",pady=(2,0))
mm_row=Wf(sb3); mm_row.pack(fill="x")
for _lbl,_val in [("Auto","auto"),("Absolute","absolute"),("Relative","relative"),("X11","pyautogui")]:
    Wrb(mm_row,_lbl,mouse_mode_var,_val,cmd=_set_mouse_mode,bk="bg").pack(side="left",padx=(0,4))
mouse_status.config(text=_mouse_status_text(),
                    fg=T("orange") if injector.MOUSE_NOTE else T("fg3"))
mouse_status.pack(fill="x",pady=(2,0))
Wl(sb3,"Absolute: exact positions (screen size autodetected, override via screen_w/screen_h in settings.json). "
       "Relative: tracks position from the bottom-right corner; tune rel_scale if it lands short/long.",
   sz=8,ck="fg3",wraplength=270,justify="left").pack(fill="x",pady=(2,2))
Wb(sb3,"Recalibrate relative mouse",injector.recalibrate,pady=3).pack(anchor="w",pady=(0,4))

# how mouse movement is recorded
record_mode_var=tk.StringVar(value=settings.get("record_mode") or "positions")
Wl(sb3,"Record mouse as:",ck="fg2").pack(fill="x",pady=(6,0))
rm_row=Wf(sb3); rm_row.pack(fill="x")
for _lbl,_val in [("Positions (desktop)","positions"),("Movement (games)","deltas")]:
    Wrb(rm_row,_lbl,record_mode_var,_val,
        cmd=lambda:settings.set("record_mode",record_mode_var.get()),bk="bg").pack(side="left",padx=(0,4))
Wl(sb3,"Games that hide/lock the pointer (Roblox, FPS) need 'Movement': it records raw mouse "
       "movement, never moves your cursor to a corner, and replays from wherever the pointer is. "
       "'Positions' is for normal desktop clicking. Needs /dev/input access.",
   sz=8,ck="fg3",wraplength=270,justify="left").pack(fill="x",pady=(2,2))

# commands display
def _make_cmd_box(parent, title, cmds):
    tf=tk.Frame(parent,bg=T("bg2"),highlightthickness=1,highlightbackground=T("bg3"))
    _reg(tf,"bg","bg2"); _reg(tf,"highlightbackground","bg3")
    tf.pack(fill="x",pady=3)
    tk.Label(tf,text=title,bg=T("bg2"),fg=T("accent"),
             font=("Helvetica",8,"bold"),anchor="w").pack(fill="x",padx=6,pady=(4,2))
    for cmd in cmds:
        is_cmd = not cmd.startswith("#")
        tk.Label(tf,text=cmd,
                 bg=T("bg2"),fg=(T("fg") if is_cmd else T("fg3")),
                 font=("Courier" if is_cmd else "Helvetica",8),
                 anchor="w",wraplength=260,justify="left").pack(fill="x",padx=6)
    return tf

if _sess_info["to_x11_cmds"]:
    _make_cmd_box(sb3,"Commands to switch to X11:",_sess_info["to_x11_cmds"])

if _sess_info["to_wayland_cmds"]:
    _make_cmd_box(sb3,"Commands to switch back to Wayland:",_sess_info["to_wayland_cmds"])

# notes
for note in _sess_info["notes"]:
    tk.Label(sb3,text=f"ℹ  {note}",bg=T("bg"),fg=T("fg3"),
             font=("Helvetica",8),anchor="w",wraplength=270,justify="left"
             ).pack(fill="x",pady=1)

# input access check / permission request
Wl(sb3,"Input access",ck="fg2").pack(fill="x",pady=(8,0))
access_lbl=tk.Label(sb3,text="",bg=T("bg"),fg=T("fg3"),font=("Helvetica",8),
                    anchor="w",wraplength=270,justify="left")
access_lbl.pack(fill="x",pady=(2,2))

def _check_access():
    lines=[]; bad=False
    for label,ok,hint in injector.check_access():
        lines.append(("✓ " if ok else "✗ ")+label+("" if ok else f"\n    → {hint}"))
        bad = bad or not ok
    access_lbl.config(text="\n".join(lines),fg=T("orange") if bad else T("green"))

def _request_access():
    ok,msg=injector.request_x11_access()
    access_lbl.config(text=msg,fg=T("green") if ok else T("red"))

btn_acc=Wf(sb3); btn_acc.pack(fill="x",pady=(0,4))
Wb(btn_acc,"Check input access",_check_access,pady=3).pack(side="left",padx=(0,6))
Wb(btn_acc,"Request remote-access permission",_request_access,pady=3).pack(side="left")
Wl(sb3,"On Wayland the desktop may ask once to allow 'Remote Desktop' for the X11 input path. "
       "Use the second button to get that prompt now instead of at an odd moment.",
   sz=8,ck="fg3",wraplength=270,justify="left").pack(fill="x",pady=(0,2))

# action buttons + result label
sess_result=tk.Label(sb3,text="",bg=T("bg"),fg=T("green"),
                     font=("Helvetica",8),anchor="w",wraplength=270)
sess_result.pack(fill="x",pady=(4,0))

btn_row3=Wf(sb3); btn_row3.pack(fill="x",pady=(4,2))

def _run_to_x11():
    sess_result.config(text="Running… (pkexec will ask for password)",fg=T("orange"))
    btn_row3.update()
    ok,msg=session_switch.run_switch_to_x11(_curr_dm)
    sess_result.config(text=msg,fg=(T("green") if ok else T("red")))

def _run_to_wayland():
    sess_result.config(text="Running…",fg=T("orange"))
    btn_row3.update()
    ok,msg=session_switch.run_switch_to_wayland(_curr_dm)
    sess_result.config(text=msg,fg=(T("green") if ok else T("red")))

if _sess_info["can_switch"] and _curr_dm == "gdm":
    Wb(btn_row3,"→ Switch to X11",_run_to_x11,
       pady=4,padx=6).pack(side="left",padx=(0,6))
    Wb(btn_row3,"→ Switch to Wayland",_run_to_wayland,
       pady=4,padx=6).pack(side="left")
else:
    tk.Label(btn_row3,
             text="Use the gear icon at login screen to switch session manually.",
             bg=T("bg"),fg=T("fg3"),font=("Helvetica",8),
             wraplength=270,justify="left").pack(side="left")

Wsep(_inner)

# ── feedback ──────────────────────────────────────────────────────────────────
def open_feedback():
    cfg=feedback.FeedbackConfig(version.APP_NAME,version.APP_VERSION,version.SUPPORT_EMAIL,
                                endpoint_url=(settings.get("feedback_endpoint") or "").strip())
    feedback_ui.open_feedback_window(root,cfg,T)

Wsep(_inner)
# ── appearance ────────────────────────────────────────────────────────────────
sec_ui=Section(_inner,"Appearance  🎨","sec_ui")
ub=sec_ui.body
design_var=tk.StringVar(value=settings.get("design") or "list")
theme_var=tk.StringVar(value=settings.get("theme"))
layout_var=tk.StringVar(value=settings.get("layout"))
frameless_var=tk.BooleanVar(value=settings.get("frameless"))
start_hidden_var=tk.BooleanVar(value=settings.get("start_hidden"))

def _choice(label,var,options,cmd):
    row=Wf(ub); row.pack(fill="x",pady=1)
    Wl(row,label,width=12).pack(side="left")
    for text,val in options:
        Wrb(row,text,var,val,cmd=lambda:cmd(var.get()),bk="bg").pack(side="left",padx=(0,6))

_choice("Design",design_var,[("List","list"),("Tabs","tabs")],lambda v:set_design(v))
_choice("Theme",theme_var,[("Dark","dark"),("Light","light")],set_theme)
_choice("Human mode",layout_var,[("Side by side","horizontal"),("Stacked","vertical")],set_layout)

def _start_hidden_changed():
    if start_hidden_var.get() and not settings.get("hk_show"):
        start_hidden_var.set(False)
        messagebox.showinfo("TaskLight","Set a 'Show / hide window' key in Keybinds first.")
    settings.set("start_hidden",start_hidden_var.get())

def _frameless_changed():
    settings.set("frameless",frameless_var.get()); _apply_frameless(frameless_var.get())
Wc(ub,"Hide the system title bar",frameless_var,cmd=_frameless_changed).pack(fill="x")
Wc(ub,"Start hidden (hotkeys only)",start_hidden_var,cmd=_start_hidden_changed).pack(fill="x")
Wb(ub,"Hide window now",hide_now,bg="bg2",fg="fg",pady=3).pack(anchor="w",pady=(2,2))
Wl(ub,f"TaskLight v{version.APP_VERSION}  ·  {version.BUILD}",sz=8,ck="fg3").pack(fill="x",pady=(2,0))

Wsep(_inner)
foot=Wf(_inner); foot.pack(fill="x",pady=(0,4))
Wb(foot,"Leave Feedback",open_feedback,bg="bg2",fg="fg",pady=5).pack(side="left",fill="x",expand=True,padx=(0,2))
Wb(foot,"View log",lambda:log_ui.open_log_window(root,T),bg="bg2",fg="fg",pady=5).pack(side="left",fill="x",expand=True,padx=(2,0))

# ── quit button ───────────────────────────────────────────────────────────────
Wsep(_inner)
Wb(_inner,f"Quit  [{settings.get('hk_quit').upper()}]",
   emergency_quit,bg="bg",fg="fg3",hover="bg2",pady=5).pack(fill="x")

# ══════════════════════════════════════════════════════════════════════════════
#  DESIGNS
# ══════════════════════════════════════════════════════════════════════════════
# "list": every section stacked and collapsible (the original look)
# "tabs": a grid of buttons; only the chosen section is shown
_list_layout=[(w,w.pack_info()) for w in _inner.pack_slaves()]

tab_bar=Wf(_inner)
tab_var=tk.StringVar(value=Section.all[0].title)
def _show_tab():
    _apply_design(); _canvas.yview_moveto(0)
for _i,_s in enumerate(Section.all):
    _b=tk.Radiobutton(tab_bar,text=_s.title,variable=tab_var,value=_s.title,
                      command=_show_tab,indicatoron=False,font=("Helvetica",8),
                      bg=T("bg2"),fg=T("fg"),selectcolor=T("bg4"),
                      activebackground=T("bg3"),activeforeground=T("fg"),
                      relief="flat",offrelief="flat",bd=0,pady=4,cursor="hand2")
    for _p,_k in (("bg","bg2"),("fg","fg"),("selectcolor","bg4"),
                  ("activebackground","bg3"),("activeforeground","fg")):
        _reg(_b,_p,_k)
    _b.grid(row=_i//3,column=_i%3,sticky="ew",padx=1,pady=1)
for _c in range(3): tab_bar.columnconfigure(_c,weight=1,uniform="tab")

def _apply_design():
    tabs=settings.get("design")=="tabs"
    for w in _inner.pack_slaves(): w.pack_forget()
    boxes=[s.box for s in Section.all]
    if tabs:
        tab_bar.pack(fill="x",padx=8,pady=(2,4))
        chosen=next(s for s in Section.all if s.title==tab_var.get())
        chosen.box.pack(fill="x")
        chosen.expand(True)
        # keep only the footer from the list layout
        first_footer=max(i for i,(w,_) in enumerate(_list_layout) if w in boxes)+1
        rest=_list_layout[first_footer:]
    else:
        for s in Section.all: s.expand(bool(settings.get(s._key)))
        rest=_list_layout
    for w,info in rest:
        info={k:v for k,v in info.items() if k!="in"}
        w.pack(**info)

def set_design(name):
    settings.set("design",name)
    if name=="tabs": tab_var.set("Appearance  🎨")   # stay where the choice was made
    _apply_design(); _canvas.yview_moveto(0)

_apply_design()

# ══════════════════════════════════════════════════════════════════════════════
#  STARTUP
# ══════════════════════════════════════════════════════════════════════════════
_auto=settings.get("auto_load_preset")
if _auto:
    try:
        state.events=presets.load_inapp(_auto)
        preset_name_var.set(_auto)
    except:
        try:
            for name,path,sz,fmt in presets.list_files():
                if name==_auto:
                    state.events=presets.load_file(path)
                    preset_name_var.set(_auto); break
        except: pass

_refresh_load_list()

if settings.get("mini_mode"):
    full_outer.pack_forget(); mini_btn.config(text="⊞"); _refresh_mini()
else:
    _refresh_mini(); _fit_full()
if settings.get("frameless"):
    root.after(200,lambda:_apply_frameless(True))
if (settings.get("start_hidden") or "--hidden" in sys.argv) and settings.get("hk_show"):
    root.after(400,toggle_window)    # hotkeys keep working; hk_show brings it back
elif settings.get("start_hidden") or "--hidden" in sys.argv:
    applog.log.warning("start hidden ignored: no 'Show / hide window' key is set")

# last, so a failure above never leaves the mouse grabbed without a window
atexit.register(mouse_accel_input.engine.stop)
if settings.get("accel_enabled") and "--no-accel" not in sys.argv:
    mouse_accel_input.engine.start()
_accel_poll()
if xh_on_var.get(): _xhair.show(_xh_config())
_xh_tick()

def _autosave():
    try: _push_settings()
    except: pass
    root.after(8000,_autosave)
root.after(8000,_autosave)
root.mainloop()
