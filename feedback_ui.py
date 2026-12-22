# TaskLight · feedback_ui.py
# Original work by somore100 · https://github.com/somore100/tasklight
# Copyright (c) 2026 somore100 · SPDX-License-Identifier: LicenseRef-TaskLight-1.0

"""
feedback_ui.py — Tk feedback window built on feedback.py (reusable).

    import feedback, feedback_ui
    cfg = feedback.FeedbackConfig("MyApp", "1.0", "support@example.com")
    feedback_ui.open_feedback_window(root, cfg, theme=lambda k: "#202020")

`theme(key)` must return a colour for: bg bg2 bg3 fg fg2 fg3 accent green red orange.
"""
import threading
import tkinter as tk
from tkinter import ttk
import feedback

_open_window = None


def open_feedback_window(parent, cfg, theme):
    """Open the feedback window (or focus it if it is already open)."""
    global _open_window
    if _open_window is not None:
        try:
            _open_window.deiconify(); _open_window.lift(); _open_window.focus_force()
            return
        except tk.TclError:
            _open_window = None

    T = theme
    win = tk.Toplevel(parent)
    _open_window = win
    win.title(f"Leave Feedback — {cfg.app_name}")
    win.configure(bg=T("bg"))
    win.minsize(400, 520)
    win.geometry("440x600")
    win.transient(parent)
    win.protocol("WM_DELETE_WINDOW", lambda: _close())

    def _close():
        global _open_window
        _open_window = None
        win.destroy()

    def label(text, **kw):
        return tk.Label(win, text=text, bg=T("bg"), fg=kw.pop("fg", T("fg2")),
                        font=kw.pop("font", ("Helvetica", 9)), anchor="w", **kw)

    def entry(var):
        return tk.Entry(win, textvariable=var, bg=T("bg3"), fg=T("fg"),
                        insertbackground=T("accent"), relief="flat",
                        font=("Helvetica", 10), highlightthickness=1,
                        highlightbackground=T("fg3"), highlightcolor=T("accent"))

    def button(parent_, text, cmd, fg="fg", bg="bg2"):
        b = tk.Button(parent_, text=text, command=cmd, bg=T(bg), fg=T(fg),
                      activebackground=T("bg3"), activeforeground=T(fg),
                      relief="flat", bd=0, cursor="hand2",
                      font=("Helvetica", 10, "bold"), padx=10, pady=5)
        b.bind("<Enter>", lambda _: b.config(bg=T("bg3")))
        b.bind("<Leave>", lambda _: b.config(bg=T(bg)))
        return b

    pad = dict(padx=16)

    tk.Label(win, text="Leave Feedback", bg=T("bg"), fg=T("fg"),
             font=("Helvetica", 13, "bold")).pack(pady=(12, 2), **pad)

    # report type
    label("Report type").pack(fill="x", pady=(8, 0), **pad)
    type_var = tk.StringVar(value=feedback.REPORT_TYPES[0][0])
    ttk.Combobox(win, textvariable=type_var, state="readonly",
                 values=[n for n, _ in feedback.REPORT_TYPES]
                 ).pack(fill="x", pady=(2, 0), **pad)

    # app info (read-only, automatic)
    label(f"Application: {cfg.app_name}  ·  Version: {cfg.app_version}",
          fg=T("fg3"), font=("Helvetica", 8)).pack(fill="x", pady=(4, 0), **pad)

    # name / title
    label("Your name (optional)").pack(fill="x", pady=(8, 0), **pad)
    name_var = tk.StringVar()
    entry(name_var).pack(fill="x", pady=(2, 0), **pad)

    label("Title *").pack(fill="x", pady=(8, 0), **pad)
    title_var = tk.StringVar()
    entry(title_var).pack(fill="x", pady=(2, 0), **pad)
    label("e.g. “UI is not working”, “Crashes on startup”, “Feature suggestion: custom themes”",
          fg=T("fg3"), font=("Helvetica", 8)).pack(fill="x", **pad)

    # description
    label("Description *").pack(fill="x", pady=(8, 0), **pad)
    desc_frame = tk.Frame(win, bg=T("bg"))
    desc_frame.pack(fill="both", expand=True, pady=(2, 0), **pad)
    desc = tk.Text(desc_frame, height=7, wrap="word", bg=T("bg3"), fg=T("fg"),
                   insertbackground=T("accent"), relief="flat",
                   font=("Helvetica", 10), highlightthickness=1,
                   highlightbackground=T("fg3"), highlightcolor=T("accent"),
                   undo=True)
    desc.pack(fill="both", expand=True)

    # optional system info with visible preview
    sys_var = tk.BooleanVar(value=False)
    preview = tk.Text(win, height=7, wrap="word", bg=T("bg2"), fg=T("fg2"),
                      relief="flat", font=("Courier", 8), state="disabled")
    sysinfo_cache = {}

    def _toggle_sys():
        if sys_var.get():
            if not sysinfo_cache:
                sysinfo_cache.update(feedback.collect_sysinfo(cfg))
            preview.config(state="normal"); preview.delete("1.0", "end")
            width = max(len(k) for k in sysinfo_cache)
            preview.insert("1.0", "This will be included in your report:\n" + "\n".join(
                f"{k.ljust(width)} : {v}" for k, v in sysinfo_cache.items()))
            preview.config(state="disabled")
            preview.pack(fill="x", pady=(4, 0), after=sys_chk, **pad)
        else:
            preview.pack_forget()

    sys_chk = tk.Checkbutton(win, text="Include my computer specifications",
                             variable=sys_var, command=_toggle_sys,
                             bg=T("bg"), fg=T("fg"), selectcolor=T("bg2"),
                             activebackground=T("bg"), activeforeground=T("fg"),
                             font=("Helvetica", 9), anchor="w", relief="flat", bd=0)
    sys_chk.pack(fill="x", pady=(8, 0), **pad)
    label("OS, CPU, GPU, RAM and architecture only — no username, hostname or serials. "
          "Nothing is collected unless this is ticked.",
          fg=T("fg3"), font=("Helvetica", 8), wraplength=400, justify="left"
          ).pack(fill="x", **pad)

    status = tk.Label(win, text="", bg=T("bg"), fg=T("fg2"), font=("Helvetica", 9),
                      anchor="w", wraplength=400, justify="left")
    status.pack(fill="x", pady=(6, 0), **pad)

    def _set_status(text, kind="fg2"):
        status.config(text=text, fg=T(kind))

    # actions
    def _gather():
        rtype = type_var.get()
        title = title_var.get()
        text = desc.get("1.0", "end").strip()
        errors = feedback.validate(rtype, title, text)
        if errors:
            _set_status("\n".join(errors), "red")
            return None
        info = None
        if sys_var.get():
            if not sysinfo_cache:
                sysinfo_cache.update(feedback.collect_sysinfo(cfg))
            info = dict(sysinfo_cache)
        subject = feedback.build_subject(cfg, rtype, title)
        body = feedback.build_body(cfg, rtype, name_var.get(), title, text, info)
        return rtype, title, subject, body

    def _copy(body):
        try:
            win.clipboard_clear(); win.clipboard_append(body); win.update()
        except tk.TclError:
            pass

    def _send():
        data = _gather()
        if not data:
            return
        rtype, title, subject, body = data
        if cfg.endpoint_url:
            send_btn.config(state="disabled"); _set_status("Sending…", "orange")

            def work():
                ok, msg = feedback.send_via_endpoint(cfg, rtype, title, subject, body)
                def done():
                    try:
                        send_btn.config(state="normal")
                        _set_status(("✓ " if ok else "✗ ") + msg, "green" if ok else "red")
                    except tk.TclError:
                        pass
                try: win.after(0, done)
                except Exception: pass
            threading.Thread(target=work, daemon=True).start()
        else:
            _copy(body)
            ok, msg = feedback.open_mail_client(cfg, subject, body)
            _set_status(("✓ " if ok else "✗ ") + msg + "  (A copy is on your clipboard.)",
                        "green" if ok else "red")

    def _gmail():
        data = _gather()
        if not data:
            return
        _, _, subject, body = data
        _copy(body)
        ok = feedback.open_gmail(cfg, subject, body)
        _set_status("✓ Opened Gmail compose — press Send there." if ok
                    else "✗ Couldn't open the browser. Use “Copy report”.",
                    "green" if ok else "red")

    def _copy_btn():
        data = _gather()
        if not data:
            return
        _copy(f"To: {cfg.support_email}\nSubject: {data[2]}\n\n{data[3]}")
        _set_status(f"✓ Report copied. Email it to {cfg.support_email}.", "green")

    row = tk.Frame(win, bg=T("bg")); row.pack(fill="x", pady=(8, 12), **pad)
    send_btn = button(row, "Send" if cfg.endpoint_url else "Send via email app", _send, fg="accent")
    send_btn.pack(side="left")
    if not cfg.endpoint_url:
        button(row, "Open Gmail", _gmail).pack(side="left", padx=(6, 0))
        button(row, "Copy report", _copy_btn).pack(side="left", padx=(6, 0))
    button(row, "Close", _close, fg="fg2").pack(side="right")

    title_var.trace_add("write", lambda *_: status.config(text="") if status.cget("fg") == T("red") else None)
    win.after(100, lambda: (win.focus_force(), None))
