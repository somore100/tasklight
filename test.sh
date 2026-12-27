#!/usr/bin/env bash
# TaskLight · test.sh
# Original work by somore100 · https://github.com/somore100/tasklight
# Copyright (c) 2026 somore100 · SPDX-License-Identifier: LicenseRef-TaskLight-1.0

# TaskLight self-test.   ./test.sh
# Never moves your mouse or types. The window check opens TaskLight for a few
# seconds from a temporary copy, so your settings are not touched.
cd "$(dirname "$0")" || exit 1
PY=python3
[ -x venv/bin/python ] && venv/bin/python -c "" 2>/dev/null && PY=venv/bin/python
export PYTHONDONTWRITEBYTECODE=1
fail=0
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT

step() {   # step "name" command...
    local name=$1; shift
    if "$@" >"$tmp/out" 2>&1; then echo "  PASS  $name"
    else echo "  FAIL  $name"; sed 's/^/        /' "$tmp/out" | tail -30; fail=1; fi
}
skip() { echo "  SKIP  $1 ($2)"; }

syntax() {
    "$PY" - <<'PY'
import glob
for f in glob.glob("*.py") + glob.glob("precise_aim/*.py"):
    compile(open(f, encoding="utf-8").read(), f, "exec")
PY
}
shell_syntax() { for f in *.sh; do bash -n "$f" || return 1; done; }

window() {
    local abs
    case "$PY" in */*) abs=$PWD/$PY ;; *) abs=$(command -v "$PY") ;; esac
    rm -rf "$tmp/app"; mkdir "$tmp/app" && cp ./*.py logo.png "$tmp/app/" || return 1
    printf '%s' "${1:-{\}}" >"$tmp/app/settings.json"
    (cd "$tmp/app" && timeout 8 "$abs" main.py)
    local code=$?
    [ $code -eq 124 ] || { echo "exited by itself with code $code"; return 1; }
    ! grep -E -A8 " (ERROR|CRITICAL) " "$tmp/app/tasklight.log"
}

package() {
    printf '#!/bin/sh\n' >"$tmp/fake"
    TASKLIGHT_BIN="$tmp/fake" OUT="$tmp/pkg" ./build_packages.sh deb tar
}

echo "TaskLight tests ($PY)"
step "Python syntax"   syntax
step "Shell syntax"    shell_syntax
step "Logic tests"     "$PY" tests/test_logic.py
step "Acceleration tests" "$PY" tests/test_accel.py
step "Crosshair tests" "$PY" tests/test_crosshair.py
step "Duplicator tests" "$PY" tests/test_duplicator.py
step "Macro builder tests" "$PY" tests/test_macro_builder.py
step "precise_aim"     "$PY" -m unittest precise_aim.test_precise_aim
step "Ownership headers" "$PY" tools/provenance.py --check

if [ -z "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]; then
    skip "Window opens" "no display"
elif ! "$PY" -c "import tkinter, pynput, pyautogui" >/dev/null 2>&1; then
    skip "Window opens" "tkinter/pynput/pyautogui not available to $PY"
else
    step "Window opens (list design)" window '{"design":"list"}'
    step "Window opens (tabs, light)" window '{"design":"tabs","theme":"light"}'
    step "Window opens (mini)"        window '{"mini_mode":true,"design":"tabs"}'
    step "Window opens (hidden)"      window '{"start_hidden":true}'
fi

if command -v dpkg-deb >/dev/null; then step "Packaging script" package
else skip "Packaging script" "dpkg-deb not installed"; fi

[ $fail -eq 0 ] && echo "All checks passed." || echo "Something failed, see above."
exit $fail
