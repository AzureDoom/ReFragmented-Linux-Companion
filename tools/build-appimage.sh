#!/usr/bin/env bash
# Build ReFragmented-Companion-<version>-x86_64.AppImage from this folder.
#
# The AppImage carries its own Python 3.12 with Tk (python-build-standalone) and python-xlib, so it
# runs on systems without python3-tk or python-xlib. The Wayland worker still uses the system's
# /usr/bin/python3 with python3-evdev, as before. Every download is checked against a pinned SHA-256.
#
# Usage: tools/build-appimage.sh [output-folder]
# Needs curl, tar, sha256sum, desktop-file-validate (desktop-file-utils) and about 150 MB free.
set -euo pipefail

HERE=$(cd "$(dirname "$0")/.." && pwd)
OUT=${1:-$HERE/dist}
VERSION=$(sed -n 's/^VERSION = "\(.*\)"/\1/p' "$HERE/refragmented-linux.py")
PY_TAG=20251014
PY_FILE=cpython-3.12.12+$PY_TAG-x86_64-unknown-linux-gnu-install_only_stripped.tar.gz
PY_URL=https://github.com/astral-sh/python-build-standalone/releases/download/$PY_TAG/$PY_FILE
PY_SHA256=c74addcd1b033a6e4d60ead3ab47fcc995569027e01d3061c4a934f363c4a0cf
TOOL_URL=https://github.com/AppImage/appimagetool/releases/download/1.9.0/appimagetool-x86_64.AppImage
TOOL_SHA256=46fdd785094c7f6e545b61afcfb0f3d98d8eab243f644b4b17698c01d06083d1
RUNTIME_URL=https://github.com/AppImage/type2-runtime/releases/download/continuous/runtime-x86_64
RUNTIME_SHA256=617aa77314d57c8b8e4fae9c3f0b35af7b30d5529cb69e98f64f92510ed98a46
WORK=$(mktemp -d)
trap 'rm -rf -- "$WORK"' EXIT

fetch() {  # fetch URL FILE SHA256
    curl -fsSL --proto '=https' --retry 3 -o "$2" "$1"
    if [ -n "$3" ] && ! echo "$3  $2" | sha256sum -c --quiet -; then
        echo "error: $(basename "$2") doesn't match its pinned SHA-256" >&2; exit 1
    fi
}

for tool in curl tar sha256sum desktop-file-validate; do
    command -v "$tool" >/dev/null || { echo "error: $tool is needed (desktop-file-validate is in desktop-file-utils)" >&2; exit 1; }
done

echo "Building ReFragmented Companion $VERSION AppImage..."
APPDIR=$WORK/AppDir
mkdir -p "$APPDIR/usr/share/refragmented"
fetch "$PY_URL" "$WORK/python.tar.gz" "$PY_SHA256"
tar -xzf "$WORK/python.tar.gz" -C "$APPDIR/usr"          # -> usr/python
"$APPDIR/usr/python/bin/python3" -I -m pip install --quiet --disable-pip-version-check --root-user-action=ignore --no-cache-dir --require-hashes --only-binary :all: \
    --no-deps --target "$APPDIR/usr/python/lib/python3.12/site-packages" -r /dev/stdin <<'REQ'
python-xlib==0.33 --hash=sha256:c3534038d42e0df2f1392a1b30a15a4ff5fdc2b86cfa94f072bf11b10a164398
six==1.17.0 --hash=sha256:4721f391ed90541fddacab5acf947aa0d3dc7d27b2e1e8eda2be8970586c3274
REQ
rm -rf "$APPDIR/usr/python/lib/python3.12/test" "$APPDIR/usr/python/lib/python3.12/idlelib" \
       "$APPDIR/usr/python/lib/python3.12/ensurepip"
for f in refragmented-linux.py refragmented-gui.py wayland-worker.sh README.md CHANGELOG.md refragmented.png; do
    install -m 0644 "$HERE/$f" "$APPDIR/usr/share/refragmented/$f"
done
cp "$HERE/refragmented.png" "$APPDIR/refragmented.png"
cat > "$APPDIR/refragmented.desktop" <<'DESKTOP'
[Desktop Entry]
Type=Application
Name=ReFragmented Companion
Comment=Mouse and keyboard controls, settings and setup for .hack//Re-Fragment on Linux
Exec=refragmented --gui
Icon=refragmented
Terminal=false
Categories=Game;
DESKTOP
cat > "$APPDIR/AppRun" <<'APPRUN'
#!/bin/sh
# No options, or --gui: the settings window. --cli, or any other options: the companion's command line
# (--cli with nothing after it starts the game, like python3 refragmented-linux.py).
HERE=$(dirname "$(readlink -f "$0")")
export APPDIR="${APPDIR:-$HERE}"
PY="$HERE/usr/python/bin/python3"
SHARE="$HERE/usr/share/refragmented"
# A launcher wrapper from 4.23 starts the AppImage with no options and REFRAGMENTED_LOG_ONLY set when no
# terminal is used: that means the game, not the window.
if [ "$#" -eq 0 ] && [ -n "${REFRAGMENTED_LOG_ONLY:-}" ]; then
    set -- --cli
fi
if [ "$#" -eq 0 ] || [ "$1" = "--gui" ]; then
    [ "$#" -gt 0 ] && shift
    # The window looks best with the system's Tk (it draws with your desktop fonts). Use the system
    # Python 3.10+ when it has tkinter; otherwise the bundled one, which uses plain X fonts.
    GUI_PY="$PY"
    for sys_py in /usr/bin/python3 /usr/local/bin/python3; do
        if [ -x "$sys_py" ] && "$sys_py" -I -c 'import sys, tkinter; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then
            GUI_PY="$sys_py"; break
        fi
    done
    [ -n "${REFRAGMENTED_BUNDLED_TK:-}" ] && GUI_PY="$PY"
    exec "$GUI_PY" -I "$SHARE/refragmented-gui.py" --companion "$SHARE/refragmented-linux.py" "$@"
fi
[ "$1" = "--cli" ] && shift
exec "$PY" -I "$SHARE/refragmented-linux.py" "$@"
APPRUN
chmod 0755 "$APPDIR/AppRun"
fetch "$TOOL_URL" "$WORK/appimagetool" "$TOOL_SHA256"
fetch "$RUNTIME_URL" "$WORK/runtime" "$RUNTIME_SHA256"
chmod +x "$WORK/appimagetool"
mkdir -p "$OUT"
NAME="ReFragmented-Companion-$VERSION-x86_64.AppImage"
ARCH=x86_64 "$WORK/appimagetool" --appimage-extract-and-run --no-appstream --runtime-file "$WORK/runtime" \
    "$APPDIR" "$OUT/$NAME" >/dev/null
( cd "$OUT" && sha256sum "$NAME" > "$NAME.sha256" )
echo "Built $OUT/$NAME"
cat "$OUT/$NAME.sha256"
