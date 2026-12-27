#!/usr/bin/env bash
# TaskLight · build_packages.sh
# Original work by somore100 · https://github.com/somore100/tasklight
# Copyright (c) 2026 somore100 · SPDX-License-Identifier: LicenseRef-TaskLight-1.0

# Build Linux packages from one PyInstaller binary.
#   ./build_packages.sh                 # deb + rpm + tar.gz
#   ./build_packages.sh deb             # just one (deb | rpm | tar)
# Output: dist/packages/
# Needs: dpkg-deb for deb, rpmbuild for rpm
#   Fedora:        sudo dnf install dpkg rpm-build
#   Ubuntu/Debian: sudo apt install dpkg-dev rpm
# Set TASKLIGHT_BIN to package an already-built binary (skips PyInstaller).
# AppImage is built separately by build_appimage.sh.
set -euo pipefail
cd "$(dirname "$0")"

formats=("$@"); [ ${#formats[@]} -eq 0 ] && formats=(deb rpm tar)
for f in "${formats[@]}"; do
    case "$f" in deb|rpm|tar) ;; *) echo "unknown format: $f" >&2; exit 2 ;; esac
done

version=$(sed -n 's/^APP_VERSION *= *"\([^"]*\)".*/\1/p' version.py)
[ -n "$version" ] || { echo "can't read APP_VERSION from version.py" >&2; exit 1; }
pkgver=${version//-/\~}          # 1.0.0-beta → 1.0.0~beta (sorts before 1.0.0)
arch=$(uname -m)
case "$arch" in x86_64) debarch=amd64 ;; aarch64) debarch=arm64 ;; *) debarch=$arch ;; esac

# the binary needs at least the glibc it was built with: say so in the deb
glibc=$(getconf GNU_LIBC_VERSION | awk '{print $2}')

bin=${TASKLIGHT_BIN:-}
if [ -z "$bin" ]; then
    pyinstaller tasklight.spec --clean --noconfirm
    bin=dist/tasklight
fi
[ -f "$bin" ] || { echo "binary not found: $bin" >&2; exit 1; }

out=${OUT:-$PWD/dist/packages}
mkdir -p "$out"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

# common filesystem tree
root=$work/root
install -Dm755 "$bin"     "$root/opt/tasklight/tasklight"
install -Dm644 license    "$root/opt/tasklight/license"
install -Dm644 logo.png   "$root/usr/share/icons/hicolor/256x256/apps/tasklight.png"
mkdir -p "$root/usr/bin" "$root/usr/share/applications"
ln -s /opt/tasklight/tasklight "$root/usr/bin/tasklight"
cat > "$root/usr/share/applications/tasklight.desktop" <<'DESKTOP'
[Desktop Entry]
Name=TaskLight
Comment=Macro recorder and system tools
Exec=tasklight
Icon=tasklight
Type=Application
Categories=Utility;
DESKTOP
chmod 644 "$root/usr/share/applications/tasklight.desktop"

for f in "${formats[@]}"; do
  case "$f" in
    deb)
      d=$work/deb; cp -a "$root" "$d"; mkdir -p "$d/DEBIAN"
      cat > "$d/DEBIAN/control" <<CONTROL
Package: tasklight
Version: $pkgver
Architecture: $debarch
Depends: libc6 (>= ${glibc})
Maintainer: somore100 <support.somore100@gmail.com>
Recommends: iproute2, pkexec | policykit-1
Section: utils
Priority: optional
Description: Macro recorder and system tools
 Records and replays keyboard and mouse input, with network and system tools.
CONTROL
      chmod 755 "$d" "$d/DEBIAN"
      dpkg-deb --root-owner-group --build "$d" "$out/tasklight_${pkgver}_${debarch}.deb" ;;
    rpm)
      # prebuilt binary: no stripping (breaks PyInstaller) and no auto-deps
      cat > "$work/tasklight.spec" <<SPEC
%global debug_package %{nil}
%global __strip /bin/true
%global __os_install_post %{nil}
%global _build_id_links none
Name:       tasklight
Version:    $pkgver
Release:    1
Summary:    Macro recorder and system tools
License:    LicenseRef-TaskLight-Source-Available
AutoReqProv: no
Recommends: iproute, polkit

%description
Records and replays keyboard and mouse input, with network and system tools.

%install
cp -a $root/. %{buildroot}/

%files
/opt/tasklight
/usr/bin/tasklight
/usr/share/applications/tasklight.desktop
/usr/share/icons/hicolor/256x256/apps/tasklight.png
SPEC
      rpmbuild -bb "$work/tasklight.spec" \
          --define "_topdir $work/rpmbuild" --define "_rpmdir $out" \
          --define "_rpmfilename tasklight-$pkgver-1.$arch.rpm" ;;
    tar)
      t=$work/tar/tasklight-$pkgver; mkdir -p "$t"
      cp "$bin" "$t/tasklight"; cp license logo.png README.md "$t/"
      tar -C "$work/tar" -czf "$out/tasklight-$pkgver-linux-$arch.tar.gz" "tasklight-$pkgver" ;;
  esac
done
echo "Done → $out"
ls -1 "$out"
