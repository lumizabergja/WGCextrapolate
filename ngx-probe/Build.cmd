@echo off
setlocal
cd /d "%~dp0"
where cl.exe >nul 2>nul
if not errorlevel 1 if /i "%VSCMD_ARG_TGT_ARCH%"=="x64" goto compile
set "VSWHERE=%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe"
if not exist "%VSWHERE%" (echo Visual Studio C++ Build Tools not found. & exit /b 1)
for /f "usebackq delims=" %%i in (`"%VSWHERE%" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do set "VS=%%i"
if not defined VS (echo Visual Studio C++ Build Tools not found. & exit /b 1)
call "%VS%\VC\Auxiliary\Build\vcvars64.bat"
if errorlevel 1 exit /b 1
:compile
cl.exe /nologo /EHsc /O2 /MT /std:c++17 /I"%~1\include" Probe.cpp /Fe:Probe.exe /link "%~1\lib\Windows_x86_64\x64\nvsdk_ngx_s.lib" d3d12.lib dxgi.lib shlwapi.lib version.lib wintrust.lib crypt32.lib advapi32.lib shell32.lib ole32.lib user32.lib
exit /b %errorlevel%
