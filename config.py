# TaskLight · config.py
# Original work by somore100 · https://github.com/somore100/tasklight
# Copyright (c) 2026 somore100 · SPDX-License-Identifier: LicenseRef-TaskLight-1.0

DEFAULTS = {
    # hotkeys
    "hk_quit":          "f9",
    "hk_record":        "f6",
    "hk_play":          "f7",
    "hk_stop":          "f8",
    "hk_pause":         "f5",
    "hk_jitter_solo":   "f1",
    "hk_clicker_solo":  "f2",
    "hk_net_blocker":   "f3",
    "hk_dup_solo":      "f4",
    "hk_ghost":         "",
    "hk_show":          "ctrl+shift+t",   # show / hide the window
    "hk_crosshair":     "",               # show / hide the crosshair
    "start_hidden":     False,

    # playback
    "speed":    "1.0",
    "loops":    "1",
    "infinite": False,

    # human mode
    "human_enabled":        False,
    "delay_addon":          False,
    "delay_min":            "0.01",
    "delay_max":            "0.05",
    "smooth_addon":         False,
    "smooth_steps":         "8",
    "jitter_addon":         False,
    "jitter_px":            "3",
    "jitter_max":           "8",
    "jitter_aggression":    "5",
    "clicker_addon":        False,
    "clicker_cps_base":     "13",
    "clicker_cps_loss":     "3",
    "clicker_cps_min":      "5",
    "clicker_cps_max":      "30",
    "clicker_hold_min":     "0.02",
    "clicker_hold_max":     "0.08",
    "clicker_burst_chance": "0.12",
    "clicker_burst_min":    "0.08",
    "clicker_burst_max":    "0.25",
    "clicker_slip_chance":  "0.03",

    # click duplicator
    "dup_enabled":    False,
    "dup_addon":      True,
    "dup_solo":       False,
    "dup_count":      "1",
    "dup_gap_ms":     "80",
    "dup_mode":       "random",
    "dup_use_jitter": False,

    # fps monitor
    "fps_enabled":    False,
    "fps_prefer_gpu": True,
    "fps_show_mini":  True,
    "fps_region":     None,

    # system monitor
    "sysmon_enabled":    False,
    "sysmon_interval":   "1.0",
    "sysmon_show_cpu":   True,
    "sysmon_show_ram":   True,
    "sysmon_show_gpu":   True,
    "sysmon_show_disk":  False,
    "sysmon_show_net":   False,
    "sysmon_show_temp":  False,
    "sysmon_show_mini":  True,
    "sysmon_show_cores": False,

    # ghost mode (click-through / clicks suppressed during playback)
    "ghost_mode": False,

    # UI
    "theme":          "dark",
    "layout":         "horizontal",
    "mini_mode":      False,
    "always_on_top":  True,
    "failsafe":       False,
    "wayland_banner": True,
    "feedback_endpoint": "",   # optional HTTPS relay for direct feedback sending (see feedback.py)

    # mouse injection backend (see injector.py)
    "record_mode":    "positions",  # "positions" (desktop) | "deltas" (games with a locked pointer)
    "frameless":      False,
    "builder_marker_size": "normal",   # "tiny" | "small" | "normal" | "large"
    "builder_bar_size":    "normal",
    "builder_marker_style": "target",  # "target" | "crosshair" | "dot"
    "design":         "list",   # "list" (all sections) | "tabs" (one at a time)
    "mouse_mode":     "auto",   # "auto" | "absolute" | "relative" | "pyautogui"
    "screen_w":       0,        # 0 = autodetect (absolute mode)
    "screen_h":       0,
    "rel_scale":      "1.0",    # relative mode: tune if the cursor lands short/long

    # adaptive mouse acceleration, live mouse only (see mouse_accel.py)
    "accel_enabled":     False,
    "accel_sensitivity": "1.0",
    "accel_strength":    "1.0",
    "accel_max":         "2.0",
    "accel_curve":       "smooth",   # "smooth" | "linear" | "power"
    "accel_threshold":   "400",      # mouse counts per second
    "accel_smoothing":   "20",       # ms, speed estimate only

    # crosshair overlay (see crosshair.py)
    "crosshair_enabled":   False,
    "crosshair_style":     "cross",     # "cross" | "circle" | "dot"
    "crosshair_color":     "#00ff00",
    "crosshair_size":      "6",
    "crosshair_thickness": "2",
    "crosshair_gap":       "3",
    "crosshair_dot":       "0",         # centre dot, 0 = none
    "crosshair_outline":   "1",
    "crosshair_offset_x":  "0",
    "crosshair_offset_y":  "0",

    # on-screen macro builder: hide its markers while a macro plays
    "builder_hide_running": False,

    # section collapse
    "sec_accel":      False,
    "sec_crosshair":  False,
    "sec_playback":   True,
    "sec_human":      True,
    "sec_presets":    True,
    "sec_keybinds":   True,
    "sec_network":    True,
    "sec_sysmon":     True,

    # presets
    "preset_mode":      "simple",
    "preset_folder":    "",
    "auto_load_preset": "",
    "presets":          {},

    # clicker/duplicator buttons
    "clicker_button":   "left",   # "left" | "right" | "both"
    "dup_button":       "same",   # "same" | "left" | "right" | "both"

    # network
    "net_iface":          "",
    "net_ping_host":      "8.8.8.8",
    "net_show_mini_ping": True,
}
