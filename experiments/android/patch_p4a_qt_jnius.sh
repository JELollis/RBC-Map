#!/usr/bin/env bash
# Add pyjnius JNI setup (pyjniusjni.c) to the p4a Qt bootstrap.
#
# The p4a Qt bootstrap builds libmain from start.c only, while the pyjnius
# recipe expects WebView_AndroidGetJNIEnv() from a bootstrap JNI setup file.
# The webview bootstrap already has pyjniusjni.c; reuse it for Qt.
#
# Usage: bash patch_p4a_qt_jnius.sh [path-to-python-for-android]
set -euo pipefail

P4A="${1:-/home/jonathan/rbc-android/probe/.buildozer/android/platform/python-for-android}"
SRC="$P4A/pythonforandroid/bootstraps/webview/build/jni/application/src/pyjniusjni.c"
DST="$P4A/pythonforandroid/bootstraps/qt/build/jni/application/src"
if [ ! -f "$SRC" ]; then
  echo "missing pyjniusjni.c source: $SRC" >&2
  exit 1
fi
if [ ! -f "$DST/Android.mk" ]; then
  echo "missing Qt bootstrap Android.mk: $DST/Android.mk" >&2
  exit 1
fi
cp "$SRC" "$DST/pyjniusjni.c"
python3 - "$DST/Android.mk" <<'PY'
import sys
from pathlib import Path
path = Path(sys.argv[1])
text = path.read_text()
new = text.replace(
    "LOCAL_SRC_FILES := start.c\n",
    "LOCAL_SRC_FILES := start.c pyjniusjni.c\n",
)
if new == text and "LOCAL_SRC_FILES := start.c pyjniusjni.c" not in text:
    raise SystemExit("unexpected Android.mk content")
path.write_text(new)
print("patched", path)
PY

# Disable Qt's Android accessibility bridge before Qt starts. Third-party
# accessibility services (for example Avast Web Shield) can hold Qt's Android
# deadlock protector while the Qt loop creates the EGL surface; Qt then aborts
# with 'Failed to acquire deadlock protector' (QTBUG-141579 / QTBUG-140674).
# PythonActivity sets this env var before super.onCreate() (QtActivity).
JAVA="$P4A/pythonforandroid/bootstraps/qt/build/src/main/java/org/kivy/android/PythonActivity.java"
if [ ! -f "$JAVA" ]; then
  echo "missing Qt bootstrap PythonActivity.java: $JAVA" >&2
  exit 1
fi
python3 - "$JAVA" <<'PY'
import sys
from pathlib import Path
path = Path(sys.argv[1])
text = path.read_text()
marker = 'setEnvironmentVariable("QT_ANDROID_DISABLE_ACCESSIBILITY", "1");'
if marker not in text:
    anchor = '        setEnvironmentVariable("PYTHONOPTIMIZE", "2");\n'
    if anchor not in text:
        raise SystemExit("unexpected PythonActivity.java content")
    text = text.replace(
        anchor,
        anchor
        + '        // Work around QTBUG-141579: accessibility services can abort Qt\n'
        + '        // while it creates the EGL surface.\n'
        + '        ' + marker + '\n',
        1,
    )
    path.write_text(text)
    print("patched", path)
else:
    print("already patched", path)
PY

# Android's extractNativeLibs only extracts APK lib/<abi> files whose names
# match lib*.so (API <= 35, non-debuggable apps). The PySide6 recipe copies the
# Qt binding modules as libQt*.abi3.so; list those same names in the Qt
# bootstrap's libs.xml template so QtLoader finds them in nativeLibraryDir.
TEMPLATE="$P4A/pythonforandroid/bootstraps/qt/build/templates/libs.tmpl.xml"
if [ ! -f "$TEMPLATE" ]; then
  echo "missing Qt bootstrap libs template: $TEMPLATE" >&2
  exit 1
fi
python3 - "$TEMPLATE" <<'PY'
import sys
from pathlib import Path
path = Path(sys.argv[1])
text = path.read_text()
old = '<item>{{ arch }};Qt{{ qt_lib }}.abi3.so</item>'
new = '<item>{{ arch }};libQt{{ qt_lib }}.abi3.so</item>'
if old in text:
    path.write_text(text.replace(old, new))
    print("patched", path)
elif new in text:
    print("already patched", path)
else:
    raise SystemExit("unexpected libs.tmpl.xml content")
PY

# Drop the cached bootstrap build so libmain is rebuilt with pyjniusjni.c.
PLATFORM_DIR="$(cd "$P4A/.." && pwd)"
for BUILD_DIR in "$PLATFORM_DIR"/build-*/build/bootstrap_builds/qt; do
  if [ -d "$BUILD_DIR" ]; then
    rm -rf "$BUILD_DIR"
    echo "removed cached bootstrap build: $BUILD_DIR"
  fi
done
