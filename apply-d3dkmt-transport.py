from pathlib import Path
import re, shutil
root=Path("fg/source")
def once(s,a,b):
    if s.count(a)!=1: raise RuntimeError("D3DKMT anchor mismatch: "+a[:160])
    return s.replace(a,b,1)
def between(s,a,b,replacement):
    i=s.index(a); j=s.index(b,i)
    if s.count(a)!=1: raise RuntimeError("ambiguous D3DKMT anchor: "+a)
    return s[:i]+replacement+"\n\n"+s[j:]
shutil.copyfile("d3dkmt-native-duplication.h",root/"native_duplication.h")
shutil.copyfile("d3dkmt-cuda-transport.inc",root/"d3dkmt_cuda_transport.inc")
p=root/"nvfbc_cuda_capture.h"
s=p.read_text(encoding="utf-8")
s=once(s,"#include <atomic>","#include <atomic>\n#include <d3d11.h>\n#include <dxgi1_2.h>\n#include <wrl/client.h>\n#include \"native_duplication.h\"")
s=once(s,"bool Init(DWORD targetPid, std::wstring& error);","bool Init(HWND target, std::wstring& error);")
s=once(s,"    HMODULE nvfbcDll_{};","""    HWND targetWindow_{};
    HMONITOR monitor_{};
    RECT outputRect_{};
    D3D11_BOX region_{};
    fgnative::Capture native_;
    Microsoft::WRL::ComPtr<ID3D11Device> nativeDevice_;
    Microsoft::WRL::ComPtr<ID3D11DeviceContext> nativeContext_;
    Microsoft::WRL::ComPtr<ID3D11Texture2D> cudaTexture_;
    void* graphicsResource_{};
    using GraphicsMap=int(__stdcall*)(unsigned,void**,void*);
    using GraphicsArray=int(__stdcall*)(void**,void*,unsigned,unsigned);
    using GraphicsUnregister=int(__stdcall*)(void*);
    using ContextDestroy=int(__stdcall*)(void*);
    using NativeCopy=int(__stdcall*)(const void*,void*);
    GraphicsMap mapGraphics_{},unmapGraphics_{};
    GraphicsArray getArray_{};
    GraphicsUnregister unregisterGraphics_{};
    ContextDestroy destroyContext_{};
    NativeCopy copyNative_{};
    bool NativeRegion(D3D11_BOX& box) const;
    NvFbcGrabResult NativeGrab(LARGE_INTEGER&,std::wstring&,bool);
    HMODULE nvfbcDll_{};""")
p.write_text(s,encoding="utf-8")
p=root/"nvfbc_cuda_capture.cpp"
s=p.read_text(encoding="utf-8")
# Remove the legacy NvFBC DLL load, session initialization and acquisition.
s=between(s,"    nvfbcDll_=LoadLibraryW", "    cudaDll_=LoadLibraryW","")
s=between(s,"bool NvFbcCudaCaptureBackend::CreateSession(", "bool NvFbcCudaCaptureBackend::Push(", '#include "d3dkmt_cuda_transport.inc"')
s=between(s,"bool NvFbcCudaCaptureBackend::Preflight(", "bool NvFbcCudaCaptureBackend::BindD3D12Buffers(", "")
s=between(s,"FrameInfo fi{};Grab gp{};gp.v=Ver(sizeof(gp),1);gp.flags=nowait?", "    if(directBytes_ && (width_!=directWidth_", """const auto nativeStatus=NativeGrab(ts,e,nowait);
    if(nativeStatus!=NvFbcGrabResult::Frame)return nativeStatus;
    const uint64_t destination=(directBytes_&&!paddedCapture_)?directOfaPointers_[slot]:slotPointers_[slot];
    const size_t destinationPitch=(directBytes_&&!paddedCapture_)?ofaPitch_:size_t(bufferWidth_)*4;
    int rcNative=mapGraphics_(1,&graphicsResource_,nullptr);
    if(rcNative){e=L"D3DKMT CUDA graphics map failed: "+CuResult(rcNative);return NvFbcGrabResult::Fatal;}
    void* array=nullptr;
    rcNative=getArray_(&array,graphicsResource_,0,0);
    if(!rcNative && array){
        Memcpy2D copy{};copy.srcMemoryType=3;copy.srcArray=array;
        copy.dstMemoryType=2;copy.dstDevice=destination;copy.dstPitch=destinationPitch;
        copy.WidthInBytes=size_t(width_)*4;copy.Height=height_;
        rcNative=copyNative_(&copy,nullptr);
    } else if(!rcNative) rcNative=1;
    const int unmapped=unmapGraphics_(1,&graphicsResource_,nullptr);
    if(rcNative||unmapped){e=L"D3DKMT CUDA array copy/unmap failed: "+CuResult(rcNative?rcNative:unmapped);return NvFbcGrabResult::Fatal;}""")
