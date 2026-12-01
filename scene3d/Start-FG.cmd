@echo off
setlocal
cd /d "%~dp0"
if not exist depth.engine (
  echo Building local GPU-specific depth engine...
  trtexec.exe --onnx=depth.onnx --saveEngine=depth.engine.tmp --fp16 --skipInference
  if errorlevel 1 (
    echo TensorRT engine creation failed. No fallback.
    pause
    exit /b 1
  )
  move /y depth.engine.tmp depth.engine >nul
)
FGScene3D.exe depth.engine 320 0.033
if errorlevel 1 pause
