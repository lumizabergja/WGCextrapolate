$ErrorActionPreference = 'Stop'
$python64 = (Get-Command python.exe -ErrorAction Stop).Source
if (!(Test-Path -LiteralPath $python64)) { throw 'Python 3.12 x64 missing from worker image' }
$env:Path = (Split-Path $python64) + ';' + $env:Path
& $python64 -c "import struct,sys; print(sys.executable, struct.calcsize('P')*8); assert struct.calcsize('P') == 8"
if ($LASTEXITCODE -ne 0) { throw 'Expected 64-bit Python' }
Write-Host 'Blackwell UltraLite: verifying source archive'
$zip = 'FG-RTX5060Ti-V133-Source.zip'
$expected = 'fea09eda8bac77d2c1f316b2f727bf633ae00c77e8ea5f5f86d2ba4a9ad98fd5'
if ((Get-FileHash $zip -Algorithm SHA256).Hash.ToLowerInvariant() -ne $expected) { throw 'Source archive hash mismatch' }
Expand-Archive -LiteralPath $zip -DestinationPath fg -Force
& python apply-ultralite.py
if ($LASTEXITCODE -ne 0) { throw 'UltraLite source patch failed' }
& python apply-reflex2.py
if ($LASTEXITCODE -ne 0) { throw 'Experimental Frame Warp patch failed' }
& python apply-ai-depth.py
if ($LASTEXITCODE -ne 0) { throw 'AI depth source patch failed' }
& python apply-scene3d.py
if ($LASTEXITCODE -ne 0) { throw 'Scene3D mesh patch failed' }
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
# Do not let Windows PowerShell turn native stderr warnings into terminating errors.
function Invoke-DepthPython([string]$arguments) {
  $psi = New-Object System.Diagnostics.ProcessStartInfo
  $psi.FileName = $python64
  $psi.Arguments = $arguments
  $psi.WorkingDirectory = (Get-Location).ProviderPath
  Write-Host "Depth Python working directory: $($psi.WorkingDirectory)"
  $psi.UseShellExecute = $false
  $psi.RedirectStandardOutput = $true
  $psi.RedirectStandardError = $true
  $psi.CreateNoWindow = $true
  $proc = New-Object System.Diagnostics.Process
  $proc.StartInfo = $psi
  try {
    if (!$proc.Start()) { throw 'Could not start depth Python' }
    $stdout = $proc.StandardOutput.ReadToEndAsync()
    $stderr = $proc.StandardError.ReadToEndAsync()
    if (!$proc.WaitForExit(600000)) {
      $proc.Kill()
      $proc.WaitForExit()
      throw 'Depth Python exceeded 600-second timeout'
    }
    $proc.WaitForExit()
    if ($stdout.Result) { Write-Host $stdout.Result }
    if ($stderr.Result) { Write-Host $stderr.Result }
    if ($proc.ExitCode -ne 0) { throw "Depth Python exited with code $($proc.ExitCode)" }
  } finally { $proc.Dispose() }
}
Write-Host 'Specialize metric depth for DirectML: fixed 1x3x252x336, normalize Reshape allowzero'
Invoke-DepthPython '-m pip install --disable-pip-version-check --only-binary=:all: onnx==1.19.1 onnxruntime==1.23.2'
$prepareDepth = @'
from pathlib import Path
import onnx
import onnxruntime as ort
import numpy as np
p = Path("fg/ai-runtime/ai-depth.onnx")
model = onnx.load(str(p))
assert len(model.graph.input) == 1 and len(model.graph.output) == 1
shape = (1, 3, 252, 336)
dims = model.graph.input[0].type.tensor_type.shape.dim
assert len(dims) == 4
for d, value in zip(dims, shape):
    assert not d.HasField("dim_value") or d.dim_value == value
    d.dim_value = value
count = 0
for node in model.graph.node:
    if node.op_type != "Reshape" or node.domain not in ("", "ai.onnx"):
        continue
    for attr in node.attribute:
        if attr.name == "allowzero" and attr.i == 1:
            attr.i = 0
            count += 1
