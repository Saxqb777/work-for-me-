#!/bin/sh
# Prove on a real Mac that an update keeps the permissions the user gave.
#
# macOS remembers a permission together with what the app must look like to use
# it: the app's "designated requirement". For an ad-hoc signature that is the
# hash of that very build, so every update lost Accessibility, Screen Recording
# and Microphone. WorkForMe.app is signed with a requirement that names the app
# instead (dmg_brain.py requirement). This check makes a throwaway app, signs
# two different builds of it the same way, lets macOS write down the permission
# for the first one, and asks both builds whether they have it. A third and
# fourth build with the plain signature show that the check can tell.
#
# It edits the list of permissions of the Mac it runs on, so it runs only on
# GitHub's throwaway Macs, never on yours.
set -eu
[ "${GITHUB_ACTIONS:-}" = true ] || { echo "skipped: only for GitHub's throwaway Macs"; exit 0; }
ROOT="$(cd "$(dirname "$0")/.." && pwd -P)"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
SYSTEM_DB="/Library/Application Support/com.apple.TCC/TCC.db"

cat > "$WORK/main.swift" <<'SWIFT'
import AVFoundation
import ApplicationServices
import CoreGraphics
import Foundation

// VERSION makes each build a different program.
let args = CommandLine.arguments
if args.contains("ask") {
    let prompt = kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String
    _ = AXIsProcessTrustedWithOptions([prompt: true] as CFDictionary)
}
let mic = AVCaptureDevice.authorizationStatus(for: .audio) == .authorized
let out = "VERSION accessibility=\(AXIsProcessTrusted()) screen=\(CGPreflightScreenCaptureAccess()) microphone=\(mic)\n"
try! out.write(toFile: args[1], atomically: true, encoding: .utf8)
SWIFT

# build ID NAME kept|plain -> $WORK/NAME/Check.app
build() {
  app="$WORK/$2/Check.app"
  mkdir -p "$app/Contents/MacOS"
  sed "s/VERSION/$2/" "$WORK/main.swift" > "$WORK/$2/main.swift"
  swiftc -O "$WORK/$2/main.swift" -o "$app/Contents/MacOS/Check"
  cat > "$app/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleIdentifier</key><string>$1</string>
<key>CFBundleExecutable</key><string>Check</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>LSUIElement</key><true/>
<key>NSMicrophoneUsageDescription</key><string>check</string>
</dict></plist>
PLIST
  if [ "$3" = kept ]; then
    codesign --force --options runtime --entitlements "$ROOT/app/Resources/WorkForMe.entitlements" \
      --requirements "$(python3 "$ROOT/scripts/dmg_brain.py" requirement --id "$1")" --sign - "$app"
  else
    codesign --force --options runtime --entitlements "$ROOT/app/Resources/WorkForMe.entitlements" --sign - "$app"
  fi
  codesign --verify --strict "$app"
  echo "   $2: $(codesign -dr- "$app" 2>/dev/null)"
}

# Every build is started from the same place, as an update replaces the app.
ask() {
  rm -rf "$WORK/Applications"
  mkdir -p "$WORK/Applications"
  ditto "$WORK/$1/Check.app" "$WORK/Applications/Check.app"
  rm -f "$WORK/out"
  shift
  open -n -W "$WORK/Applications/Check.app" --args "$WORK/out" "$@"
  cat "$WORK/out"
}

db() { sudo sqlite3 "$SYSTEM_DB" "$1"; }

# allow ID: macOS wrote the app down when it asked (off); switch it on, as
# System Settings does, and give the other two permissions to the same app.
allow() {
  csreq="$(db "select hex(csreq) from access where service='kTCCServiceAccessibility' and client='$1';")"
  [ -n "$csreq" ] || { echo "FAIL: macOS did not write down $1 when it asked"; db ".schema access"; exit 1; }
  printf '%s' "$csreq" | xxd -r -p > "$WORK/csreq"
  echo "   macOS wrote down for $1: $(csreq -r "$WORK/csreq" -t)"
  db "update access set auth_value=2 where service='kTCCServiceAccessibility' and client='$1';"
  db "insert or replace into access (service, client, client_type, auth_value, auth_reason, auth_version, csreq, flags)
      values ('kTCCServiceScreenCapture', '$1', 0, 2, 4, 1, X'$csreq', 0);"
  sudo sqlite3 "$HOME/$SYSTEM_DB" \
    "insert or replace into access (service, client, client_type, auth_value, auth_reason, auth_version, csreq, flags)
     values ('kTCCServiceMicrophone', '$1', 0, 2, 2, 1, X'$csreq', 0);"
  sudo killall tccd 2>/dev/null || true
  sleep 1
}

expect() {
  echo "   $1"
  [ "$1" = "$2" ] || { echo "FAIL: expected: $2"; exit 1; }
}
ALL="accessibility=true screen=true microphone=true"
NONE="accessibility=false screen=false microphone=false"

sw_vers -productVersion
echo "== signed as WorkForMe.app is: version 1 gets the permissions, version 2 is an update"
build ai.workforme.check.kept v1 kept
build ai.workforme.check.kept v2 kept
expect "$(ask v1 ask)" "v1 $NONE"
allow ai.workforme.check.kept
expect "$(ask v1)" "v1 $ALL"
expect "$(ask v2)" "v2 $ALL"

echo "== signed plainly: the update loses them (so this check can tell)"
build ai.workforme.check.plain p1 plain
build ai.workforme.check.plain p2 plain
expect "$(ask p1 ask)" "p1 $NONE"
allow ai.workforme.check.plain
expect "$(ask p1)" "p1 $ALL"
expect "$(ask p2)" "p2 $NONE"

for id in ai.workforme.check.kept ai.workforme.check.plain; do tccutil reset All "$id" >/dev/null 2>&1 || true; done
echo "PASS: an update keeps Accessibility, Screen Recording and Microphone"
