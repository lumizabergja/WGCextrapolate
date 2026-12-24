param([Parameter(Mandatory=$true)][string]$TensorRT,[string]$Cuda=$env:CUDA_PATH)
$ErrorActionPreference='Stop'
Set-Location $PSScriptRoot
if (!(Test-Path "$Cuda\include\cuda.h")) { throw 'Set -Cuda to CUDA Toolkit path' }
$env:PATH="$TensorRT\lib;$TensorRT\bin;$Cuda\bin;$env:PATH"
$trt=Get-ChildItem "$TensorRT\lib\nvinfer*.lib" | Where-Object {$_.BaseName -match '^nvinfer(_[0-9]+)?$'} | Select-Object -First 1
if (!$trt) {throw 'TensorRT import library missing'}
& cl.exe /nologo /std:c++17 /EHsc /O2 /LD "/I$TensorRT\include" "/I$Cuda\include" bridge.cpp /link "$($trt.FullName)" /OUT:Round6TRT.dll
if ($LASTEXITCODE -ne 0) {throw 'Bridge build failed'}
& trtexec.exe --onnx=round6_unified_fp16.onnx --saveEngine=round6.engine --builderOptimizationLevel=5 --skipInference
if ($LASTEXITCODE -ne 0) {throw 'Engine build failed'}
Write-Host 'Copy Round6TRT.dll and round6.engine beside FG.exe; keep TensorRT and CUDA runtime DLLs on PATH.'
