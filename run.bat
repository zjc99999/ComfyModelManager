@echo off
title ComfyModelManager
cd /d "%~dp0"

set "PY="
where python >nul 2>nul && set "PY=python"
if not defined PY (
  if exist "D:\Ai\ComfyUI_windows_portable\python_embeded\python.exe" (
    set "PY=D:\Ai\ComfyUI_windows_portable\python_embeded\python.exe"
  )
)
if not defined PY (
  echo Python not found. Please install Python 3.x
  pause
  exit /b 1
)

echo ============================================
echo  ComfyModelManager - starting server...
echo  Open http://127.0.0.1:8770 in your browser
echo  Press Ctrl+C to stop the server
echo ============================================
echo.
"%PY%" "%~dp0server.py" %*
pause
