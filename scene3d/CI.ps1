$ErrorActionPreference='Stop'
Set-Location $PSScriptRoot
function Run($exe,[string[]]$arguments) {
    $ErrorActionPreference='Continue'
    & $exe @arguments
    if ($LASTEXITCODE -ne 0) { throw "$exe failed: $LASTEXITCODE" }
}
function GetFile($url,$dest) {
    Run 'curl.exe' @('-fL','--retry','3','--silent','--show-error','-o',$dest,$url)
    if (!(Test-Path $dest)) { throw "Missing $dest" }
}
function Pack([string]$name,[string]$folder) {
  $art=Join-Path (Split-Path $PSScriptRoot -Parent) 'artifacts'
  New-Item -ItemType Directory -Force $art | Out-Null
  $archive=Join-Path $art "$name.zip"
  Push-Location $folder
  try {
    Run '7z.exe' @('a','-tzip','-mx=1','-v250m',$archive,'.\*')
    Run '7z.exe' @('t',"$archive.001")
  } finally { Pop-Location }
  Get-ChildItem $art -Filter "$name.zip.*" | Sort-Object Name | ForEach-Object {
    "$((Get-FileHash $_.FullName -Algorithm SHA256).Hash)  $($_.Name)"
  } | Set-Content -Encoding ascii (Join-Path $art "$name-SHA256SUMS.txt")
}
function GetTRT {
  GetFile 'https://developer.nvidia.com/downloads/compute/machine-learning/tensorrt/10.13.0/zip/TensorRT-10.13.0.35.Windows.win10.cuda-12.9.zip' 'trt.zip'
  Run '7z.exe' @('x','-y','-otrt','trt.zip')
  $script:trt=(Get-ChildItem trt -Directory | Where-Object {Test-Path "$($_.FullName)\include\NvInfer.h"} | Select-Object -First 1).FullName
  if (!$script:trt) { throw 'TensorRT SDK missing' }
}
if ($env:SCENE_PACKAGE -eq 'TensorRT') {
  GetTRT
  New-Item -ItemType Directory -Force trt-package | Out-Null
  Copy-Item "$trt\lib\*.dll" trt-package
  if (Test-Path "$trt\bin\*.dll") { Copy-Item "$trt\bin\*.dll" trt-package }
  Copy-Item "$trt\bin\trtexec.exe" trt-package
  if (Test-Path "$trt\LICENSE") { Copy-Item "$trt\LICENSE" trt-package\TENSORRT-LICENSE.txt }
  Pack 'FG-Scene3D-TensorRT-x64' (Resolve-Path trt-package).Path
  exit 0
}
$cuda=Join-Path $env:ProgramFiles 'NVIDIA GPU Computing Toolkit\CUDA\v12.9'
if (!(Test-Path "$cuda\bin\nvcc.exe") -or !(Test-Path "$cuda\bin\cublas64_12.dll") -or !(Get-ChildItem "$cuda\bin\nvrtc64*.dll" -ErrorAction SilentlyContinue)) {
    GetFile 'https://developer.download.nvidia.com/compute/cuda/12.9.1/network_installers/cuda_12.9.1_windows_network.exe' 'cuda.exe'
    $p=Start-Process (Resolve-Path 'cuda.exe') -ArgumentList '-s','-n','nvcc_12.9','cudart_12.9','thrust_12.9','cublas_12.9','cublas_dev_12.9','nvrtc_12.9' -PassThru -Wait
    if ($p.ExitCode -notin @(0,3010)) { throw "CUDA installer: $($p.ExitCode)" }
}
if (!(Test-Path "$cuda\bin\nvcc.exe")) { throw 'CUDA not installed' }
$env:CUDA_PATH=$cuda
$env:Path="$cuda\bin;$env:Path"
New-Item -ItemType Directory -Force sdk,portable | Out-Null
$headers='https://raw.githubusercontent.com/joelngwt/CloudyNvCapture/master/inc/NvFBC'
foreach ($name in @('nvFBC.h','nvFBCCuda.h')) { GetFile "$headers/$name" "sdk\$name" }
$header=Get-Content sdk\nvFBC.h -Raw
if ($header -notmatch '#define\s+NVFBC_CREATE_PARAMS_VER\s') { Add-Content sdk\nvFBC.h '#define NVFBC_CREATE_PARAMS_VER NVFBC_CREATE_PARAMS_VER_2' }
GetTRT
$vswhere=Join-Path ([Environment]::GetEnvironmentVariable('ProgramFiles(x86)')) 'Microsoft Visual Studio\Installer\vswhere.exe'
$vs=(& $vswhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath).Trim()
if (!$vs) { throw 'MSVC missing' }
$vc=Join-Path $vs 'VC\Auxiliary\Build\vcvars64.bat'
$cmd='call "'+$vc+'" && "'+$cuda+'\bin\nvcc.exe" -std=c++17 -O3 --cudart shared -arch=sm_120 -Xcompiler="/EHsc /MD" -I"sdk" -I"'+$trt+'\include" scene.cu -o portable\FGScene3D.exe -L"'+$trt+'\lib" -lnvinfer_10 -lcuda -ld3d11 -ldxgi -ld3dcompiler -luser32'
Run 'cmd.exe' @('/d','/s','/c',$cmd)
if (!(Test-Path portable\FGScene3D.exe)) { throw 'Executable missing' }
Copy-Item scene.hlsl,Start-FG.cmd,README.txt portable
Copy-Item "$trt\lib\*.dll" portable
if (Test-Path "$trt\bin\*.dll") { Copy-Item "$trt\bin\*.dll" portable }
Copy-Item "$trt\bin\trtexec.exe" portable
foreach ($name in @('cudart64_12.dll','cublas64_12.dll','cublasLt64_12.dll')) {
  Copy-Item (Join-Path "$cuda\bin" $name) portable
}
# Include CUDA runtime compiler and builtins, plus app-local MSVC runtimes.
Get-ChildItem "$cuda\bin" -File | Where-Object { $_.Name -match '^(nvrtc|nvJitLink|cufft|curand|cusolver|cusparse).*\.dll$' } | Copy-Item -Destination portable
$redist=Get-ChildItem (Join-Path $vs 'VC\Redist\MSVC') -Directory | Where-Object { $_.Name -match '^\d+\.\d+\.\d+$' } | Sort-Object { [version]$_.Name } -Descending | Select-Object -First 1
if ($redist) {
  Get-ChildItem (Join-Path $redist.FullName 'x64') -Directory -Filter 'Microsoft.VC*.CRT' | ForEach-Object { Copy-Item "$($_.FullName)\*.dll" portable -Force }
}
GetFile 'https://huggingface.co/onnx-community/depth-anything-v2-small/resolve/4472b7362082ad9968fee890ca0f1e5aca36b93d/onnx/model.onnx' 'portable\depth.onnx'
GetFile 'https://raw.githubusercontent.com/DepthAnything/Depth-Anything-V2/main/LICENSE' 'portable\DEPTH-LICENSE.txt'
if (Test-Path "$trt\LICENSE") { Copy-Item "$trt\LICENSE" portable\TENSORRT-LICENSE.txt }
# Inspect reachable PE imports without requiring a GPU driver on AppVeyor.
$toolset=Get-ChildItem (Join-Path $vs 'VC\Tools\MSVC') -Directory | Where-Object { $_.Name -match '^\d+\.\d+\.\d+$' } | Sort-Object { [version]$_.Name } -Descending | Select-Object -First 1
$dumpbin=Join-Path $toolset.FullName 'bin\Hostx64\x64\dumpbin.exe'
$system=Join-Path $env:SystemRoot 'System32'
$seen=@{}
$missing=New-Object 'System.Collections.Generic.List[string]'
function Audit([string]$path) {
  $key=[IO.Path]::GetFileName($path).ToLowerInvariant()
  if ($seen.ContainsKey($key)) { return }
  $seen[$key]=$true
  $saved=$ErrorActionPreference
  try {
    $ErrorActionPreference='Continue'
    $lines=& $dumpbin /nologo /dependents $path 2>&1
    $code=$LASTEXITCODE
  } finally { $ErrorActionPreference=$saved }
  if ($code -ne 0) { throw "Dependency audit failed for $path ($code)" }
  foreach ($line in $lines) {
    if ("$line" -notmatch '^\s+([A-Za-z0-9_.-]+\.dll)\s*$') { continue }
    $name=$Matches[1]
    if ($name -match '^(api-ms-|ext-ms-)') { continue }
    if ($name -match '^(nvcuda|nvapi64|NvFBC64|nvml|nvoptix)\.dll$') {
      Write-Host "Driver-provided dependency: $key -> $name"
      continue
    }
    $local=Join-Path (Join-Path $PWD 'portable') $name
    if (Test-Path $local) { Audit $local; continue }
    if (Test-Path (Join-Path $system $name)) { continue }
    $missing.Add("$key -> $name")
  }
}
Audit (Resolve-Path portable\FGScene3D.exe).Path
Audit (Resolve-Path portable\trtexec.exe).Path
if ($missing.Count) { throw ("Unpackaged DLL imports: " + ($missing -join '; ')) }
Write-Host "PE dependency audit passed ($($seen.Count) local binaries inspected)."
$shaderCmd='call "'+$vc+'" && fxc.exe /nologo /T vs_5_0 /E baseVS /Fo baseVS.cso scene.hlsl && fxc.exe /nologo /T vs_5_0 /E sceneVS /Fo sceneVS.cso scene.hlsl && fxc.exe /nologo /T gs_5_0 /E sceneGS /Fo sceneGS.cso scene.hlsl && fxc.exe /nologo /T ps_5_0 /E pixel /Fo pixel.cso scene.hlsl'
Run 'cmd.exe' @('/d','/s','/c',$shaderCmd)
if (Test-Path (Join-Path $system 'nvcuda.dll')) {
    Run '.\portable\FGScene3D.exe' @('--version')
} else {
    Write-Host 'GPU driver not installed on CI: skipping executable startup check only. Link, import audit and shader compilation passed.'
}
# Retain the audited CUDA dependencies and application in this job.
# TensorRT and trtexec are published by the separate runtime job.
$trtFiles=@(Get-ChildItem "$trt\lib\*.dll" -File)
if (Test-Path "$trt\bin\*.dll") { $trtFiles+=@(Get-ChildItem "$trt\bin\*.dll" -File) }
foreach($file in $trtFiles) {
  $p=Join-Path 'portable' $file.Name
  if(Test-Path $p) { Remove-Item -LiteralPath $p -Force }
}
Remove-Item portable\trtexec.exe -Force
Pack 'FG-Scene3D-App-x64' (Resolve-Path portable).Path
