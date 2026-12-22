# TaskLight · log_ui.py
# Original work by somore100 · https://github.com/somore100/tasklight
# Copyright (c) 2026 somore100 · SPDX-License-Identifier: LicenseRef-TaskLight-1.0

"""log_ui.py — in-app log viewer window."""
import tkinter as tk
import applog

_open_window = None


def open_log_window(parent, theme):
    global _open_window
    if _open_window is not None:
        try:
            _open_window.deiconify(); _open_window.lift()
            return
        except tk.TclError:
            _open_window = None

    T = theme
    win = tk.Toplevel(parent)
    _open_window = win
    win.title("TaskLight log")
    win.configure(bg=T("bg"))
    win.geometry("720x420")

    def _close():
        global _open_window
        _open_window = None
        win.destroy()
    win.protocol("WM_DELETE_WINDOW", _close)

    bar = tk.Frame(win, bg=T("bg")); bar.pack(side="bottom", fill="x", padx=8, pady=8)
    body = tk.Frame(win, bg=T("bg")); body.pack(fill="both", expand=True, padx=8, pady=(8, 0))
    scroll = tk.Scrollbar(body); scroll.pack(side="right", fill="y")
    text = tk.Text(body, bg=T("bg2"), fg=T("fg"), relief="flat", wrap="none",
                   font=("Courier", 8), yscrollcommand=scroll.set)
    text.pack(side="left", fill="both", expand=True)
    scroll.config(command=text.yview)

    def _refresh():
        text.config(state="normal")
        text.delete("1.0", "end")
        text.insert("1.0", applog.tail())
        text.config(state="disabled")
        text.see("end")

    def _copy():
        win.clipboard_clear(); win.clipboard_append(applog.tail())

    for label, cmd, side in [("Refresh", _refresh, "left"), ("Copy", _copy, "left"),
                             ("Close", _close, "right")]:
        tk.Button(bar, text=label, command=cmd, bg=T("bg2"), fg=T("fg"),
                  activebackground=T("bg3"), activeforeground=T("fg"),
                  relief="flat", bd=0, padx=10, pady=4, cursor="hand2"
                  ).pack(side=side, padx=(0, 6))
    tk.Label(bar, text=applog.PATH, bg=T("bg"), fg=T("fg3"),
             font=("Helvetica", 8)).pack(side="left", padx=6)
    _refresh()
