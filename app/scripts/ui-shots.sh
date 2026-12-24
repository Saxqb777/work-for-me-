#!/bin/sh
# Capture WorkForMe UI screenshots into ../.scratch/ui/, each cropped to a
# WorkForMe-owned window (the demo stage or an app window), never the desktop.
#
#   scripts/ui-shots.sh [overlay|windows|all]
#
# Uses `workforme-client overlay-demo` (own backdrop, no input injected) and
# `WorkForMeApp --shot NAME` (renders one window offscreen-safe and exits).
set -eu
cd "$(dirname "$0")/.."
OUT="../.scratch/ui"
mkdir -p "$OUT"
WORKFORME_CLIENT=".build/debug/workforme-client"
APP=".build/debug/WorkForMeApp"
WHAT="${1:-all}"
FRAME="$(mktemp -t ffframe)"

shot_overlay() {  # state theme delay
  "$WORKFORME_CLIENT" overlay-demo --state "$1" --theme "$2" --seconds "$(echo "$3 + 1.5" | bc)" --frame-file "$FRAME" >/dev/null 2>&1 &
  pid=$!
  sleep "$3"
  screencapture -x -R "$(cat "$FRAME")" "$OUT/overlay-$1-$2.png"
  wait "$pid" 2>/dev/null || true
  echo "$OUT/overlay-$1-$2.png"
}

# The window writes its number once it is up: at once on most Macs, seconds
# later on a busy one. Then it stays for about three seconds.
wait_window() {
  tries=0
  while [ ! -s "$FRAME" ]; do
    tries=$((tries + 1))
    [ "$tries" -le 200 ] || { echo "no window for $1 after 20 s" >&2; return 1; }
    sleep 0.1
  done
  sleep 1.6
}

shot_window() {  # name theme
  : > "$FRAME"  # never the window before this one
  "$APP" --shot "$1" --theme "$2" --frame-file "$FRAME" >/dev/null 2>&1 &
  pid=$!
  wait_window "$1-$2"
  screencapture -x -o -l "$(cat "$FRAME")" "$OUT/$1-$2.png"
  wait "$pid" 2>/dev/null || true
  echo "$OUT/$1-$2.png"
}

if [ "$WHAT" = overlay ] || [ "$WHAT" = all ]; then
  # Only the ink circle and its step tag are drawn on screen now.
  shot_overlay working light 1.9
  shot_overlay waiting light 2.4
  shot_overlay waiting dark 2.4
fi
if [ "$WHAT" = windows ] || [ "$WHAT" = all ]; then
  for theme in light dark; do
    for w in bar menu-icons receipt receipt-voice receipt-on receipt-heard receipt-job receipt-ok receipt-demo receipt-problem \
             strip-off strip-on strip-words strip-words-long strip-job strip-words-job strip-ok strip-done strip-ignored strip-question strip-moved strip-answer strip-problem check check-done check-trouble \
             jobs jobs-scheduled jobs-people jobs-routines jobs-apps jobs-browser jobs-phone jobs-settings jobs-settings-models jobs-settings-safety jobs-settings-voice \
             onboarding onboarding-share onboarding-permissions onboarding-voice onboarding-practice disclosure; do
      shot_window "$w" "$theme"
    done
  done
fi
