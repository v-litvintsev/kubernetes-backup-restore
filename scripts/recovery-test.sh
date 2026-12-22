set -eu
if [ "$MODE" = interrupted ]; then
  echo signal >/tmp/hook-test
  kill -TERM "$$"
fi
