@echo off
setlocal
cd /d "%~dp0"
set FG_FRAMELESS=1
start "" "%~dp0FG.exe"
