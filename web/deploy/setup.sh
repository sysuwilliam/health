#!/usr/bin/env bash
set -euo pipefail

APP_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$APP_DIR"

if ! command -v python3 >/dev/null 2>&1; then
  echo "缺少 python3，请先安装 python3 和 python3-venv"
  exit 1
fi

if [ ! -d .venv ]; then
  env -u PYTHONPATH python3 -m venv .venv
fi
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -r requirements.txt

mkdir -p data
sed "s|__APP_DIR__|$APP_DIR|g" deploy/health.service | sudo tee /etc/systemd/system/health.service >/dev/null
sudo systemctl daemon-reload
sudo systemctl enable --now health

echo
echo "已安装。服务地址：http://$(hostname):8000"
echo "默认密码：health（建议在设置页修改，或用 HEALTH_PASSWORD 环境变量重设）"
echo "查看日志：sudo journalctl -u health -f"
