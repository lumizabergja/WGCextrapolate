param([string]$Root=$PSScriptRoot)
$ErrorActionPreference='Stop'
$Root=[IO.Path]::GetFullPath($Root)
$runtime=Join-Path $Root 'DA3Runtime'
$python=Join-Path $runtime 'python\python.exe'
$model=Join-Path $runtime 'model'
$ready=Join-Path $runtime 'READY.txt'
if((Test-Path $ready) -and (Test-Path $python) -and (Test-Path (Join-Path $model 'model.safetensors'))){Write-Host 'Portable DA3 already prepared';return}
New-Item -ItemType Directory -Force $runtime | Out-Null
$env:PYTHONNOUSERSITE='1'
$env:PIP_DISABLE_PIP_VERSION_CHECK='1'
$env:HF_HUB_DISABLE_SYMLINKS_WARNING='1'
function Run-Python {
    & $python @args
    if($LASTEXITCODE -ne 0){throw "Portable Python command failed ($LASTEXITCODE): $args"}
}
if(!(Test-Path $python)){
    $archive=Join-Path $runtime 'python-embed.zip'
    Invoke-WebRequest -UseBasicParsing 'https://www.python.org/ftp/python/3.11.9/python-3.11.9-embed-amd64.zip' -OutFile $archive
    Expand-Archive -Path $archive -DestinationPath (Split-Path $python) -Force
    Remove-Item $archive -Force
    @('python311.zip','.','Lib\site-packages','import site') | Set-Content (Join-Path (Split-Path $python) 'python311._pth') -Encoding ascii
}
$bootstrap=Join-Path $runtime 'get-pip.py'
& $python -c 'import pip' 2>$null
if($LASTEXITCODE -ne 0){
    Invoke-WebRequest -UseBasicParsing 'https://bootstrap.pypa.io/get-pip.py' -OutFile $bootstrap
    Run-Python $bootstrap
    Remove-Item $bootstrap -Force
}
# Match Blackwell (sm_120) with a CUDA 12.8 wheel; don't silently pick CPU.
Run-Python -m pip install --no-cache-dir 'torch==2.8.0' 'torchvision==0.23.0' 'xformers==0.0.32.post2' --index-url https://download.pytorch.org/whl/cu128 --extra-index-url https://pypi.org/simple
$constraints=Join-Path $runtime 'constraints.txt'
@('torch==2.8.0','torchvision==0.23.0','xformers==0.0.32.post2','numpy<2','opencv-python<4.12') | Set-Content $constraints -Encoding ascii
# The official source archive is pinned to the inspected upstream revision.
$sourceZip=Join-Path $runtime 'da3-source.zip'
$sourceDir=Join-Path $runtime 'source'
if(!(Test-Path $sourceDir)){
    Invoke-WebRequest -UseBasicParsing 'https://github.com/ByteDance-Seed/Depth-Anything-3/archive/3d835ec1a5802d64a8b8b15f817a1ab54809bfe4.zip' -OutFile $sourceZip
    Expand-Archive -Path $sourceZip -DestinationPath $sourceDir -Force
    Remove-Item $sourceZip -Force
}
$src=Get-ChildItem $sourceDir -Directory | Select-Object -First 1
if(!$src){throw 'DA3 source missing'}
# Archive lacks .git metadata needed for hatch-vcs. Install official core
# dependencies and ship the original package source, not a fake wheel.
Run-Python -m pip install --no-cache-dir -c $constraints 'numpy<2' 'opencv-python<4.12' pre-commit trimesh einops huggingface_hub imageio open3d fastapi uvicorn requests 'typer>=0.9.0' pillow omegaconf evo e3nn 'moviepy==1.0.3' plyfile pillow_heif safetensors pycolmap
$site=Join-Path (Split-Path $python) 'Lib\site-packages'
Copy-Item -Recurse -Force (Join-Path $src.FullName 'src\depth_anything_3') $site
New-Item -ItemType Directory -Force (Join-Path $runtime 'licenses') | Out-Null
Get-ChildItem $src.FullName -File | Where-Object {$_.Name -match '^(LICENSE|NOTICE|README)'} | Copy-Item -Destination (Join-Path $runtime 'licenses')
Run-Python -c "import sys; from huggingface_hub import snapshot_download; snapshot_download(repo_id='depth-anything/DA3-LARGE-1.1', revision='0e109ae307c5982f319a67cf6f9f99ccdc0ec97c', local_dir=sys.argv[1], allow_patterns=['config.json','model.safetensors','README.md','LICENSE*'])" $model
Run-Python -c "import torch, torchvision, xformers; from depth_anything_3.api import DepthAnything3; assert torch.version.cuda and torch.version.cuda.startswith('12.8'); print(torch.__version__,torch.version.cuda); print('DA3 import PASS')"
Run-Python -c "import sys; from depth_anything_3.api import DepthAnything3; m=DepthAnything3.from_pretrained(sys.argv[1],local_files_only=True); print('Local model load PASS')" $model
Remove-Item -Recurse -Force $sourceDir
'Portable CUDA DA3 environment and local pretrained weights; import and CPU model load passed. GPU execution not validated by this setup.' | Set-Content $ready
