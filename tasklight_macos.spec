# TaskLight · tasklight_macos.spec
# Original work by somore100 · https://github.com/somore100/tasklight
# Copyright (c) 2026 somore100 · SPDX-License-Identifier: LicenseRef-TaskLight-1.0

# tasklight_macos.spec — PyInstaller spec for macOS
# Run on macOS: pyinstaller tasklight_macos.spec --clean --noconfirm

block_cipher = None

import os, time   # build stamp shown in the app (see version.py)
with open(os.path.join(SPECPATH, 'build_info.py'), 'w') as f:
    f.write('BUILD = "%s"\n' % time.strftime('%Y-%m-%d %H:%M'))

a = Analysis(
    ['main.py'],
    pathex=['.'],
    binaries=[],
    datas=[('logo.png', '.')],
    hiddenimports=[
        'pynput.keyboard._darwin',
        'pynput.mouse._darwin',
        'pyautogui',
        'tkinter', 'tkinter.ttk',
        'tkinter.filedialog', 'tkinter.messagebox',
        'psutil', 'PIL', 'PIL.ImageGrab',
        'backports', 'backports.tarfile',
        'mss', 'session_switch',
    ],
    hookspath=[],
    runtime_hooks=[],
    excludes=['Xlib', 'pynput._util.xorg', 'evdev', 'pkg_resources', 'setuptools', 'jaraco', '_distutils_hack'],
    cipher=block_cipher,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name='TaskLight',
    debug=False, strip=False, upx=True, console=False,
)

coll = COLLECT(
    exe, a.binaries, a.zipfiles, a.datas,
    strip=False, upx=True,
    name='TaskLight',
)

app = BUNDLE(
    coll,
    name='TaskLight.app',
    icon='logo.png',
    bundle_identifier='com.tasklight.app',
    info_plist={
        'CFBundleShortVersionString': '1.0.0',
        'CFBundleName': 'TaskLight',
        'NSHighResolutionCapable': True,
        'LSUIElement': False,
    },
)
