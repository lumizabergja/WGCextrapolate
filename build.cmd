@echo off
setlocal
cd /d "%~dp0"
if not exist OpticalFlow\NvOFInterface\nvOpticalFlowCuda.h (
 git clone --no-checkout https://github.com/mbucchia/Optical-Flow-SDK.git OpticalFlow || exit /b 1
 git -C OpticalFlow checkout 54e68293b4898a530bc07e4d7df71efbc5d30f9b -- NvOFInterface || exit /b 1
)
if not defined CUDA_PATH exit /b 1
set "PATH=%CUDA_PATH%\bin;%PATH%"
nvcc -O3 -arch=compute_75 -ptx kernels.cu -o kernels.ptx || exit /b 1
ptxas -arch=sm_120 kernels.ptx -o check.cubin || exit /b 1
python -c "from pathlib import Path;Path('ptx.h').write_text('static const char ptx[]={'+','.join(str(x) for x in Path('kernels.ptx').read_bytes())+',0};')" || exit /b 1
cl /nologo /EHsc /O2 /MT /std:c++20 tests.cpp /Fe:tests.exe || exit /b 1
tests.exe || exit /b 1
cl /nologo /EHsc /O2 /MT /std:c++20 kernel_test.cpp /Fe:kernel_test.exe || exit /b 1
kernel_test.exe || exit /b 1
cl /nologo /EHsc /O2 /MT /std:c++20 /DUNICODE /D_UNICODE /I"%CUDA_PATH%\include" /IOpticalFlow\NvOFInterface main.cpp /Fe:FG.exe /link /SUBSYSTEM:WINDOWS /DELAYLOAD:nvcuda.dll delayimp.lib /LIBPATH:"%CUDA_PATH%\lib\x64" cuda.lib d3d11.lib dxgi.lib d3dcompiler.lib user32.lib gdi32.lib || exit /b 1
start "" /wait FG.exe --test
if errorlevel 1 (
 type shader-error.txt
 exit /b 1
)
exit /b 0
