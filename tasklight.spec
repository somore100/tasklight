# TaskLight · tasklight.spec
# Original work by somore100 · https://github.com/somore100/tasklight
# Copyright (c) 2026 somore100 · SPDX-License-Identifier: LicenseRef-TaskLight-1.0

# tasklight.spec — PyInstaller spec (Linux / Mac)
# Usage: pyinstaller tasklight.spec --clean --noconfirm

block_cipher = None

import os, time   # build stamp shown in the app (see version.py)
with open(os.path.join(SPECPATH, 'build_info.py'), 'w') as f:
    f.write('BUILD = "%s"\n' % time.strftime('%Y-%m-%d %H:%M'))

a = Analysis(
    ['main.py'],
    pathex=['.'],
    binaries=[],
    datas=[],
    hiddenimports=[
        'pynput.keyboard._xorg',
        'pynput.mouse._xorg',
        'pynput._util.xorg',
        'pynput._util.xorg_keysyms',
        'Xlib', 'Xlib.display', 'Xlib.protocol', 'Xlib.ext.shape', 'Xlib.ext.randr',
        'Xlib.ext', 'Xlib.keysymdef',
        'pyautogui', 'tkinter', 'tkinter.ttk',
        'tkinter.filedialog', 'tkinter.messagebox',
        'psutil', 'PIL', 'PIL.ImageGrab',
        'mss', 'evdev', 'session_switch',
        'backports', 'backports.tarfile',
    ],
    hookspath=[],
    runtime_hooks=[],
    excludes=['pkg_resources', 'setuptools', 'jaraco', '_distutils_hack'],
    cipher=block_cipher,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz, a.scripts, a.binaries, a.zipfiles, a.datas, [],
    name='tasklight',
    debug=False, strip=False, upx=True,
    console=False,
    icon='logo.png',
    runtime_tmpdir=None,
)
