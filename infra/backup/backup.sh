#!/usr/bin/env bash
# Encrypted database dump. Old dumps are removed after KEEP_DAYS days.
set -euo pipefail
: "${BACKUP_ENCRYPTION_PASSPHRASE:?set BACKUP_ENCRYPTION_PASSPHRASE}"
out="/backups/nour-$(date -u +%Y%m%dT%H%M%SZ).dump.enc"
pg_dump --format=custom --no-owner | openssl enc -aes-256-cbc -pbkdf2 -iter 600000 -salt \
  -pass env:BACKUP_ENCRYPTION_PASSPHRASE -out "$out.part"
mv "$out.part" "$out"
find /backups -name 'nour-*.dump.enc' -mtime "+${KEEP_DAYS:-14}" -delete
echo "backup written: $out"
