@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ========================================
echo   游龙 Agent · 重新打包（Python 3.11）
echo   dist\YouLongAgent.exe
echo ========================================
set PY311=C:\Users\dell\AppData\Local\Programs\Python\Python311\python.exe
if not exist "%PY311%" set PY311=python
"%PY311%" -m PyInstaller YouLongAgent.spec --noconfirm --clean
if errorlevel 1 (
  echo 打包失败，请检查依赖（flask/flask-cors/pyinstaller）
  pause
  exit /b 1
)
copy /Y dist\YouLongAgent.exe release\YouLongAgent.exe >nul
echo 打包完成，新版本已同步到 dist 和 release
pause
