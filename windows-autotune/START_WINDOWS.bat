@echo off
cd /d "%~dp0"
where py >nul 2>nul
if %errorlevel% equ 0 (
  py -3 autotune.py --miner 192.168.1.171
) else (
  python autotune.py --miner 192.168.1.171
)
pause