# Preserve the native frame timestamp from D3DKMT instead of replacing it with CPU arrival.
s=once(s,"    QueryPerformanceCounter(&ts);\n    if(directBytes_ && paddedCapture_)","    if(directBytes_ && paddedCapture_)")
s=between(s,"void NvFbcCudaCaptureBackend::ReleaseSession()", "void NvFbcCudaCaptureBackend::Shutdown()", "")
# Make shutdown wait for every queued native copy, even in simple capture mode.
s=once(s,"if((colorStream_||nativeCaptureEvents_||captureSignalStream_)&&cuCtxSync_)cuCtxSync_();","if(cuCtxSync_)cuCtxSync_();")
s=once(s,"if(!cudaContext_||(!directBytes_&&!nativeCaptureEvents_))return true;","if(!cudaContext_)return true;")
p.write_text(s,encoding="utf-8")
p=root/"main.cpp"
s=p.read_text(encoding="utf-8")
s=once(s,"nvfbcEarly.Init(selectedGamePid,nvfbcEarlyError)","nvfbcEarly.Init(target,nvfbcEarlyError)")
s=once(s,"    // NvFBC-only build: do not mark the presenter as capture-protected.\n    // WDA_EXCLUDEFROMCAPTURE makes NvFBC report NVFBC_ERROR_PROTECTED_CONTENT.","""    // This is our own presenter, not the target. Request normal OS capture exclusion.
    // Never capture protected content; the D3DKMT backend stops on masked metadata.
    DWORD affinity=0;
    if(!SetWindowDisplayAffinity(presenter_,WDA_EXCLUDEFROMCAPTURE_VALUE) ||
       !GetWindowDisplayAffinity(presenter_,&affinity) ||
       affinity!=WDA_EXCLUDEFROMCAPTURE_VALUE) {
        gLog.Write(L"D3DKMT: presenter capture exclusion unavailable; refusing feedback-prone capture.");
        DestroyWindow(presenter_);presenter_=nullptr;return false;
    }""")
s=once(s,'throw std::runtime_error("NvFBC CUDA PID preflight returned another source PID.");','throw std::runtime_error("Unexpected PID metadata from display capture.");')
s=once(s,'if(gr==NvFbcGrabResult::Protected){if(workerControlEvent_)WaitForSingleObject(workerControlEvent_,250);continue;}','if(gr==NvFbcGrabResult::Protected)throw std::runtime_error("D3DKMT protected content reported; stopped.");')
# Distinguish display-level capture from PID capture in startup/stop diagnostics.
for a,b in [
("NvFBC CUDA PID initialization failed (compatible NVIDIA driver required)","D3DKMT display capture initialization failed"),
("NvFBC CUDA PID preflight failed before Streamline","D3DKMT native pixel preflight failed before Streamline"),
("NvFBC CUDA PID preflight produced invalid source dimensions.","D3DKMT preflight produced invalid source dimensions."),
("NvFBC CUDA grab failed/recreate required","D3DKMT native grab failed/recreate required"),
("RAW NVFBC CUDA PID PREFLIGHT PASSED","D3DKMT NATIVE PIXEL PREFLIGHT PASSED"),
("V37 producer active: exact ShadowPlay PID -> NvFBC CUDA -> D3D12 external-memory ring. No D3D9/D3D11 per-frame bridge.","D3DKMT output capture -> D3D11 local texture -> CUDA RAW ring -> original FG presenter."),
("NvFBC CUDA -> DX12 real frame -> ","D3DKMT -> CUDA -> DX12 real frame -> ")]:
    s=once(s,a,b)
p.write_text(s,encoding="utf-8")
print("D3DKMT strict capture transport patch applied. JustFlow and protection shader files unchanged.")
