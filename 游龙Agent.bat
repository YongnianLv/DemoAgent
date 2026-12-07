@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ========================================
echo   游龙 Agent · 启动新版本（dist\YouLongAgent.exe）
echo   http://127.0.0.1:8777
echo ========================================
start "" "%~dp0dist\YouLongAgent.exe"
