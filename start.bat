@echo off
setlocal
cd /d "%~dp0"

rem 首次运行自动创建独立虚拟环境并安装依赖；之后直接启动 Flask。
if not exist ".venv\Scripts\python.exe" (
  echo [1/2] 正在创建虚拟环境...
  python -m venv .venv
  if errorlevel 1 goto :error
  echo [2/2] 正在安装依赖...
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt
  if errorlevel 1 goto :error
)

".venv\Scripts\python.exe" app.py
goto :eof

:error
echo.
echo 启动失败。请确认已安装 Python 3.10 或更高版本，并检查网络后重试。
pause
