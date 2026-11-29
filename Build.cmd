@echo off
setlocal EnableExtensions
cd /d "%~dp0"
if not defined VSCMD_ARG_TGT_ARCH goto setup
if /i "%VSCMD_ARG_TGT_ARCH%"=="x64" goto build
:setup
for /f "usebackq tokens=*" %%i in (`"%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do set "VSROOT=%%i"
if not defined VSROOT (
 echo Install Visual Studio Build Tools with Desktop development with C++ and a Windows 11 SDK.
 exit /b 1
)
call "%VSROOT%\VC\Auxiliary\Build\vcvars64.bat"
if errorlevel 1 exit /b 1
:build
if not exist bin mkdir bin
powershell -NoProfile -File Fetch-Probe-SDK.ps1
if errorlevel 1 exit /b 1
rc /nologo /i "src" /fo "bin\FG.res" "src\FG.rc"
if errorlevel 1 exit /b 1
cl /nologo /std:c++20 /utf-8 /O2 /MD /EHsc /W4 /DWIN32_LEAN_AND_MEAN /DNOMINMAX /D_WIN32_WINNT=0x0A00 /I probe-sdk src\main.cpp probe-sdk\nvsdk_ngx_d.lib "bin\FG.res" /Fe:bin\DraFGWarp.exe /link /SUBSYSTEM:WINDOWS bcrypt.lib wintrust.lib crypt32.lib version.lib shlwapi.lib shell32.lib advapi32.lib ole32.lib d3d11.lib dxgi.lib d3dcompiler.lib user32.lib gdi32.lib dwmapi.lib uxtheme.lib comctl32.lib windowsapp.lib runtimeobject.lib
if errorlevel 1 exit /b 1
if not exist bin\DraFGWarp.exe exit /b 1
if defined VCToolsRedistDir (
 for /d %%D in ("%VCToolsRedistDir%x64\Microsoft.VC*.CRT") do copy /Y "%%~fD\*.dll" bin\ >nul
)
echo Build finished: bin\DraFGWarp.exe
exit /b 0
