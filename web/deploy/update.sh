#!/usr/bin/env bash
set -euo pipefail

APP_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$APP_DIR"

git pull --ff-only
.venv/bin/pip install -r requirements.txt
sudo systemctl restart health
echo "已更新并重启"