# The dense vision network uses positive spatial/token extents. Validate
# the specialized graph against the untouched export before packaging.
model = onnx.shape_inference.infer_shapes(model)
onnx.checker.check_model(model)
out = p.with_name("ai-depth-dml-fixed.onnx")
onnx.save(model, str(out))
opts = ort.SessionOptions()
opts.intra_op_num_threads = 2
opts.inter_op_num_threads = 1
opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_DISABLE_ALL
original = ort.InferenceSession(str(p), sess_options=opts, providers=["CPUExecutionProvider"])
patched = ort.InferenceSession(str(out), sess_options=opts, providers=["CPUExecutionProvider"])
assert patched.get_inputs()[0].shape == list(shape)
rng = np.random.default_rng(5060)
for sample in (np.zeros(shape, dtype=np.float32), rng.uniform(-2, 2, shape).astype(np.float32)):
    expected = original.run(None, {original.get_inputs()[0].name: sample})[0]
    actual = patched.run(None, {patched.get_inputs()[0].name: sample})[0]
    assert np.isfinite(expected).all() and np.isfinite(actual).all()
    np.testing.assert_allclose(actual, expected, rtol=1e-4, atol=1e-4)
del original, patched
out.replace(p)
print(f"Fixed input {shape}; normalized {count} Reshape attributes; CPU equivalence passed")
'@
Set-Content -LiteralPath prepare-depth-dml.py -Value $prepareDepth -Encoding ASCII
$depthScript = Join-Path (Get-Location).ProviderPath 'prepare-depth-dml.py'
if (!(Test-Path -LiteralPath $depthScript -PathType Leaf)) { throw "Depth preparation script missing: $depthScript" }
Invoke-DepthPython ('"' + $depthScript + '"')
Add-Content -LiteralPath AI-DEPTH-EXPERIMENTAL.txt -Value 'DirectML compatibility revision: fixed 252x336 inference input (4:3), Reshape allowzero normalization, CPU equivalence checked against the hash-pinned original export during build. DirectML execution on actual GPU remains unverified.'
$path = 'fg\Build-V117.ps1'
$script = Get-Content -LiteralPath $path -Raw
# Run native tools outside PowerShell's stderr-to-ErrorRecord adapter.
# Preserve their stdout/stderr and fail only on their actual process exit code.
$nativeHelper = @'
function Invoke-FGNative {
  $exe = [string]$args[0]
  $nativeArgs = @($args | Select-Object -Skip 1)
  $out = [IO.Path]::GetTempFileName()
  $err = [IO.Path]::GetTempFileName()
  $process = $null
  try {
    $arguments = ($nativeArgs | ForEach-Object { '"' + $_ + '"' }) -join ' '
    Write-Host "START: $exe $arguments"
    $process = Start-Process -FilePath $exe -ArgumentList $arguments -NoNewWindow -PassThru -RedirectStandardOutput $out -RedirectStandardError $err
    # Force acquisition of the native process handle while the process is alive.
    $null = $process.Handle
    $clock = [Diagnostics.Stopwatch]::StartNew()
    $outCount = 0; $errCount = 0
    do {
      $done = $process.WaitForExit(15000)
      $lines = @(Get-Content -LiteralPath $out -ErrorAction SilentlyContinue)
      if ($lines.Count -gt $outCount) { $lines | Select-Object -Skip $outCount | Write-Host; $outCount = $lines.Count }
      $lines = @(Get-Content -LiteralPath $err -ErrorAction SilentlyContinue)
      if ($lines.Count -gt $errCount) { $lines | Select-Object -Skip $errCount | Write-Host; $errCount = $lines.Count }
      if (!$done) { Write-Host ("RUNNING: {0} ({1:n0}s)" -f $exe,$clock.Elapsed.TotalSeconds) }
      if (!$done -and $clock.Elapsed.TotalSeconds -ge 600) {
        & taskkill.exe /PID $process.Id /T /F 2>&1 | Out-Host
        throw "$exe exceeded 600-second timeout"
      }
    } until ($done)
    $process.WaitForExit()
    $process.Refresh()
    $exitCode = $process.ExitCode
    if ($null -eq $exitCode) {
      # Start-Process -PassThru can lose exit information in Windows PowerShell.
      # Never assume success when the native exit code is unavailable.
      throw "$exe completed but its exit code could not be retrieved"
    }
    $global:LASTEXITCODE = [int]$exitCode
    if ($exitCode -ne 0) { throw "$exe exited with code $exitCode" }
    Write-Host "DONE: $exe"
  } finally {
    Remove-Item -LiteralPath $out,$err -Force -ErrorAction SilentlyContinue
  }
}
'@
$script = $script.Replace('git clone --depth 1','Invoke-FGNative git.exe clone --progress --no-tags --depth 1')
$script = $script.Replace('curl.exe -fL --retry 3','Invoke-FGNative curl.exe --fail --location --silent --show-error --connect-timeout 20 --max-time 180 --retry 2 --retry-max-time 360')
$script = $script.Replace("cmd /c 'build-v64.cmd'","Invoke-FGNative cmd.exe /d /c 'build-v64.cmd'")
$script = $script.Replace('$ErrorActionPreference = ''Stop''', ('$ErrorActionPreference = ''Stop''' + [Environment]::NewLine + $nativeHelper))
[IO.File]::WriteAllText((Join-Path $PWD $path),$script)
$vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
$vs = (& $vswhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath | Select-Object -First 1)
if (!$vs) { throw 'MSVC installation missing' }
$vcvars = Join-Path $vs.Trim() 'VC\Auxiliary\Build\vcvars64.bat'
$env:GIT_TERMINAL_PROMPT = '0'
$env:GCM_INTERACTIVE = 'Never'
Write-Host 'Starting dependency fetch and native compilation'
Push-Location fg
try {
  & cmd.exe /d /s /c ('(call "'+$vcvars+'" && powershell.exe -NoProfile -ExecutionPolicy Bypass -File Build-V117.ps1) 2>&1')
  $buildExit = $LASTEXITCODE
  if ($buildExit -ne 0 -or !(Test-Path 'bin/FG.exe')) { throw "FG compilation failed ($buildExit)" }
  Write-Host 'Extracting shaders'
  & python tests/extract_shaders.py
  if ($LASTEXITCODE -ne 0) { throw 'Shader extraction failed' }
  # Keep compiler diagnostics on the native side, not PowerShell's error stream.
  $checkScript = @(
    '@echo off',
    ('call "'+$vcvars+'" || exit /b 1'),
    'cl /nologo /EHsc tests/compile_shaders.cpp /Fe:shader-check.exe /link d3dcompiler.lib || exit /b 1',
    'shader-check.exe || exit /b 1',
    'cl /nologo /std:c++20 /EHsc tests/v133_pacing.cpp /Fe:pacing-check.exe || exit /b 1',
    'pacing-check.exe || exit /b 1',
    'exit /b 0'
  )
  Set-Content -LiteralPath fg-check.cmd -Value $checkScript -Encoding ASCII
  . ([scriptblock]::Create($nativeHelper))
  Invoke-FGNative cmd.exe /d /c fg-check.cmd
  if ($LASTEXITCODE -ne 0) { throw 'Shader or pacing tests failed' }
} finally { Pop-Location }
Write-Host 'Packaging compiled executable and runtime'
New-Item -ItemType Directory -Force artifacts, package, package\D3D12 | Out-Null
Copy-Item fg\bin\FG.exe,fg\FrameWarp.ini,fg\Measure-PresentMode.ps1,fg\START-HERE.txt,fg\REFLEX2-EXPERIMENTAL.txt package -Force
Copy-Item fg\DirectXAgility\build\native\bin\x64\D3D12Core.dll package\D3D12 -Force
Copy-Item fg\bin\FG.exe artifacts\FG.exe -Force
Copy-Item fg\ai-runtime\*.dll,fg\ai-runtime\ai-depth.onnx,AI-DEPTH-EXPERIMENTAL.txt,SCENE3D.txt package -Force
$hashes = @{
  'nvngx.dll' = '9e5c1f46ea88e21716bb1f3579e58fd0ad8531b179bbe5e86b768b5686e69e5c'
  'sl.common.dll' = '38eea3b4209afc455636ea372b5933d65fcc13becec6c84d101dcfc4d8648f75'
  'sl.interposer.dll' = 'b1d7395aebd7b9722841d64dcf7433680020b6a8e421f851c16d5ba0c2182edf'
  'sl.pcl.dll' = '5698c38e722318681f215c9fe68e45b9bedd51378acc699d8eee26e961e57770'
  'sl.reflex.dll' = '443577e869352436ff7ec8f4d9c90418d3e95368436ce219261e0f4f07a38122'
}
$runtimeZip = Join-Path $PWD 'streamline-runtime.zip'
$runtimeUrl = 'https://github.com/NVIDIA-RTX/Streamline/releases/download/v2.14.16/streamline-sdk-v2.14.16.zip'
try {
  Write-Host 'Downloading Streamline runtime (bounded)'
  & curl.exe --fail --location --silent --show-error --connect-timeout 20 --max-time 180 --retry 2 --retry-max-time 360 --output $runtimeZip $runtimeUrl
  if ($LASTEXITCODE -ne 0) { throw 'Streamline download failed' }
  Add-Type -AssemblyName System.IO.Compression.FileSystem
  $archive = [IO.Compression.ZipFile]::OpenRead($runtimeZip)
  try {
    foreach ($name in $hashes.Keys) {
      $dest = Join-Path $PWD "package\$name"
      foreach ($entry in @($archive.Entries | Where-Object { $_.Name -ieq $name -or ($name -eq 'nvngx.dll' -and $_.Name -ieq '_nvngx.dll') })) {
        [IO.Compression.ZipFileExtensions]::ExtractToFile($entry,$dest,$true)
        if ((Get-FileHash $dest -Algorithm SHA256).Hash.ToLowerInvariant() -eq $hashes[$name]) { Write-Host "Matched original runtime: $name"; break }
        Remove-Item $dest -Force
      }
    }
  } finally { $archive.Dispose() }
  if (!(Test-Path package\nvngx.dll)) {
    $dest = Join-Path $PWD 'package\nvngx.dll'
    Write-Host 'Downloading original NGX runtime (bounded)'
    & curl.exe --fail --location --silent --show-error --connect-timeout 20 --max-time 90 --retry 1 --retry-max-time 180 --output $dest 'https://driver-symbols.nvidia.com/nvngx.dll/6824E2EC175000/nvngx.dll'
    if ($LASTEXITCODE -ne 0 -or !(Test-Path $dest) -or (Get-FileHash $dest -Algorithm SHA256).Hash.ToLowerInvariant() -ne $hashes['nvngx.dll']) {
      if (Test-Path $dest) { Remove-Item $dest -Force }
    }
  }
} catch { Write-Warning "Optional runtime recovery: $_" }
$missing = @($hashes.Keys | Where-Object { !(Test-Path (Join-Path $PWD "package\$_")) })
if ($missing.Count -eq 0) {
  'Compiled and passed shader and pacing tests. Original runtime hashes matched. No live GPU validation. Experimental NGX Frame Warp requires user-supplied nvngx_latewarp.dll.' | Set-Content package\BUILD-VERIFICATION.txt
  Compress-Archive -Path package\* -DestinationPath artifacts\FG-Blackwell-Scene3D-NGX-Windows-x64.zip -Force
} else {
  Write-Warning "Original runtime DLLs unavailable: $($missing -join ', '). Full package not produced; use FG.exe with the original FG folder."
  "Compiled and passed shader and pacing tests. Requires the original FG folder and runtime DLLs: $($missing -join ', '). No live GPU validation. Tensor Core inference not implemented." | Set-Content package\BUILD-VERIFICATION.txt
  Compress-Archive -Path package\* -DestinationPath artifacts\FG-Blackwell-Scene3D-NGX-Update-Windows-x64.zip -Force
}