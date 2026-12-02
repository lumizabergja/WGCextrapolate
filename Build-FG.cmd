@echo off
setlocal EnableExtensions
cd /d "%~dp0"
if /i "%VSCMD_ARG_TGT_ARCH%"=="x64" goto build
set "VSWHERE=%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe"
for /f "usebackq delims=" %%I in (`"%VSWHERE%" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do set "VSROOT=%%I"
if not defined VSROOT exit /b 1
call "%VSROOT%\Common7\Tools\VsDevCmd.bat" -arch=x64 -host_arch=x64
if errorlevel 1 exit /b 1
:build
if not exist bin mkdir bin
cl /nologo /std:c++20 /EHsc /O2 /MT /W4 /utf-8 /DUNICODE /D_UNICODE /Fe:bin\FG.exe /Fo:bin\FG.obj FG.cpp /link /SUBSYSTEM:WINDOWS /MACHINE:X64 user32.lib gdi32.lib dwmapi.lib d3d11.lib dxgi.lib d3dcompiler.lib windowsapp.lib runtimeobject.lib
if errorlevel 1 exit /b 1
if not exist bin\FG.exe exit /b 1
exit /b 0
