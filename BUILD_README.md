# TaskLight — Build & Ship Guide

## Quick start: run from source

```bash
./setup_venv.sh          # creates venv/ and installs everything from requirements.txt
source venv/bin/activate
python3 main.py
```

`setup_venv.sh` builds the venv fresh using whatever `python3` is on your
`PATH`, so it's safe to run on any machine (Pop!_OS, Fedora, etc.) — a
committed/zipped `venv/` folder isn't, because compiled packages
(`evdev`, `Pillow`, `psutil`, `mss`) are built against one specific Python
version + architecture, and the venv's own scripts hardcode an absolute
path back to the interpreter that created them. Rebuilding locally with
this script avoids both problems.

---

## Option A: GitHub Actions (recommended — builds both Linux + Windows automatically)

1. Push your code to GitHub
2. Create a version tag to trigger a release build:
   ```bash
   git tag v1.0.0
   git push origin v1.0.0
   ```
3. GitHub Actions builds:
   - `TaskLight-x86_64.AppImage` (Linux, runs anywhere)
   - `TaskLight.exe` (Windows, standalone)
4. Both appear as downloadable files on the GitHub Releases page.

You can also trigger a build manually from the Actions tab → Build TaskLight → Run workflow.

---

## Option B: Build locally on Pop!_OS (Linux AppImage only)

```bash
# 1. set up (or reuse) the venv
./setup_venv.sh
source venv/bin/activate

# 2. build deps are already in requirements.txt (pyinstaller included)

# 3. download appimagetool (one time)
wget https://github.com/AppImage/AppImageKit/releases/download/continuous/appimagetool-x86_64.AppImage
chmod +x appimagetool-x86_64.AppImage

# 4. build
pyinstaller tasklight.spec --clean --noconfirm

# 5. make AppImage
mkdir -p AppDir/usr/bin AppDir/usr/share/applications
cp dist/tasklight AppDir/usr/bin/tasklight
# ... (see build_appimage.sh for full steps)
./appimagetool-x86_64.AppImage AppDir TaskLight-x86_64.AppImage

# 6. run
./TaskLight-x86_64.AppImage
```

---

## Option C: Windows .exe (run on a Windows machine)

```bat
pip install -r requirements.txt
pyinstaller tasklight_windows.spec --clean --noconfirm
```

Output: `dist\TaskLight.exe`

---

## Option D: Linux packages (.deb, .rpm, .tar.gz)

```bash
sudo dnf install dpkg rpm-build        # Ubuntu/Debian: sudo apt install dpkg-dev rpm
source venv/bin/activate && pip install pyinstaller
./build_packages.sh                    # or: ./build_packages.sh rpm
```

Output goes to `dist/packages/`. Install with `sudo dnf install ./file.rpm`
or `sudo apt install ./file.deb`. Installed copies keep settings and presets in
`~/.tasklight/`. A binary only runs on distros whose glibc is at least as new
as the build machine's, so build releases on the oldest one you support
(GitHub Actions uses Ubuntu).

## Option E: macOS (.app, .dmg)

macOS builds must run on a Mac (GitHub Actions does this for you):

```bash
pyinstaller tasklight_macos.spec --clean --noconfirm
hdiutil create -volname TaskLight -srcfolder dist/TaskLight.app -format UDZO dist/TaskLight-macOS.dmg
```

The app is not signed or notarised, so first launch needs right-click → Open.

---

## Testing

```bash
./test.sh
```

Runs syntax checks, logic tests (`tests/`), opens the window briefly from a
temporary copy, and test-builds the packages. It never moves the mouse or types.
Recording, playback and dragging in a real game still need a manual try.

---

## Ownership headers

