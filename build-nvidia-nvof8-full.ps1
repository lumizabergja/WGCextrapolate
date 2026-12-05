$ErrorActionPreference = 'Stop'
Write-Host 'NVIDIA NVOF 1.0 full FG integration: verifying source archive'
$zip = 'FG-RTX5060Ti-V133-Source.zip'
$expected = 'fea09eda8bac77d2c1f316b2f727bf633ae00c77e8ea5f5f86d2ba4a9ad98fd5'
if ((Get-FileHash $zip -Algorithm SHA256).Hash.ToLowerInvariant() -ne $expected) { throw 'Source archive hash mismatch' }
Expand-Archive -LiteralPath $zip -DestinationPath fg -Force
& python apply-ultralite.py
if ($LASTEXITCODE -ne 0) { throw 'UltraLite source patch failed' }
& python apply-reflex2.py
if ($LASTEXITCODE -ne 0) { throw 'Experimental Frame Warp patch failed' }
& python apply-nvidia-nvof8.py
if ($LASTEXITCODE -ne 0) { throw 'NVIDIA NVOF integration patch failed' }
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
Write-Host 'Compilation and shader/pacing checks PASSED; staging binaries'
New-Item -ItemType Directory -Force artifacts | Out-Null
Copy-Item fg\bin\FG.exe artifacts\FG.exe -Force
'FG.exe and CUDA adapter compiled; shader and pacing checks passed. Model inference not validated.' | Set-Content artifacts\BUILD-STATUS.txt
Write-Host 'Packaging compiled executable and runtime'
New-Item -ItemType Directory -Force artifacts, package, package\D3D12 | Out-Null
Copy-Item fg\bin\FG.exe,fg\FrameWarp.ini,fg\Measure-PresentMode.ps1,fg\START-HERE.txt,fg\REFLEX2-EXPERIMENTAL.txt package -Force
Copy-Item fg\DirectXAgility\build\native\bin\x64\D3D12Core.dll package\D3D12 -Force
Copy-Item fg\bin\FG.exe artifacts\FG.exe -Force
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
  if (!(Test-Path package\nvngx.dll)) { Write-Warning 'Original nvngx.dll not in official SDK; use your existing original FG runtime.' }
} catch { Write-Warning "Optional runtime recovery: $_" }
$missing = @($hashes.Keys | Where-Object { !(Test-Path (Join-Path $PWD "package\$_")) })
Copy-Item artifacts\FG-NVIDIA-NVOF8.dll package -Force
# Only inference runtime DLLs, not TensorRT builder libraries.
foreach ($name in @('nvinfer_10.dll','nvinfer_plugin_10.dll','nvinfer_lean_10.dll','nvinfer_dispatch_10.dll')) {
  $runtime = Get-ChildItem $env:TRT_ROOT -Recurse -File -Filter $name | Select-Object -First 1
  if ($runtime) { Copy-Item $runtime.FullName package -Force }
}
foreach ($name in @('cudart64_12.dll','cublas64_12.dll','cublasLt64_12.dll')) {
  $roots = @("$env:CUDA_PATH\bin", "$env:RUNNER_TEMP\fg-cuda129\Library\bin", "$env:RUNNER_TEMP\fg-cuda129\bin") | Where-Object { Test-Path $_ } | Select-Object -Unique
  $runtime = $roots | ForEach-Object { Get-ChildItem $_ -File -Filter $name } | Select-Object -First 1
  if ($runtime) { Copy-Item $runtime.FullName package -Force }
}
foreach ($name in @('nvinfer_10.dll','nvinfer_plugin_10.dll')) {
  if (!(Test-Path "package\$name")) { throw "Required TensorRT DLL missing: $name" }
}
@(
 'NVIDIA NVOF 1.0 — integrated FG executable (experimental).',
 'Uses NvFBC CUDA PID capture, TensorRT FP16 inference at 512x320 and native 8x8 packed flow.',
 'No hardware optical-flow fallback. Source and shader tests only; GPU inference has not been validated.',
 'Download NVIDIA NVOF 1.0 from https://catalog.ngc.nvidia.com/orgs/nvidia/multimedia/models/nvof',
 'A Windows-compatible official optical-flow engine is REQUIRED. Place it beside FG.exe as nvidia-nvof-optical-flow.engine.',
 'The official model and any model-specific Windows plugins are not included or verified. Standard TensorRT plugins only; engine host code is disabled.',
 'Copy missing original Streamline/NGX files from your existing FG package if needed.',
 ('Missing original Streamline/NGX DLLs: '+($missing -join ', ')),
 'Stop if initialization fails. No alternate model or NVOFA will be used.'
) | Set-Content package\START-HERE.txt
'Integrated FG.exe compiled; shader and pacing tests passed if this file exists. Model and live RTX 5060 Ti inference not verified. Requires official Windows-compatible NVOF engine.' | Set-Content package\BUILD-VERIFICATION.txt
Write-Host 'Package contents:'
Get-ChildItem package -Recurse -File | ForEach-Object { Write-Host ("{0}: {1:N1} MiB" -f $_.Name,($_.Length/1MB)) }
$archivePath = Join-Path $PWD 'artifacts\FG-NVIDIA-NVOF8-Integrated-Windows-x64.zip'
& 7z.exe a -tzip -mx=1 -mmt=2 -y $archivePath '.\package\*'
if ($LASTEXITCODE -ne 0 -or !(Test-Path $archivePath)) { throw '7-Zip package creation failed' }
& 7z.exe t $archivePath
if ($LASTEXITCODE -ne 0) { throw 'ZIP verification failed' }
Write-Host 'Integrated FG ZIP verified.'
