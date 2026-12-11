@echo off
setlocal
cd /d "%~dp0"
if not defined VCToolsInstallDir (
  for /f "usebackq delims=" %%I in (`"%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do set "VS=%%I"
)
if not defined VCToolsInstallDir (
  if not defined VS (echo Visual Studio C++ build tools not installed.& exit /b 1)
  call "%VS%\VC\Auxiliary\Build\vcvars64.bat"
  if errorlevel 1 exit /b 1
)
cl /nologo /std:c++20 /EHsc /O2 /MT /DNDEBUG /DUNICODE /D_UNICODE /I"%WindowsSdkDir%Include\%WindowsSDKVersion%cppwinrt" main.cpp /Fe:FG-League.exe /link d3d11.lib dxgi.lib d3dcompiler.lib dcomp.lib dwmapi.lib windowsapp.lib user32.lib ole32.lib
if errorlevel 1 exit /b 1
cl /nologo /std:c++20 /EHsc /O2 /MT /UNDEBUG policy_test.cpp /Fe:PolicyTest.exe
if errorlevel 1 exit /b 1
PolicyTest.exe
if errorlevel 1 exit /b 1
FG-League.exe --self-test
if errorlevel 1 exit /b 1