Every source file starts with a 3-line header (project, "Original work by
somore100" + repo URL, copyright + license). It is generated from
`.provenance.toml`:

```bash
python3 tools/provenance.py           # preview
python3 tools/provenance.py --apply   # write / update headers
```

`./test.sh` fails if a new file has no header. Files that already carry another
copyright notice are skipped, never overwritten.

---

## Adaptive mouse acceleration (Linux)

"Mouse Acceleration" in the app makes the pointer travel further the faster you
move the mouse. Slow movement stays at the base sensitivity.

`multiplier = sensitivity × (1 + (max − 1) × f(t))`, where
`t = (speed − threshold) × strength / 4000`, limited to 0–1, and `f` is the
curve: smooth `3t² − 2t³`, linear `t`, power `t²`. Speed is in mouse counts per
second, so the same physical motion reads faster on a higher-DPI mouse.

How it works: the real mouse is grabbed (evdev) and replaced by a virtual one
(`tasklight-accel-N`). It needs the same `/dev/input` and `/dev/uinput` access
as below. The grab ends when TaskLight exits or crashes. If the pointer ever
misbehaves, press your Quit hotkey, or start with `--no-accel`.

Limits:
- Live mouse only. Macro playback is not accelerated a second time.
- Recordings made while it is on contain the accelerated movement.
- Not touchpads, tablets, trackpoints, or devices that are also keyboards.
- Windows and macOS are not supported.
- Your desktop applies its own acceleration on top. On GNOME, turn it off with
  `gsettings set org.gnome.desktop.peripherals.mouse accel-profile flat`
  (undo: `gsettings reset org.gnome.desktop.peripherals.mouse accel-profile`).
- Per-device desktop settings for your mouse do not carry over to the virtual one.
- Cannot run together with another tool that grabs the mouse (input-remapper,
  `precise_aim live`).
- Online games: anti-cheat may treat a virtual mouse that changes movement as
  cheating, with the account at risk. Check the game's rules first.

---

## On-screen macro builder

"✚ Build" minimises TaskLight and shows a floating toolbar at the edge of the
screen: run, add click, add drag, remove, save, load, hide markers, settings, close.
Drag the numbered markers onto your targets. Tap a marker to set the wait after
it, its hold or drag time (ms, seconds or minutes), the mouse button, and
which number it runs as. A drag can also move the pointer without holding the
button. Circle and toolbar sizes are in the toolbar's settings.

The markers are the current macro: Play, the hotkeys, speed, loops and the
preset buttons all work on them. Saving a preset and opening it again brings
the same markers back. Opening the builder on a recording shows its clicks and
drags; editing one then drops key presses and pointer movement, and "Undo changes
and exit" in the toolbar's settings brings the recording back.

While a macro runs, the markers let clicks through (or hide, if you tick the
box). The toolbar stays as a Stop button (✕ stops too), and moves aside if the
macro clicks where it was. A short note says how to stop: the Stop hotkey (F8 by
default) is the sure way, because a running macro moves your mouse.
The T button adds text written in advance, with an optional Enter: put a click
before it so the right window has the focus. Plain words are typed; anything else
is pasted, so any language and keyboard layout works (tick "terminal" for
Ctrl+Shift+V). Pasting replaces the clipboard, and on Wayland needs wl-clipboard.
A click or drag step can hold keys meanwhile ("Keys to hold": `shift`,
`ctrl+shift`, `w+a`), up to six at once.
Macro settings (the gear) has a circle style: target, crosshair (open cross on
the exact spot, number beside it) or dot (just the number), in four sizes.
F5 pauses and resumes a running macro (the toolbar shows a pause button too). A
drag in progress finishes first, so the mouse button is never left held.
Right-click the minus button to remove the first, last or all steps.

- Linux: X11 windows, through XWayland on a Wayland desktop. A native Wayland
  app in fullscreen may cover them.
- Windows: not yet tried on Windows.
- macOS: not supported.
- For games that lock the mouse to turn the camera, record instead.
- Dragging a marker gets less smooth with many drag arrows on screen.
- Some games forbid macros. Check their rules.

---

## Crosshair overlay

"Crosshair" in the app draws a crosshair in the middle of the primary monitor:
cross, T, X, chevron, circle, square or dot, with sliders for the numbers, colour, size, thickness, gap, centre dot, outline and
a position offset. A show/hide hotkey can be set under Keybinds.

Clicks pass through it. It reads nothing from the game.

- Linux: an X11 window, through XWayland on a Wayland desktop. A native Wayland
  app in fullscreen may cover it.
- Windows: a transparent always-on-top window. Not yet tried on Windows.
- macOS: not supported.
- Exclusive-fullscreen games can hide any overlay; use borderless or windowed.
- Some games forbid crosshair overlays. Check their rules.

---

## File layout after build

```
tasklight/
  main.py              ← entry point
  config.py
  settings.py
  state.py
  recorder.py
  player.py
  humanizer.py
  duplicator.py
  fps.py
  network.py
  sysmon.py
  presets.py
  hotkeys.py
  mouse_accel.py
  mouse_accel_input.py
  crosshair.py
  crosshair_overlay.py
  macro_builder.py
  macro_builder_ui.py
  tasklight.spec            ← Linux/Mac PyInstaller spec
  tasklight_windows.spec    ← Windows PyInstaller spec
  .github/workflows/build.yml  ← GitHub Actions CI/CD
  BUILD_README.md
  requirements.txt          ← pinned pip deps
  setup_venv.sh              ← run this first

After first run (next to the exe or AppImage):
  settings.json        ← all your settings, auto-saved
  presets/             ← saved macro recordings
```

## pip install (all deps)

Covered by `./setup_venv.sh` above — see "Quick start" at the top of this file.

---

## Linux permissions: hotkeys on Wayland (and injection generally)

TaskLight listens for global hotkeys and injects keyboard input at the
kernel level via `evdev`/`uinput` (see `hotkeys.py` / `injector.py`). This
is what makes hotkeys and playback work the same way under X11, under
Wayland (any compositor), and inside games — but it means your user needs
permission to read `/dev/input/event*` and write to `/dev/uinput`.

If hotkeys don't fire, or TaskLight's Keybinds section shows
"backend: pynput/X11" with an orange permission warning, add yourself to
the `input` group and log out/in (a reboot also works):

```bash
sudo usermod -aG input $USER
# Fedora/most distros also need a udev rule for /dev/uinput write access:
echo 'KERNEL=="uinput", GROUP="input", MODE="0660"' | sudo tee /etc/udev/rules.d/99-tasklight-uinput.rules
sudo udevadm control --reload-rules && sudo udevadm trigger
```

Then fully log out and back in (group membership only applies to new
login sessions). Without this, TaskLight automatically falls back to a
pynput/X11-based hotkey listener, which works fine on X11 but will miss
hotkeys pressed while a native Wayland window (not running under XWayland)
has focus — this is a Wayland/GNOME limitation, not a TaskLight bug; see
`GlobalListener` in `hotkeys.py` for details.
