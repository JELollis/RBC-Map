#!/usr/bin/env bash
# Align and sign a release APK for the RBC Map Android alpha (org.rbcmap.app).
#
# Usage: bash sign_alpha_apk.sh <unsigned-release.apk> <out.apk> [key-dir]
#   key-dir defaults to $HOME/rbc-android/keys (see make_alpha_keystore.sh).
# Requires ANDROID_SDK_ROOT with build-tools (zipalign, apksigner).
set -euo pipefail

IN_APK="${1:?Usage: sign_alpha_apk.sh UNSIGNED.apk OUT.apk [key-dir]}"
OUT_APK="${2:?Usage: sign_alpha_apk.sh UNSIGNED.apk OUT.apk [key-dir]}"
KEY_DIR="${3:-$HOME/rbc-android/keys}"
KEYSTORE="$KEY_DIR/rbcmap-alpha.jks"
PASSFILE="$KEY_DIR/rbcmap-alpha.pass"
ALIAS="rbcmap-alpha"
: "${ANDROID_SDK_ROOT:?Set Android SDK path}"

[[ -f "$IN_APK" ]] || { echo "Missing input APK: $IN_APK" >&2; exit 1; }
[[ -f "$KEYSTORE" && -s "$PASSFILE" ]] || {
  echo "Missing keystore/password in $KEY_DIR (run make_alpha_keystore.sh first)" >&2
  exit 1
}
BUILD_TOOLS="$(find "$ANDROID_SDK_ROOT/build-tools" -maxdepth 1 -mindepth 1 -type d | sort -V | tail -1)"
ZIPALIGN="$BUILD_TOOLS/zipalign"
APKSIGNER="$BUILD_TOOLS/apksigner"
[[ -x "$ZIPALIGN" && -x "$APKSIGNER" ]] || {
  echo "zipalign/apksigner not found in $BUILD_TOOLS" >&2
  exit 1
}
PASS="$(cat "$PASSFILE")"
TMP_ALIGNED="$(mktemp --suffix=.apk)"
trap 'rm -f "$TMP_ALIGNED"' EXIT

# 16 KB page alignment for Android 15+ devices with 16 KB pages.
"$ZIPALIGN" -P 16 -f 4 "$IN_APK" "$TMP_ALIGNED"
"$APKSIGNER" sign \
  --ks "$KEYSTORE" --ks-key-alias "$ALIAS" \
  --ks-pass "pass:$PASS" --key-pass "pass:$PASS" \
  --out "$OUT_APK" "$TMP_ALIGNED"
"$APKSIGNER" verify --verbose "$OUT_APK"
"$ZIPALIGN" -c -P 16 4 "$OUT_APK"
bash "$(dirname "$0")/verify_apk.sh" "$OUT_APK"
# An alpha APK must not be debuggable (no App Compatibility warning).
if [[ -x "$ANDROID_SDK_ROOT/cmdline-tools/latest/bin/apkanalyzer" ]]; then
  MANIFEST="$ANDROID_SDK_ROOT/cmdline-tools/latest/bin/apkanalyzer"
  if "$MANIFEST" manifest print "$OUT_APK" | grep -q 'android:debuggable="true"'; then
    echo "APK is debuggable; build with android.debug = 0 / release, not debug." >&2
    exit 1
  fi
fi
sha256sum "$OUT_APK"
ls -l "$OUT_APK"
