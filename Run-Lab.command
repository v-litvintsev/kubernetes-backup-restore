#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
export PATH="$PWD/.tools/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
umask 077
if ! docker version --format '{{.Server.Version}}' >/dev/null; then
    echo 'Docker недоступен. Проверьте Docker Desktop.'
    exit 1
fi
if [[ ! -x .tools/bin/kind || ! -x .tools/bin/kubectl || ! -x .tools/bin/velero ]]; then
    make deps
fi
make test
make demo
make audit
echo "Готово. Журнал: $PWD/runs/report.md"
