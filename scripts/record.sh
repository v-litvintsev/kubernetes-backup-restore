set -eu
umask 077
mkdir -p runs
out="runs/demo-$(date +%s).mov"
echo "Запись главного экрана через 5 секунд. Скройте уведомления и посторонние окна."
sleep 5
screencapture -v -D 1 "$out" &
pid=$!
trap 'kill -INT "$pid" 2>/dev/null || true; wait "$pid" || true' EXIT
sleep 2
kill -0 "$pid"
python3 scripts/lab.py demo
sleep 4
