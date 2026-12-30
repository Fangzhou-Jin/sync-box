#!/bin/bash
# 启动（或重建）"随手传"容器。配置写在同目录的 .env，见 .env.example
# 只监听 Tailscale 地址：同一 Tailscale 网络的设备能打开，局域网里的其他设备打不开。
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
if [ -f "$DIR/.env" ]; then . "$DIR/.env"; fi
TS_IP="${TS_IP:-$(tailscale ip -4 2>/dev/null | head -n1 || true)}"
if [ -z "$TS_IP" ]; then
  echo "没有找到 Tailscale 地址：请先连接 Tailscale，或在 .env 里填写 TS_IP" >&2
  exit 1
fi
HOSTS="${HOSTS:-$TS_IP,$(hostname)}"
PORT="${PORT:-8190}"
DATA_DIR="${DATA_DIR:-$HOME/sync}"
MIN_FREE_GB="${MIN_FREE_GB:-20}"
IMAGE="${IMAGE:-}"
if [ -z "$IMAGE" ]; then
  IMAGE=sync-box
  docker build -t "$IMAGE" "$DIR"
fi
mkdir -p "$DATA_DIR"/{files,thumbs,tmp}
docker rm -f sync-box >/dev/null 2>&1 || true
docker run -d --name sync-box --restart unless-stopped --network host \
  --user "$(id -u):$(id -g)" --cap-drop ALL --security-opt no-new-privileges --read-only \
  --memory 1g -e BIND="$TS_IP" -e PORT="$PORT" -e HOSTS="$HOSTS" -e MIN_FREE_GB="$MIN_FREE_GB" \
  -v "$DIR":/app:ro -v "$DATA_DIR":/data \
  --entrypoint python3 "$IMAGE" -I /app/app.py
echo "已启动：http://$TS_IP:$PORT"
