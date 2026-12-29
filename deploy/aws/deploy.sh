#!/bin/bash
set -euo pipefail

cd /opt/excel-transfer

git -c safe.directory=/opt/excel-transfer fetch --prune origin
git -c safe.directory=/opt/excel-transfer checkout main
git -c safe.directory=/opt/excel-transfer pull --ff-only origin main

if [ -f requirements-minimal.txt ]; then
  .venv/bin/python -m pip install -r requirements-minimal.txt
fi

if [ -f deploy/aws/excel-transfer.service ]; then
  if ! cmp -s deploy/aws/excel-transfer.service /etc/systemd/system/excel-transfer.service; then
    sudo cp deploy/aws/excel-transfer.service /etc/systemd/system/excel-transfer.service
    sudo systemctl daemon-reload
  fi
fi

sudo systemctl restart excel-transfer
sudo systemctl is-active --quiet excel-transfer

for attempt in $(seq 1 20); do
  if curl --fail --silent --show-error --head --max-time 2 \
    http://127.0.0.1:5102/ >/dev/null; then
    exit 0
  fi
  sleep 1
done

echo "Excel transfer application did not become healthy." >&2
exit 1
