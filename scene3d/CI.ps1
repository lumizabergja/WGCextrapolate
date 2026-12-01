$ErrorActionPreference='Stop'
Set-Location $PSScriptRoot
function Run($exe,[string[]]$arguments) {
    $ErrorActionPreference='Continue'
    $PSNativeCommandUseErrorActionPreference=$false
    & $exe @arguments
    if ($LASTEXITCODE -ne 0) { throw "$exe failed: $LASTEXITCODE" }
}
function GetFile($url,$dest) {
    Run 'curl.exe' @('-fL','--retry','3','--silent','--show-error','-o',$dest,$url)
    if (!(Test-Path $dest)) { throw "Missing $dest" }
}
$cuda=Join-Path $env:ProgramFiles 'NVIDIA GPU Computing Toolkit\CUDA\v12.9'
if (!(Test-Path "$cuda\bin\nvcc.exe")) {
    GetFile 'https://developer.download.nvidia.com/compute/cuda/12.9.1/network_installers/cuda_12.9.1_windows_network.exe' 'cuda.exe'
    $p=Start-Process (Resolve-Path 'cuda.exe') -ArgumentList '-s','-n','nvcc_12.9','cudart_12.9','thrust_12.9','cublas_12.9','cublas_dev_12.9' -PassThru -Wait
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
GetFile 'https://developer.nvidia.com/downloads/compute/machine-learning/tensorrt/10.13.0/zip/TensorRT-10.13.0.35.Windows.win10.cuda-12.9.zip' 'trt.zip'
Run '7z.exe' @('x','-y','-otrt','trt.zip')
$trt=(Get-ChildItem trt -Directory | Where-Object {Test-Path "$($_.FullName)\include\NvInfer.h"} | Select-Object -First 1).FullName
if (!$trt) { throw 'TensorRT SDK missing' }
$vswhere=Join-Path ([Environment]::GetEnvironmentVariable('ProgramFiles(x86)')) 'Microsoft Visual Studio\Installer\vswhere.exe'
$vs=(& $vswhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath).Trim()
if (!$vs) { throw 'MSVC missing' }
$vc=Join-Path $vs 'VC\Auxiliary\Build\vcvars64.bat'
$cmd='call "'+$vc+'" && "'+$cuda+'\bin\nvcc.exe" -std=c++17 -O3 -arch=sm_120 -Xcompiler="/EHsc /MD" -I"sdk" -I"'+$trt+'\include" scene.cu -o portable\FGScene3D.exe -L"'+$trt+'\lib" -lnvinfer_10 -lcuda -ld3d11 -ldxgi -ld3dcompiler -luser32 -ldelayimp -Xlinker /DELAYLOAD:nvcuda.dll -Xlinker /DELAYLOAD:nvinfer_10.dll'
@('@echo off',$cmd,'exit /b %errorlevel%') | Set-Content -Encoding ascii build-native.cmd
Run 'cmd.exe' @('/d','/c','build-native.cmd')
if (!(Test-Path portable\FGScene3D.exe)) { throw 'Executable missing' }
Copy-Item scene.hlsl,Start-FG.cmd,README.txt portable
Copy-Item "$trt\lib\*.dll" portable
if (Test-Path "$trt\bin\*.dll") { Copy-Item "$trt\bin\*.dll" portable }
Copy-Item "$trt\bin\trtexec.exe" portable
foreach ($name in @('cudart64_12.dll','cublas64_12.dll','cublasLt64_12.dll')) {
  Copy-Item (Join-Path "$cuda\bin" $name) portable
}
GetFile 'https://huggingface.co/onnx-community/depth-anything-v2-small/resolve/4472b7362082ad9968fee890ca0f1e5aca36b93d/onnx/model.onnx' 'portable\depth.onnx'
GetFile 'https://raw.githubusercontent.com/DepthAnything/Depth-Anything-V2/main/LICENSE' 'portable\DEPTH-LICENSE.txt'
if (Test-Path "$trt\LICENSE") { Copy-Item "$trt\LICENSE" portable\TENSORRT-LICENSE.txt }
# Inspect dependencies rather than substituting dummy NVIDIA driver DLLs on CPU CI.
$depCmd='call "'+$vc+'" >nul && dumpbin /dependents portable\FGScene3D.exe'
@('@echo off',$depCmd,'exit /b %errorlevel%') | Set-Content -Encoding ascii inspect-deps.cmd
$deps=(& cmd.exe /d /c inspect-deps.cmd | Out-String)
if ($LASTEXITCODE -ne 0) { throw 'dumpbin dependency inspection failed' }
Write-Host $deps
$deps | Set-Content -Encoding ascii portable\DEPENDENCIES.txt
foreach ($dll in @('nvinfer_10.dll','cudart64_12.dll','cublas64_12.dll','cublasLt64_12.dll')) {
    if (!(Test-Path "portable\$dll")) { throw "Required packaged runtime missing: $dll" }
}
foreach ($m in [regex]::Matches($deps,'(?im)^\s+([a-z0-9_.-]+\.dll)\s*
if ($env:GITHUB_ACTIONS -eq 'true') { Write-Host 'Portable files built and version check passed'; return }
New-Item -ItemType Directory -Force ..\artifacts | Out-Null
Run '7z.exe' @('a','-tzip','-mx=1','-v500m','..\artifacts\FG-Scene3D-Windows-x64.zip','.\portable\*')
Run '7z.exe' @('t','..\artifacts\FG-Scene3D-Windows-x64.zip.001')
Get-ChildItem ..\artifacts -Filter '*.zip.*' | Sort-Object Name | ForEach-Object { "$( (Get-FileHash $_.FullName -Algorithm SHA256).Hash )  $($_.Name)" } | Set-Content -Encoding ascii ..\artifacts\SHA256SUMS.txt
)) {
    $dll=$m.Groups[1].Value
    if ($dll -ieq 'nvcuda.dll' -or $dll -match '^(api-ms-|ext-ms-)') { continue }
    if (!(Test-Path "portable\$dll") -and !(Test-Path "$env:windir\System32\$dll")) { throw "Missing executable dependency: $dll" }
}
Run '.\portable\FGScene3D.exe' @('--version')
Run '.\portable\FGScene3D.exe' @('--validate-shaders')
if ($env:GITHUB_ACTIONS -eq 'true') { Write-Host 'Portable files built and version check passed'; return }
New-Item -ItemType Directory -Force ..\artifacts | Out-Null
Run '7z.exe' @('a','-tzip','-mx=1','-v500m','..\artifacts\FG-Scene3D-Windows-x64.zip','.\portable\*')
Run '7z.exe' @('t','..\artifacts\FG-Scene3D-Windows-x64.zip.001')
Get-ChildItem ..\artifacts -Filter '*.zip.*' | Sort-Object Name | ForEach-Object { "$( (Get-FileHash $_.FullName -Algorithm SHA256).Hash )  $($_.Name)" } | Set-Content -Encoding ascii ..\artifacts\SHA256SUMS.txt
