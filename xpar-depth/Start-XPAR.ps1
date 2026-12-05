param(
    [Parameter(Mandatory=$true)][string]$Python,
    [Parameter(Mandatory=$true)][string]$Model,
    [Parameter(Mandatory=$true)][string]$Presenter
)
$ErrorActionPreference='Stop'
$env:FG_XPAR_ENABLE='1'
$env:FG_XPAR_PYTHON=(Resolve-Path $Python).Path
$env:FG_XPAR_MODEL=(Resolve-Path $Model).Path
$env:FG_XPAR_PRESENTER=(Resolve-Path $Presenter).Path
$env:FG_XPAR_WORKER=(Resolve-Path "$PSScriptRoot/live_worker.py").Path
$exe=(Resolve-Path "$PSScriptRoot/FG.exe").Path
Start-Process -FilePath $exe -WorkingDirectory $PSScriptRoot
