#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"
echo "[1/2] 安装依赖…"
python3 -m pip install -r requirements.txt
echo "[2/2] 启动服务：http://127.0.0.1:8000"
exec python3 run.py
