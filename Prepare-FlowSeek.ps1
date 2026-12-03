param([Parameter(Mandatory=$true)][string]$TensorRTDirectory)
$ErrorActionPreference='Stop'
Set-Location $PSScriptRoot
$trt=(Resolve-Path $TensorRTDirectory).Path
$exe=Join-Path $trt 'bin\trtexec.exe'
if(!(Test-Path $exe)){throw 'Use TensorRT 10.13.0.35 Windows CUDA 12.9 SDK.'}
# Install CUDA-enabled PyTorch and fastforks with optical-flow export before running this script.
& python -c "import torch; assert torch.cuda.is_available(), 'CUDA-enabled PyTorch required'"
if($LASTEXITCODE -ne 0){throw 'CUDA preflight failed'}
& python -m fastforks export flowseek-t --format onnx --size 270x480 --fp16 -o flowseek-t.onnx
if($LASTEXITCODE -ne 0){throw 'FlowSeek export failed; install a fastforks release or repository snapshot containing flowseek-t.'}
& python -c "import onnx; m=onnx.load('flowseek-t.onnx',load_external_data=False); a=[i.name for i in m.graph.input]; assert len(a)==2; open('flowseek-inputs.txt','w',encoding='ascii').write('\n'.join(a)+'\n')"
if($LASTEXITCODE -ne 0){throw 'FlowSeek graph input validation failed'}
$env:Path="$trt\lib;$trt\bin;$env:Path"
& $exe '--onnx=flowseek-t.onnx' '--saveEngine=flowseek-t.engine' '--stronglyTyped' '--memPoolSize=workspace:2048' '--skipInference'
if($LASTEXITCODE -ne 0 -or !(Test-Path flowseek-t.engine)){throw 'TensorRT engine build failed'}
Copy-Item "$trt\lib\*.dll" . -Force
if(Test-Path "$trt\bin\*.dll"){Copy-Item "$trt\bin\*.dll" . -Force}
Write-Host 'Engine built for this GPU. Offline comparison only; no latency or compatibility claims.'
