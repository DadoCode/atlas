#!/bin/bash
# Atlas for Mac — local source installer. Updates remain available in-app.
# Installs code only; never deletes or uploads the data in ~/.atlas.
set -euo pipefail
umask 077

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VERSION="$(tr -d '\\r\\n ' < "$ROOT/VERSION")"
if [[ ! "$VERSION" =~ ^[0-9]+\\.[0-9]+\\.[0-9]+$ ]]; then
  echo 'Invalid Atlas VERSION; refusing installation.'
  exit 1
fi
IFS='.' read -r MAJOR MINOR PATCH <<< "$VERSION"
BUILD_NUMBER="$((10#$MAJOR * 1000000 + 10#$MINOR * 1000 + 10#$PATCH))"
if [[ "$(uname -s)" != "Darwin" ]]; then
  echo 'This installer works on macOS only.'
  exit 1
fi
if ! /usr/bin/xcrun --find swiftc >/dev/null 2>&1; then
  echo "Apple Command Line Tools are required. Run: xcode-select --install"
  exit 1
fi
PYTHON="$(command -v python3 || true)"
if [[ -z "$PYTHON" || ! -x "$PYTHON" ]]; then
  for CANDIDATE in /opt/homebrew/bin/python3 /usr/local/bin/python3 /usr/bin/python3; do
    if [[ -x "$CANDIDATE" ]]; then PYTHON="$CANDIDATE"; break; fi
  done
fi
if [[ -z "$PYTHON" || ! -x "$PYTHON" ]] || ! "$PYTHON" -c 'import sqlite3, http.server' >/dev/null 2>&1; then
  echo 'Python 3 with SQLite is required. Atlas will not be modified.'
  exit 1
fi

APP_DIR="$HOME/Applications"
APP="$APP_DIR/Atlas.app"
if /usr/bin/pgrep -f "$APP/Contents/MacOS/Atlas" >/dev/null 2>&1; then
  echo 'Quit Atlas completely (Cmd+Q), then run this installer again.'
  exit 1
fi
DATA="$HOME/.atlas"
mkdir -p "$DATA"
chmod 700 "$DATA"

BUILD="$(/usr/bin/mktemp -d "${TMPDIR:-/tmp/}atlas-install.XXXXXXXX")"
trap 'rm -rf "$BUILD"' EXIT
mkdir -p "$BUILD/Atlas.app/Contents/MacOS" "$BUILD/Atlas.app/Contents/Resources"
cat > "$BUILD/Atlas.app/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>Atlas</string>
  <key>CFBundleDisplayName</key><string>Atlas</string>
  <key>CFBundleExecutable</key><string>Atlas</string>
  <key>CFBundleIdentifier</key><string>com.dadocode.atlas.local</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>ATLAS_VERSION</string>
  <key>CFBundleVersion</key><string>ATLAS_BUILD</string>
  <key>LSMinimumSystemVersion</key><string>12.0</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>CFBundleIconFile</key><string>Atlas.icns</string>
  <key>NSAppTransportSecurity</key><dict><key>NSAllowsLocalNetworking</key><true/></dict>
</dict></plist>
PLIST
/usr/bin/sed -i '' -e "s/ATLAS_VERSION/$VERSION/g" -e "s/ATLAS_BUILD/$BUILD_NUMBER/g" "$BUILD/Atlas.app/Contents/Info.plist"

cp "$ROOT/Resources/Atlas.html" "$ROOT/Resources/start.py" \
   "$ROOT/Resources/Atlas.icns" "$ROOT/Resources/apply-update.sh" \
   "$ROOT/Resources/apply-prebuilt-update.sh" \
   "$BUILD/Atlas.app/Contents/Resources/"
printf '%s\n' "$PYTHON" > "$BUILD/Atlas.app/Contents/Resources/python-path.txt"
chmod 700 "$BUILD/Atlas.app/Contents/Resources/apply-update.sh" "$BUILD/Atlas.app/Contents/Resources/apply-prebuilt-update.sh"

echo "Building Atlas $VERSION from local source…"
/usr/bin/nice -n 15 /usr/bin/xcrun swiftc -Onone "$ROOT/Sources/Atlas.swift" -framework Cocoa -framework WebKit \
  -o "$BUILD/Atlas.app/Contents/MacOS/Atlas"
chmod 755 "$BUILD/Atlas.app/Contents/MacOS/Atlas"
/usr/bin/codesign --force --deep --sign - "$BUILD/Atlas.app"
/usr/bin/codesign --verify --deep --strict "$BUILD/Atlas.app"

mkdir -p "$APP_DIR"
if [[ -d "$APP" ]]; then
  PREVIOUS="$APP_DIR/Atlas-previous-$(date +%Y%m%d-%H%M%S).app"
  mv "$APP" "$PREVIOUS"
  echo "Kept previous Atlas app at: $PREVIOUS"
fi
if ! mv "$BUILD/Atlas.app" "$APP"; then
  if [[ -n "${PREVIOUS:-}" && -d "$PREVIOUS" ]]; then mv "$PREVIOUS" "$APP"; fi
  echo 'Upgrade failed; the previous app was restored.'
  exit 1
fi

echo "Atlas $VERSION installed. Your personal database was not modified."
echo "Your private data remains: $DATA"
echo 'Future public software releases: Atlas > Check for Updates…'
if [[ "${ATLAS_NO_LAUNCH:-}" != "1" ]]; then /usr/bin/open "$APP"; fi