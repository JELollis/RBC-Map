#!/usr/bin/env bash
# Prepare a local buildozer project for the RBC Map Android prototype app.
#
# Usage: bash setup_app_build.sh <project-dir> <arch> (arm64-v8a|x86_64)
# Copies the probe build scaffolding (patched p4a clone, recipes, Java helper),
# the real app source, the Android shim, images/CSS/help and the pure-Python
# requests/bs4 packages (p4a has no recipes for them).
set -euo pipefail

PROJECT="${1:?project dir}"
ARCH="${2:?arch (arm64-v8a|x86_64)}"
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
ANDROID_DIR="$REPO/experiments/android"
ROOT="$HOME/rbc-android"
if [[ "$ARCH" == "x86_64" ]]; then
  PROBE="$ROOT/probe-x86_64"
else
  PROBE="$ROOT/probe"
fi
ENV_PY="$ROOT/env/bin/python"
SITE="$ROOT/env/lib/python3.11/site-packages"

rm -rf "$PROJECT"
mkdir -p "$PROJECT"
cp -a "$PROBE/deployment" "$PROJECT/deployment"
cp -a "$PROBE/java" "$PROJECT/java"
rm -rf "$PROJECT/deployment/recipes/PySide6/__pycache__" \
       "$PROJECT/deployment/recipes/shiboken6/__pycache__" \
       "$PROJECT/deployment/recipes/pyjnius/__pycache__"

# Reuse the cloned python-for-android (keeps the local patches and saves a download).
mkdir -p "$PROJECT/.buildozer/android/platform"
cp -a "$PROBE/.buildozer/android/platform/python-for-android" \
      "$PROJECT/.buildozer/android/platform/python-for-android"
cp -a "$PROBE/.buildozer/applibs" "$PROJECT/.buildozer/applibs" 2>/dev/null || true

# Real app source and shim.
cp "$REPO/main_1.0.6.py" "$PROJECT/main_1.0.6.py"
cp "$ANDROID_DIR/android_entry.py" "$PROJECT/main.py"
cp "$ANDROID_DIR/android_web_shim.py" "$PROJECT/android_web_shim.py"
# Launcher icon (bat rune emblem, 256x256 frame from images/favicon.ico).
cp "$ANDROID_DIR/rbcmap-icon-256.png" "$PROJECT/icon.png"
cp "$ANDROID_DIR/browser_backend.py" "$PROJECT/browser_backend.py"
cp "$ANDROID_DIR/credential_backend.py" "$PROJECT/credential_backend.py"
cp -a "$REPO/images" "$PROJECT/images"
cp -a "$REPO/css" "$PROJECT/css"
mkdir -p "$PROJECT/docs"
cp -a "$REPO/docs/help" "$PROJECT/docs/help"
find "$PROJECT/docs/help" -type f ! -name '*.html' ! -name '*.png' ! -name '*.jpg' ! -name '*.gif' -delete

# Pure-Python packages (no p4a recipe): requests, urllib3, idna, certifi,
# charset_normalizer, beautifulsoup4, soupsieve.
for pkg in requests urllib3 idna certifi charset_normalizer bs4 soupsieve; do
  cp -a "$SITE/$pkg" "$PROJECT/$pkg"
  find "$PROJECT/$pkg" -name '__pycache__' -type d -prune -exec rm -rf {} +
  find "$PROJECT/$pkg" -type f \( -name '*.so' -o -name '*.pyd' \) -delete
done
# beautifulsoup4 4.15 imports typing_extensions at import time.
cp "$SITE/typing_extensions.py" "$PROJECT/typing_extensions.py"

# The game login response redirects to an http:// URL (which the server then
# upgrades to https). Android blocks cleartext HTTP unless the application
# enables it; without this the post-login page load fails.
printf '%s\n' 'android:usesCleartextTraffic="true"' \
  > "$PROJECT/manifest_app_arguments.txt"

cat > "$PROJECT/buildozer.spec" <<EOF
[app]
title = RBCMap
package.name = app
package.domain = org.rbcmap
source.dir = .
source.include_exts = py,png,jpg,kv,atlas,qml,js,ico,css,html,pem
version = 0.1.0
requirements = python3==3.14.2,hostpython3==3.14.2,shiboken6,PySide6,pyjnius
orientation = all
osx.kivy_version = 2.2.0
fullscreen = 0
android.archs = $ARCH
android.allow_backup = False
ios.kivy_ios_url = https://github.com/kivy/kivy-ios
ios.kivy_ios_branch = master
ios.ios_deploy_url = https://github.com/phonegap/ios-deploy
ios.ios_deploy_branch = 1.12.2
ios.codesign.allowed = false
android.ndk_path = $ROOT/sdk/ndk/28.2.13676358
android.sdk_path = $ROOT/sdk
android.api = 36
android.minapi = 29
android.ndk_api = 29
android.no-byte-compile-python = True
android.debug = 0
android.release_artifact = apk
p4a.bootstrap = qt
p4a.local_recipes = $PROJECT/deployment/recipes
p4a.branch = master
p4a.commit = HEAD
android.permissions = android.permission.INTERNET
android.extra_manifest_application_arguments = $PROJECT/manifest_app_arguments.txt
android.add_src = $PROJECT/java
android.add_jars = $PROJECT/deployment/jar/PySide6/jar/Qt6AndroidBindings.jar,$PROJECT/deployment/jar/PySide6/jar/Qt6Android.jar,$PROJECT/deployment/jar/PySide6/jar/Qt6AndroidWebView.jar
p4a.extra_args = --qt-libs=Gui,Widgets,Core,WebView --load-local-libs=plugins_platforms_qtforandroid,plugins_webview_qtwebview_android --init-classes=
icon.filename = $PROJECT/icon.png
android.skip_update = True

[buildozer]
log_level = 2
warn_on_root = 1
bin_dir = $PROJECT
EOF

bash "$ANDROID_DIR/patch_p4a_qt_jnius.sh" \
  "$PROJECT/.buildozer/android/platform/python-for-android"
echo "Prepared $PROJECT for $ARCH"
