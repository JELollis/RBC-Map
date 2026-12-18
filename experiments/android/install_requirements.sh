#!/usr/bin/env bash
# Linux Mint / Ubuntu host prerequisites. Run as a normal user.
set -euo pipefail
cd "$(dirname "$0")"
if [[ $EUID -eq 0 ]]; then
  echo "Run as a normal user; sudo is used only for apt." >&2
  exit 1
fi
sudo apt-get update
sudo apt-get install -y build-essential git curl unzip zip pkg-config \
  python3 python3-venv python3-pip python3-dev \
  autoconf automake libtool cmake ninja-build ccache \
  zlib1g-dev libffi-dev libssl-dev libsqlite3-dev \
  libncurses-dev openjdk-21-jdk
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip setuptools wheel
.venv/bin/python -m pip install 'PySide6==6.11.2' buildozer
.venv/bin/python -m pip check
echo "Host prerequisites installed. Activate with: source .venv/bin/activate"
echo "Install Android SDK command-line tools and the Qt-required NDK separately."
echo "Use sdkmanager to install platforms;android-36, platform-tools and compatible build-tools."
echo "Obtain matching Android ARM64 PySide6 and Shiboken wheels from Qt."
echo "Set ANDROID_SDK_ROOT, ANDROID_NDK_ROOT, PYSIDE_WHEEL and SHIBOKEN_WHEEL before building."
for name in ANDROID_SDK_ROOT ANDROID_NDK_ROOT PYSIDE_WHEEL SHIBOKEN_WHEEL; do
  if [[ -z "${!name:-}" || ! -e "${!name}" ]]; then
    echo "Pending: $name"
  fi
done
