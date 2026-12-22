set -eu
if [ "$MODE" = interrupted ]; then
  echo "Recovery paused before PGDATA import"
  sleep 600
  exit 1
fi
if [ "$MODE" = restore ] && [ ! -s "$PGDATA/PG_VERSION" ]; then
  cd /vault
  sha256sum -c dump.sha256
  gosu postgres pg_verifybackup base
  tmp=$(mktemp -d /data/recover.XXXXXX)
  cp -a base/. "$tmp/"
  chown postgres:postgres "$tmp"
  mv -T "$tmp" "$PGDATA"
fi
exec docker-entrypoint.sh postgres
