@echo off
setlocal
start "" /wait "%~dp0FG.exe" --gpu-check
exit /b %errorlevel%
