@echo off
setlocal
cd /d "%~dp0"
if not defined CUDA_PATH exit /b 1
if not defined NVAPI_PATH set "NVAPI_PATH=%~dp0nvapi"
if not exist "%NVAPI_PATH%\nvapi.h" (
 echo Official NVIDIA NVAPI SDK missing. Set NVAPI_PATH.
 exit /b 1
)
set "PATH=%CUDA_PATH%\bin;%PATH%"
nvcc -O3 --fatbin -gencode=arch=compute_120,code=sm_120 -gencode=arch=compute_75,code=compute_75 kernels.cu -o kernels.fatbin || exit /b 1
python -c "from pathlib import Path;Path('ptx.h').write_text('alignas(16) static const unsigned char ptx[]={'+','.join(str(x) for x in Path('kernels.fatbin').read_bytes())+'};')" || exit /b 1
cl /nologo /EHsc /O2 /MT /std:c++20 timing_test.cpp /Fe:timing_test.exe || exit /b 1
timing_test.exe || exit /b 1
cl /nologo /EHsc /O2 /MT /std:c++20 tests.cpp /Fe:tests.exe || exit /b 1
tests.exe || exit /b 1
cl /nologo /EHsc /O2 /MT /std:c++20 kernel_test.cpp /Fe:kernel_test.exe || exit /b 1
kernel_test.exe || exit /b 1
cl /nologo /EHsc /O2 /MT /std:c++20 /DUNICODE /D_UNICODE /I"%CUDA_PATH%\include" /I"%NVAPI_PATH%" main.cpp /Fe:FG.exe /link /SUBSYSTEM:WINDOWS /DELAYLOAD:nvcuda.dll delayimp.lib /LIBPATH:"%CUDA_PATH%\lib\x64" cuda.lib "%NVAPI_PATH%\amd64\nvapi64.lib" d3d11.lib dxgi.lib d3dcompiler.lib user32.lib gdi32.lib || exit /b 1
start "" /wait FG.exe --test
if errorlevel 1 (
 type shader-error.txt
 exit /b 1
)
exit /b 0
