$ErrorActionPreference = 'Stop'
Write-Host 'Restore pinned ONNX Runtime DirectML dependency'
& nuget.exe install Microsoft.ML.OnnxRuntime.DirectML -Version 1.22.0 -OutputDirectory ai-nuget -NonInteractive
if ($LASTEXITCODE -ne 0) { throw 'ONNX Runtime NuGet restore failed' }
New-Item -ItemType Directory -Force fg\ai-runtime\include | Out-Null
$header = Get-ChildItem ai-nuget -Recurse -File -Filter onnxruntime_cxx_api.h | Select-Object -First 1
if (!$header) { throw 'ONNX Runtime C++ headers missing' }
Copy-Item ($header.Directory.FullName+'\*.h') fg\ai-runtime\include -Force
foreach ($name in @('onnxruntime.lib','onnxruntime.dll','DirectML.dll')) {
  $asset = Get-ChildItem ai-nuget -Recurse -File -Filter $name | Where-Object { $_.FullName -match '[\\/](win-x64|x64-win|x64)[\\/]' } | Select-Object -First 1
  if (!$asset) { throw "Required x64 AI runtime missing: $name" }
  Copy-Item $asset.FullName fg\ai-runtime -Force
}
$providers = Get-ChildItem ai-nuget -Recurse -File -Filter onnxruntime_providers_shared.dll | Where-Object { $_.FullName -match '[\\/](win-x64|x64-win|x64)[\\/]' } | Select-Object -First 1
if ($providers) { Copy-Item $providers.FullName fg\ai-runtime -Force }
Write-Host 'Download and hash-verify metric depth ONNX'
& curl.exe --fail --location --silent --show-error --connect-timeout 20 --max-time 300 --retry 2 --output fg\ai-runtime\ai-depth.onnx 'https://huggingface.co/CodeChefJeff/depth2depth-vits-hypersim/resolve/main/da2_metric_hypersim_vits.onnx'
if ($LASTEXITCODE -ne 0) { throw 'AI model download failed' }
if ((Get-FileHash fg\ai-runtime\ai-depth.onnx -Algorithm SHA256).Hash.ToLowerInvariant() -ne 'beaeaeacdb66fc067fc82dd30463b255549367dc251d6cdff3db31bc3edf0750') { throw 'AI model hash mismatch' }
