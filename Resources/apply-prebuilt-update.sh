#!/bin/bash
# Atlas's lightweight installer for signed, prebuilt Atlas.app releases.
# The native app verifies Ed25519 + SHA-256 BEFORE invoking this script.
# Workspace data in ~/.atlas is never read, modified, moved, or uploaded.
set -euo pipefail
umask 077

ZIP="$1"
VERSION="$2"
OLD_PID="$3"
APP="$4"
DATA_DIR="$HOME/.atlas"
LOG_DIR="$DATA_DIR/updates"
mkdir -p "$LOG_DIR"
chmod 700 "$DATA_DIR" "$LOG_DIR"
exec >> "$LOG_DIR/last-update.log" 2>&1
STATUS_FILE="$LOG_DIR/last-update-status.txt"
STAGE="starting"
TEMP_ROOT=""
PREVIOUS=""

status() {
  STAGE="$1"
  printf '%s - Atlas %s - %s\n' "$(date -u '+%Y-%m-%d %H:%M UTC')" "$VERSION" "$STAGE" > "$STATUS_FILE.tmp"
  /bin/mv -f "$STATUS_FILE.tmp" "$STATUS_FILE"
  echo "Stage: $STAGE"
}
notification() {
  /usr/bin/osascript -e "display notification \"$1\" with title \"Atlas Updater\"" >/dev/null 2>&1 || true
}
on_exit() {
  local code="$1"
  if [[ -n "$TEMP_ROOT" ]]; then /bin/rm -rf "$TEMP_ROOT"; fi
  if [[ "$code" -ne 0 ]]; then
    if [[ ! -d "$APP" && -n "$PREVIOUS" && -d "$PREVIOUS" ]]; then
      /bin/mv "$PREVIOUS" "$APP" || true
    fi
    status "failed at $STAGE (error $code); previous app retained"
    notification "Atlas could not finish updating. Your previous app is safe."
    if [[ -d "$APP" ]]; then /usr/bin/open "$APP" >/dev/null 2>&1 || true; fi
  fi
}
trap 'result=$?; on_exit "$result"' EXIT
status "checking package"

if [[ ! -f "$ZIP" || ! "$VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ || ! "$OLD_PID" =~ ^[0-9]+$ ]]; then
  echo "Invalid parameters"; exit 2
fi
if [[ "$APP" != "$HOME/Applications/Atlas.app" || ! -f "$APP/Contents/MacOS/Atlas" ]]; then
  echo "Unexpected Atlas location"; exit 2
fi
# Keep the user’s current app if the process does not terminate normally.
status "closing Atlas"
for ((i=0;i<120;i++)); do
  if ! /bin/kill -0 "$OLD_PID" >/dev/null 2>&1; then break; fi
  /bin/sleep 0.25
done
if /bin/kill -0 "$OLD_PID" >/dev/null 2>&1; then
  echo "Old Atlas is still running"; exit 3
fi

status "unpacking verified app"
TEMP_ROOT="$(/usr/bin/mktemp -d "${TMPDIR:-/tmp/}atlas-prebuilt.XXXXXXXX")"
# Validate every path before extracting. Archive must contain only Atlas.app.
if ! /usr/bin/unzip -Z -1 "$ZIP" | /usr/bin/awk '
  BEGIN {valid=1; count=0}
  /^Atlas\.app\// {
    if (index($0,"..") || index($0,"//") || index($0,"\\") || length($0)>400) valid=0
    if ($0=="Atlas.app/Contents/MacOS/Atlas") count++
    next
  }
  {valid=0}
  END { if (!valid || count!=1) exit 1 }
'; then
  echo "Untrusted archive path"; exit 4
fi
mkdir -p "$TEMP_ROOT/unpacked"
/usr/bin/ditto -x -k "$ZIP" "$TEMP_ROOT/unpacked"
NEW="$TEMP_ROOT/unpacked/Atlas.app"
if [[ ! -f "$NEW/Contents/MacOS/Atlas" || ! -f "$NEW/Contents/Info.plist" ||
      ! -f "$NEW/Contents/Resources/start.py" || ! -f "$NEW/Contents/Resources/Atlas.html" ||
      ! -f "$NEW/Contents/Resources/apply-prebuilt-update.sh" ]]; then
  echo "Incomplete Atlas app"; exit 4
fi
if /usr/bin/find "$NEW" -type l -print | /usr/bin/grep -q .; then
  echo "Archive contains symlinks"; exit 4
fi
ACTUAL_VERSION="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' "$NEW/Contents/Info.plist")"
if [[ "$ACTUAL_VERSION" != "$VERSION" ]]; then
  echo "Version mismatch"; exit 4
fi

status "verifying package"
# Preserve the interpreter path selected on this Mac, not the CI build host.
PYTHON_FILE="$APP/Contents/Resources/python-path.txt"
if [[ -f "$PYTHON_FILE" && ! -L "$PYTHON_FILE" ]]; then
  /bin/cp "$PYTHON_FILE" "$NEW/Contents/Resources/python-path.txt"
fi
/usr/bin/codesign --force --deep --sign - "$NEW"
/usr/bin/codesign --verify --deep --strict "$NEW"

status "replacing app"
PARENT="$(dirname "$APP")"
PREVIOUS="$PARENT/Atlas-previous-$(date +%Y%m%d-%H%M%S).app"
/bin/mv "$APP" "$PREVIOUS"
/bin/mv "$NEW" "$APP"
printf '%s\n' "$VERSION" > "$LOG_DIR/installed-version.txt"
status "reopening Atlas"
if /usr/bin/open "$APP"; then
  status "complete"
  notification "Atlas $VERSION installed successfully."
else
  status "installed, but please open Atlas from Applications"
  notification "Atlas is installed. Open it from Applications."
fi
