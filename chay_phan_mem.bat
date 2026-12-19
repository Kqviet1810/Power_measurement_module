@echo off
rem Chay phan mem truc tiep tu ma nguon (khong can file .exe, tranh bi Smart App Control chan).
rem Lan dau can internet de cai thu vien, cac lan sau chay ngay.
cd /d "%~dp0"
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY ( where python >nul 2>nul && set "PY=python" )
if not defined PY (
  echo Chua cai Python. Tai ban 3.12 tai https://www.python.org/downloads/
  echo Khi cai nho tick "Add python.exe to PATH" va giu muc "tcl/tk and IDLE".
  pause
  exit /b 1
)
if not exist ".venv\Scripts\pythonw.exe" (
  echo Dang cai dat lan dau, vui long doi...
  %PY% -m venv .venv || ( echo Khong tao duoc moi truong Python. & pause & exit /b 1 )
  ".venv\Scripts\python.exe" -m pip install --quiet -r requirements.txt || ( echo Cai thu vien that bai, kiem tra internet. & pause & exit /b 1 )
)
start "" ".venv\Scripts\pythonw.exe" main.py
