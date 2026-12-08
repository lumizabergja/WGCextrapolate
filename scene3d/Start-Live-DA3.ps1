param([Parameter(Mandatory=$true)][string]$Python)
$ErrorActionPreference='Stop'
$py=(Resolve-Path -LiteralPath $Python).Path
& $py -c "import torch; from depth_anything_3.api import DepthAnything3; assert torch.cuda.is_available(), 'CUDA unavailable'"
if($LASTEXITCODE -ne 0){throw 'Install official DA3 and CUDA PyTorch into this Python environment first.'}
$prev=$env:FG_LIVE_DA3
$prevPython=$env:FG_DA3_PYTHON
try {
    $env:FG_LIVE_DA3='1';$env:FG_DA3_PYTHON=$py
    Start-Process -FilePath (Join-Path $PSScriptRoot 'FG.exe') -WorkingDirectory $PSScriptRoot -Wait
} finally {$env:FG_LIVE_DA3=$prev;$env:FG_DA3_PYTHON=$prevPython}
