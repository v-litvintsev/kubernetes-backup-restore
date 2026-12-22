set -euo pipefail
cd /vault
chown postgres:postgres .
# restore-wait must traverse the mount to check .velero; base stays 0700.
chmod 711 .
umask 077
rm -rf base
gosu postgres pg_basebackup -h /var/run/postgresql -U postgres -D base -X stream -c fast
gosu postgres pg_verifybackup base
gosu postgres pg_dump -Fc -d lab > lab.dump
sha256sum lab.dump > dump.sha256
du -sk base lab.dump
