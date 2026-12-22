#!/usr/bin/env bash
# Run from Linux with the matching Qt Android wheels and SDK/NDK installed.
set -euo pipefail
cd "$(dirname "$0")"
: "${PYSIDE_WHEEL:?Set absolute path to Android PySide6 wheel}"
: "${SHIBOKEN_WHEEL:?Set absolute path to Android Shiboken wheel}"
: "${ANDROID_SDK_ROOT:?Set Android SDK path}"
: "${ANDROID_NDK_ROOT:?Set Android NDK path}"
command -v pyside6-android-deploy >/dev/null
command -v buildozer >/dev/null
ANALYZER="${ANDROID_SDK_ROOT}/cmdline-tools/latest/bin/apkanalyzer"
test -x "$ANALYZER"
# Generate the deployment configuration without compiling.
pyside6-android-deploy --name "RBC Map Android Probe" \
  --wheel-pyside="$PYSIDE_WHEEL" --wheel-shiboken="$SHIBOKEN_WHEEL" \
  --sdk-path="$ANDROID_SDK_ROOT" --ndk-path="$ANDROID_NDK_ROOT" --dry-run --force
# The deployment tool may only print commands in dry-run mode. Fail closed
# rather than building with an unverified or guessed configuration.
SPEC="$(find . -name buildozer.spec -type f -print -quit)"
if [[ -z "$SPEC" ]]; then
  echo "No generated buildozer.spec; generate it using the pinned Qt deployment tool first." >&2
  exit 1
fi
python3 - "$SPEC" <<'PY'
import configparser
import sys
from pathlib import Path
path = Path(sys.argv[1])
cfg = configparser.ConfigParser(interpolation=None)
cfg.read(path)
if not cfg.has_section("app"):
    raise SystemExit("Missing [app] section")
cfg["app"]["android.minapi"] = "29"
cfg["app"]["android.api"] = "36"
with path.open("w") as out:
    cfg.write(out)
PY
cd "$(dirname "$SPEC")"
buildozer android debug
shopt -s nullglob
apks=(bin/*.apk)
if (( ${#apks[@]} != 1 )); then
  echo "Expected exactly one APK in bin; remove stale outputs and retry." >&2
  exit 1
fi
bash "$OLDPWD/verify_apk.sh" "${apks[0]}"
