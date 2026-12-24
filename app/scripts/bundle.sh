#!/bin/sh
# Build WorkForMe.app and FixtureApp.app into app/build/.
#
#   scripts/bundle.sh                  release build, ad-hoc signature
#   WORKFORME_CONFIG=debug scripts/bundle.sh debug build (faster, smaller disk use)
#   WORKFORME_SIGN_ID="Developer ID Application: Name (TEAMID)" scripts/bundle.sh
#                                      Developer ID signature with hardened runtime
#                                      and a secure timestamp (ready to notarize)
#   WORKFORME_LOCAL_SIGN=1 scripts/bundle.sh
#                                      stable self-signed identity from
#                                      local-identity.sh, so macOS keeps the app's
#                                      privacy permissions across rebuilds (this Mac only)
#
# Notarization is a separate, manual step (xcrun notarytool); this script never
# uploads anything.
set -eu
cd "$(dirname "$0")/.."

CONFIG="${WORKFORME_CONFIG:-release}"
SIGN_ID="${WORKFORME_SIGN_ID:-}"
OUT="build"
# A secure timestamp needs a certificate Apple's timestamp server accepts; a local one has none.
TIMESTAMP="--timestamp"
SIGN_KC=""
# The user's keychain search list, one path per line, without the quotes
# `security list-keychains` prints around each.
keychains() { security list-keychains -d user | sed -e 's/^[[:space:]]*"//' -e 's/"[[:space:]]*$//'; }
# Set the search list to the paths on stdin, each one argument (never eval).
set_keychains() {
  set --
  while IFS= read -r kc; do
    [ -n "$kc" ] && set -- "$@" "$kc"
  done
  security list-keychains -d user -s "$@"
}
if [ -z "$SIGN_ID" ] && [ "${WORKFORME_LOCAL_SIGN:-0}" = 1 ]; then
  # Read before local-identity.sh: creating its keychain adds it to the list.
  OLD_KCS="$(keychains)"
  trap 'printf "%s\n" "$OLD_KCS" | set_keychains' EXIT
  SIGN_ID="$(scripts/local-identity.sh)"
  TIMESTAMP="--timestamp=none"
  SIGN_KC="$HOME/Library/Keychains/workforme-signing.keychain-db"
  # codesign only finds identities on the user's keychain search list, so add
  # the signing keychain while this script runs; the trap puts the list back.
  printf '%s\n%s\n' "$OLD_KCS" "$SIGN_KC" | set_keychains
fi

sign() {
  if [ -n "$SIGN_KC" ]; then codesign --keychain "$SIGN_KC" "$@"; else codesign "$@"; fi
}

echo "==> swift build -c $CONFIG (WorkForMeApp, FixtureApp, workforme-client)"
swift build -c "$CONFIG" --product WorkForMeApp
swift build -c "$CONFIG" --product FixtureApp
swift build -c "$CONFIG" --product workforme-client
BIN="$(swift build -c "$CONFIG" --show-bin-path)"

make_app() {
  name="$1"; exe="$2"; plist="$3"; ents="$4"; icon="${5:-}"
  app="$OUT/$name.app"
  rm -rf "$app"
  mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"
  cp "$BIN/$exe" "$app/Contents/MacOS/$name"
  cp "$plist" "$app/Contents/Info.plist"
  if [ -n "$icon" ]; then
    cp "$icon" "$app/Contents/Resources/$(basename "$icon")"
    # The ticket typeface (Courier Prime, SIL OFL 1.1) ships with the app.
    mkdir -p "$app/Contents/Resources/Fonts"
    cp Resources/Fonts/*.ttf Resources/Fonts/OFL.txt "$app/Contents/Resources/Fonts/"
    # The browser extension, so Jobs > Browser can show the folder to load.
    if [ -d ../clients/browser-extension ]; then
      rm -rf "$app/Contents/Resources/browser-extension"
      cp -R ../clients/browser-extension "$app/Contents/Resources/browser-extension"
    fi
  fi
  printf 'APPL????' > "$app/Contents/PkgInfo"
  if [ -n "$SIGN_ID" ]; then
    sign --force --options runtime "$TIMESTAMP" --entitlements "$ents" --sign "$SIGN_ID" "$app"
  else
    # Names the app instead of this one build, so macOS keeps the permissions
    # the user gave when the app is updated (scripts/dmg_brain.py requirement).
    id="$(plutil -extract CFBundleIdentifier raw "$plist")"
    codesign --force --options runtime --entitlements "$ents" --sign - \
      --requirements "=designated => identifier \"$id\"" "$app"
  fi
  codesign --verify --strict "$app"
  echo "    built $app ($(codesign -dv "$app" 2>&1 | grep -E '^(Identifier|Signature)' | tr '\n' ' '))"
}

mkdir -p "$OUT"
make_app "WorkForMe" WorkForMeApp Resources/WorkForMe-Info.plist Resources/WorkForMe.entitlements Resources/AppIcon.icns
make_app "FixtureApp" FixtureApp Resources/FixtureApp-Info.plist Resources/FixtureApp.entitlements
# Headless client next to the apps, same signature.
cp "$BIN/workforme-client" "$OUT/workforme-client"
if [ -n "$SIGN_ID" ]; then
  sign --force --options runtime "$TIMESTAMP" --sign "$SIGN_ID" "$OUT/workforme-client"
else
  codesign --force --options runtime --sign - "$OUT/workforme-client"
fi

plutil -lint "$OUT/WorkForMe.app/Contents/Info.plist" "$OUT/FixtureApp.app/Contents/Info.plist" >/dev/null
echo "==> done: $OUT/WorkForMe.app $OUT/FixtureApp.app $OUT/workforme-client"
if [ -z "$SIGN_ID" ]; then
  echo "    ad-hoc signed; set WORKFORME_SIGN_ID to sign with a Developer ID (then notarize with xcrun notarytool)"
  echo "    macOS keeps the permissions given to it by its name; WORKFORME_LOCAL_SIGN=1 (make app-stable) ties them to a certificate"
fi
