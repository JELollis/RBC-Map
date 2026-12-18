#!/usr/bin/env bash
set -euo pipefail
: "${ANDROID_SDK_ROOT:?Set Android SDK path}"
apk="${1:?Usage: verify_apk.sh APK}"
analyzer="$ANDROID_SDK_ROOT/cmdline-tools/latest/bin/apkanalyzer"
[[ "$("$analyzer" manifest min-sdk "$apk")" == 28 ]]
[[ "$("$analyzer" manifest target-sdk "$apk")" == 36 ]]
echo "SDK manifest checks passed: $apk"
