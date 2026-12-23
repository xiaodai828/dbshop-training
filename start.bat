@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo [1/2] 安装依赖…
python -m pip install -r requirements.txt
if errorlevel 1 (
  echo 依赖安装失败，请确认 Python 3.10+ 已加入 PATH。
  pause
  exit /b 1
)
echo [2/2] 启动服务：http://127.0.0.1:8000
python run.py
pause
