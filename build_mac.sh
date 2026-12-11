#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
if [[ "$(uname -s)" != Darwin ]]; then echo 'Esegui su macOS'; exit 1; fi
PYTHON=.venv/bin/python
if [[ ! -x "$PYTHON" ]]; then echo 'Crea prima .venv in PyCharm'; exit 1; fi
ICON_PNG="assets/YTD.png"
ICON_ICNS="assets/YTD.icns"
ICONSET_DIR="assets/YTD.iconset"
rm -rf "$ICONSET_DIR"
mkdir -p "$ICONSET_DIR"
for size in 16 32 128 256 512; do
  /usr/bin/sips -z $size $size "$ICON_PNG" --out "$ICONSET_DIR/icon_${size}x${size}.png" >/dev/null
  double=$((size*2))
  /usr/bin/sips -z $double $double "$ICON_PNG" --out "$ICONSET_DIR/icon_${size}x${size}@2x.png" >/dev/null
done
/usr/bin/iconutil -c icns "$ICONSET_DIR" -o "$ICON_ICNS"
rm -rf "$ICONSET_DIR"
"$PYTHON" -m pip install 'pyinstaller>=6,<7'
"$PYTHON" -m PyInstaller --noconfirm --clean --windowed --name "Social Downloader" --icon assets/YTD.icns --add-data assets/YTD.png:assets --osx-bundle-identifier local.ytd.app --collect-all yt_dlp --collect-all yt_dlp_ejs --collect-all curl_cffi --copy-metadata curl-cffi --copy-metadata yt-dlp --copy-metadata yt-dlp-ejs main.py
if [[ "${YTD_NO_OPEN:-0}" != 1 ]]; then /usr/bin/open dist; fi
