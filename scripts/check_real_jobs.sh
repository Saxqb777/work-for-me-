#!/bin/sh
# Give the finished WorkForMe.app real jobs on a real Mac: a sum in the real
# Calculator, opening Chrome, a web search, and a hand that takes the mouse in
# the middle of a job. First typed, then spoken with one switch on.
#
#   scripts/check_real_jobs.sh [path/to/WorkForMe.dmg]    default: dist/WorkForMe.dmg
#
# The app comes out of the DMG, is put in /Applications and opened as you open
# it, with the three permissions you give it and no others. What each job did
# is read off the screen (app/Sources/WorkForMeApp/RealJobs.swift), not taken
# from the app's own word. Pictures and logs go to WORKFORME_REAL_OUT
# (default: build/dmg/real).
#
# It hands out permissions and uses the mouse and keyboard, so it runs only on
# GitHub's throwaway Macs, never on yours.
set -eu
[ "${GITHUB_ACTIONS:-}" = true ] || { echo "skipped: only for GitHub's throwaway Macs"; exit 0; }
ROOT="$(cd "$(dirname "$0")/.." && pwd -P)"
DMG="${1:-$ROOT/dist/WorkForMe.dmg}"
OUT="${WORKFORME_REAL_OUT:-$ROOT/build/dmg/real}"
MNT="$ROOT/build/dmg/real-mnt"
APP=/Applications/WorkForMe.app
ID=ai.workforme.app
LIMIT=600

fail() { printf 'FAIL: %s\n' "$1" >&2; exit 1; }
[ -f "$DMG" ] || fail "no DMG at $DMG (run scripts/build_dmg.sh)"
[ ! -e "$APP" ] || fail "$APP is there already"
CHROME="/Applications/Google Chrome.app"
[ -d "$CHROME" ] || fail "this Mac has no Chrome"
mkdir -p "$OUT" "$MNT"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
screencapture -x -t jpg "$OUT/before.jpg" || true

echo "== install it"
hdiutil attach -quiet -nobrowse -readonly -noautoopen -mountpoint "$MNT" "$DMG"
ditto "$MNT/WorkForMe.app" "$APP"
hdiutil detach -quiet "$MNT" || hdiutil detach -quiet -force "$MNT"

echo "== Accessibility, Screen Recording and Microphone, as in System Settings"
printf 'identifier "%s"' "$ID" > "$WORK/req"
csreq -r "$WORK/req" -b "$WORK/csreq"
HEX="$(xxd -p "$WORK/csreq" | tr -d '\n')"
SYSTEM_DB="/Library/Application Support/com.apple.TCC/TCC.db"
allow() {  # database service
  sudo sqlite3 "$1" \
    "insert or replace into access (service, client, client_type, auth_value, auth_reason, auth_version, csreq, flags)
     values ('$2', '$ID', 0, 2, 4, 1, X'$HEX', 0);"
}
allow "$SYSTEM_DB" kTCCServiceAccessibility
allow "$SYSTEM_DB" kTCCServiceScreenCapture
allow "$HOME$SYSTEM_DB" kTCCServiceMicrophone
sudo killall tccd 2>/dev/null || true
sleep 1

echo "== a Chrome that was opened before, as on a Mac in use"
# No welcome window, and macOS has checked it (that takes a minute here).
mkdir -p "$HOME/Library/Application Support/Google/Chrome"
touch "$HOME/Library/Application Support/Google/Chrome/First Run"
sudo xattr -dr com.apple.quarantine "$CHROME" 2>/dev/null || true
open -g "$CHROME"
n=0
until pgrep -f "Google Chrome Helper" >/dev/null || [ "$n" -ge 150 ]; do sleep 1; n=$((n + 1)); done
sleep 5
screencapture -x -t jpg "$OUT/chrome-ready.jpg" || true
pkill -TERM -x "Google Chrome" || true
sleep 3
echo "   ready after $n s"

echo "== the speech model, for the spoken jobs"
brain() { "$APP/Contents/Resources/brain/python/bin/python3" -I -B -u -m workforme.cli "$@"; }
VOICE=""
for pause in 5 20 40 0; do
  brain speech-model install parakeet:v3 | grep -v progress || true
  case "$(brain speech-model status)" in *"parakeet:v3 ready"*) VOICE=--voice; break ;; esac
  # Its host turns away GitHub's shared addresses at times; say what it answered.
  curl -sIL -m 20 https://huggingface.co/istupakov/parakeet-tdt-0.6b-v3-onnx/resolve/main/config.json \
    | grep -i '^http\|^retry-after\|^ratelimit' || true
  sleep "$pause"
done
[ -n "$VOICE" ] || echo "NOT CHECKED: the spoken jobs, the speech model did not download"

echo "== real jobs"
touch "$OUT/app.out" "$OUT/app.err"
open -n -W --stdout "$OUT/app.out" --stderr "$OUT/app.err" "$APP" --args --real-jobs "$OUT" $VOICE &
OPENED=$!
n=0
while kill -0 "$OPENED" 2>/dev/null && [ "$n" -lt "$LIMIT" ]; do
  sleep 1
  n=$((n + 1))
done
if kill -0 "$OPENED" 2>/dev/null; then
  screencapture -x -t jpg "$OUT/stuck.jpg" || true
  pkill -f "$APP/Contents/" || true
fi
cat "$OUT/app.out"
echo "== what the app said"
grep -h "Work For Me: " "$OUT/app.err" | sed 's/^.*Work For Me: /   /' | sort | uniq -c | sort -rn | head -40 || true
[ -f "$OUT/result.json" ] || { tail -40 "$OUT/app.err"; tail -40 "$OUT/brain.log" || true; fail "the app wrote no result after $n s"; }
[ "$(plutil -extract ok raw -o - "$OUT/result.json")" = true ] || { tail -60 "$OUT/brain.log" || true; fail "a real job did not work"; }
if [ -n "$VOICE" ]; then echo "PASS: every real job worked, typed and spoken"; else echo "PASS: every typed job worked (nothing was spoken)"; fi
