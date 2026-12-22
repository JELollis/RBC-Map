#!/usr/bin/env bash
# Create the alpha signing key for the RBC Map Android app (org.rbcmap.app).
# Run ONCE on the Linux build host. Keep the .jks file and the password file
# backed up offline; losing them means testers must uninstall before upgrade.
#
# Usage: bash make_alpha_keystore.sh [key-dir]
#   key-dir defaults to $HOME/rbc-android/keys (outside the git repo).
set -euo pipefail

KEY_DIR="${1:-$HOME/rbc-android/keys}"
KEYSTORE="$KEY_DIR/rbcmap-alpha.jks"
PASSFILE="$KEY_DIR/rbcmap-alpha.pass"
ALIAS="rbcmap-alpha"
if [[ -e "$KEYSTORE" ]]; then
  echo "Keystore already exists: $KEYSTORE" >&2
  exit 1
fi
command -v keytool >/dev/null
mkdir -p "$KEY_DIR"
chmod 700 "$KEY_DIR"
if [[ ! -s "$PASSFILE" ]]; then
  # Random 32-character password; kept only in the 0600 file and offline backup.
  head -c 24 /dev/urandom | base64 | tr -d '/+=' | cut -c1-32 > "$PASSFILE"
  chmod 600 "$PASSFILE"
fi
keytool -genkeypair -v \
  -keystore "$KEYSTORE" \
  -storetype PKCS12 \
  -alias "$ALIAS" \
  -keyalg RSA -keysize 4096 -validity 10000 \
  -dname "CN=RBC Map Alpha, O=RBC Map, C=US" \
  -storepass "$(cat "$PASSFILE")" \
  -keypass "$(cat "$PASSFILE")"
chmod 600 "$KEYSTORE"
echo "Created $KEYSTORE"
echo "Back up $KEYSTORE and $PASSFILE offline now. Do not commit them."
