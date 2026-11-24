@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ========================================
echo   智投 Agent · 股票 AI 助手
echo   http://127.0.0.1:8777
echo ========================================
echo.

rem 优先使用项目虚拟环境
if exist ".venv\Scripts\python.exe" (
    set PY=.venv\Scripts\python.exe
) else (
    set PY=python
)

%PY% -B app.py
pause
