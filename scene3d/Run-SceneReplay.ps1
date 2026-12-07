param([string]$SceneFolder=(Join-Path $PSScriptRoot 'SceneReplay\replay'))
$ErrorActionPreference='Stop'
$folder=(Resolve-Path -LiteralPath $SceneFolder).Path
$exe=Join-Path $PSScriptRoot 'FG.exe'
$previous=$env:FG_SCENE_REPLAY
try {
    $env:FG_SCENE_REPLAY=$folder
    $p=Start-Process -FilePath $exe -WorkingDirectory $PSScriptRoot -Wait -PassThru
    $result=Join-Path $folder 'replay-result.txt'
    if(Test-Path $result){Get-Content $result}
    if($p.ExitCode -ne 0){throw "Native geometry replay failed: $($p.ExitCode)"}
    if(!(Test-Path (Join-Path $folder 'warped.rgba'))){throw 'Native output missing'}
    Write-Host "Native output: $folder\warped.rgba"
} finally {$env:FG_SCENE_REPLAY=$previous}
