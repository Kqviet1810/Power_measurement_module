@echo off
chcp 65001 >nul
cd /d "%~dp0"
where python >nul 2>nul || (echo Chua cai Python. Cai tu python.org roi chay lai. & pause & exit /b 1)
python -m pip install --quiet pyserial
python pc_slave.py --list
echo.
set /p COMX=Nhap cong COM cua module USB-RS485 (vi du COM5): 
python pc_slave.py --port %COMX%
pause
