#!/usr/bin/env bash
# Back up the RBC Map Android alpha signing key to offline media.
#
# Usage: bash backup_alpha_keystore.sh <backup-dir> [key-dir]
#   backup-dir: a folder on a USB drive or another safe place OUTSIDE the repo.
#   key-dir:    defaults to $HOME/rbc-android/keys (see make_alpha_keystore.sh).
#
# Makes rbcmap-alpha-keys-<date>.tar.gz with the keystore and password file
# (mode 600), plus a SHA-256 checksum file. It refuses to write inside the
# git repo. Keep the backup in two places if you can. Never commit it.
set -euo pipefail

DEST="${1:?Usage: backup_alpha_keystore.sh BACKUP_DIR [KEY_DIR]}"
KEY_DIR="${2:-$HOME/rbc-android/keys}"
KEYSTORE="$KEY_DIR/rbcmap-alpha.jks"
PASSFILE="$KEY_DIR/rbcmap-alpha.pass"
REPO="$(cd "$(dirname "$0")/../.." && pwd)"

[[ -f "$KEYSTORE" && -s "$PASSFILE" ]] || {
  echo "Missing keystore or password file in $KEY_DIR" >&2
  exit 1
}
mkdir -p "$DEST"
DEST_ABS="$(cd "$DEST" && pwd -P)"
REPO_ABS="$(cd "$REPO" && pwd -P)"
case "$DEST_ABS/" in
  "$REPO_ABS/"*)
    echo "Refusing to back up inside the git repo: $DEST_ABS" >&2
    echo "Use a USB drive or a folder outside $REPO_ABS." >&2
    exit 1
    ;;
esac
case "$DEST_ABS/" in
  "$(cd "$KEY_DIR" && pwd -P)/"*)
    echo "Refusing to back up into the key folder itself: $DEST_ABS" >&2
    exit 1
    ;;
esac

STAMP="$(date +%Y-%m-%d)"
ARCHIVE="$DEST_ABS/rbcmap-alpha-keys-$STAMP.tar.gz"
umask 077
tar -czf "$ARCHIVE" -C "$KEY_DIR" "$(basename "$KEYSTORE")" "$(basename "$PASSFILE")"
chmod 600 "$ARCHIVE"
( cd "$DEST_ABS" && sha256sum "$(basename "$ARCHIVE")" > "$(basename "$ARCHIVE").sha256" )
chmod 600 "$ARCHIVE.sha256"

# Read back from the archive and compare with the originals.
CHECK_DIR="$(mktemp -d)"
trap 'rm -rf "$CHECK_DIR"' EXIT
tar -xzf "$ARCHIVE" -C "$CHECK_DIR"
cmp "$KEYSTORE" "$CHECK_DIR/rbcmap-alpha.jks"
cmp "$PASSFILE" "$CHECK_DIR/rbcmap-alpha.pass"
( cd "$DEST_ABS" && sha256sum -c "$(basename "$ARCHIVE").sha256" )

cat > "$DEST_ABS/rbcmap-alpha-keys-README.txt" <<'EOF'
RBC Map Android alpha signing key backup
=======================================
Files in rbcmap-alpha-keys-<date>.tar.gz:
  rbcmap-alpha.jks    signing keystore (alias: rbcmap-alpha)
  rbcmap-alpha.pass   keystore and key password

Restore: unpack into $HOME/rbc-android/keys (chmod 700 the folder,
chmod 600 both files). Then sign_alpha_apk.sh works again.

Keep this backup offline and safe. Anyone with these files can sign an
update that Android accepts as the same app. Do not commit or share them.
If the key is lost, testers must uninstall the app before the next update.
EOF
chmod 600 "$DEST_ABS/rbcmap-alpha-keys-README.txt"

echo "Backup OK: $ARCHIVE"
ls -l "$ARCHIVE" "$ARCHIVE.sha256"
echo "Keep a second copy in another safe place."
