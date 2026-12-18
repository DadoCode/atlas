#!/bin/bash
# Bundled Atlas helper. Invoked by the installed Mac app after it has downloaded
# an update from GitHub and verified the archive's SHA-256 digest.
# This helper NEVER reads or moves ~/.atlas/atlas.sqlite3 or workspace.json.
set -euo pipefail
umask 077

ZIP="${1:-}"
VERSION="${2:-}"
OLD_PID="${3:-}"
APP="${4:-}"
DATA_DIR="$HOME/.atlas"
LOG_DIR="$DATA_DIR/updates"
mkdir -p "$LOG_DIR"
chmod 700 "$DATA_DIR" "$LOG_DIR"
exec >> "$LOG_DIR/last-update.log" 2>&1
printf '\n=== Atlas update %s at %s ===\n' "$VERSION" "$(date -u '+%Y-%m-%dT%H:%M:%SZ')"

if [[ ! -f "$ZIP" || ! "$VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ || ! "$OLD_PID" =~ ^[0-9]+$ ]]; then
  echo 'Invalid update parameters'; exit 2
fi
if [[ "$APP" != "$HOME/Applications/Atlas.app" || ! -d "$APP/Contents/MacOS" ]]; then
  echo 'Unexpected application installation location'; exit 2
fi
if ! /usr/bin/xcrun --find swiftc >/dev/null 2>&1; then
  echo 'Apple Swift compiler not found. Install Command Line Tools.'; exit 2
fi

# Wait until Atlas has closed before replacing its bundle. The old version remains
# installed if any build/verification step fails.
for ((i=0;i<120;i++)); do
  if ! /bin/kill -0 "$OLD_PID" >/dev/null 2>&1; then break; fi
  /bin/sleep 0.25
done
if /bin/kill -0 "$OLD_PID" >/dev/null 2>&1; then
  echo 'Atlas did not quit; update aborted'; exit 3
fi

ROOT="$(/usr/bin/mktemp -d "${TMPDIR:-/tmp/}atlas-apply.XXXXXXXX")"
cleanup() { rm -rf "$ROOT"; }
trap cleanup EXIT
mkdir -p "$ROOT/unpacked" "$ROOT/build"

# Reject archive paths outside the four expected application source/resources.
# The archive contents are checked before extraction as an extra safeguard.
if ! /usr/bin/unzip -Z -1 "$ZIP" | /usr/bin/awk '
  BEGIN { valid=1; count=0 }
  /^Sources\/Atlas\.swift$/ { count++; next }
  /^Resources\/Atlas\.html$/ { count++; next }
  /^Resources\/start\.py$/ { count++; next }
  /^Resources\/Atlas\.icns$/ { count++; next }
  { valid=0 }
  END { if (!valid || count != 4) exit 1 }
'; then
  echo 'Unexpected update archive contents'; exit 4
fi
/usr/bin/ditto -x -k "$ZIP" "$ROOT/unpacked"
for FILE in Sources/Atlas.swift Resources/Atlas.html Resources/start.py Resources/Atlas.icns; do
  [[ -f "$ROOT/unpacked/$FILE" && ! -L "$ROOT/unpacked/$FILE" ]] || { echo "Missing file: $FILE"; exit 4; }
done

# Build the downloaded code locally, rather than replacing the running app with
# an unsigned binary from the internet. No downloaded shell scripts are executed.
/usr/bin/ditto "$APP" "$ROOT/build/Atlas.app"
/bin/cp "$ROOT/unpacked/Resources/Atlas.html" "$ROOT/build/Atlas.app/Contents/Resources/Atlas.html"
/bin/cp "$ROOT/unpacked/Resources/start.py" "$ROOT/build/Atlas.app/Contents/Resources/start.py"
/bin/cp "$ROOT/unpacked/Resources/Atlas.icns" "$ROOT/build/Atlas.app/Contents/Resources/Atlas.icns"
/usr/bin/xcrun swiftc -O "$ROOT/unpacked/Sources/Atlas.swift" -framework Cocoa -framework WebKit \
  -o "$ROOT/build/Atlas.app/Contents/MacOS/Atlas"
/bin/chmod 755 "$ROOT/build/Atlas.app/Contents/MacOS/Atlas"
/usr/libexec/PlistBuddy -c "Set :CFBundleShortVersionString $VERSION" "$ROOT/build/Atlas.app/Contents/Info.plist"
IFS='.' read -r MAJOR MINOR PATCH <<< "$VERSION"
BUILD_NUMBER="$((10#$MAJOR * 1000000 + 10#$MINOR * 1000 + 10#$PATCH))"
/usr/libexec/PlistBuddy -c "Set :CFBundleVersion $BUILD_NUMBER" "$ROOT/build/Atlas.app/Contents/Info.plist"
/usr/bin/codesign --force --deep --sign - "$ROOT/build/Atlas.app"
/usr/bin/codesign --verify --deep --strict "$ROOT/build/Atlas.app"

# Only swap the app once every check has passed. Keep the previous app for rollback.
PARENT="$(dirname "$APP")"
PREVIOUS="$PARENT/Atlas-previous-$(date +%Y%m%d-%H%M%S).app"
if ! /bin/mv "$APP" "$PREVIOUS"; then echo 'Could not back up the existing app'; exit 5; fi
if /bin/mv "$ROOT/build/Atlas.app" "$APP"; then
  echo "Installed Atlas $VERSION"
  printf '%s\n' "$VERSION" > "$LOG_DIR/installed-version.txt"
  /usr/bin/open "$APP" || echo 'Atlas installed but could not launch automatically'
else
  echo 'Replacement failed; restoring previous app'
  /bin/mv "$PREVIOUS" "$APP"
  exit 6
fi