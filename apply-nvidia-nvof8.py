from pathlib import Path
root=Path("fg/source")
def replace(s,a,b):
    if s.count(a)!=1: raise RuntimeError("Tensor anchor mismatch: "+a[:100])
    return s.replace(a,b,1)
def between(s,a,b,new):
    start=s.index(a);end=s.index(b,start)
    return s[:start]+new+s[end:]
def edit(name,fn):
    p=root/name
    p.write_text(fn(p.read_text(encoding="utf-8")),encoding="utf-8")
def bridge(s):
    s=replace(s,'#include "nvOpticalFlowCuda.h"','#include "nvOpticalFlowCuda.h"\n#include "nvof8_engine.h"')
    s=replace(s,'    NV_OF_CUDA_API_FUNCTION_LIST fn{};','''    using Alloc=int(__stdcall*)(uint64_t*,size_t);
    using Free=int(__stdcall*)(uint64_t);
    Alloc alloc{};Free free{};
    void* inputsReady{};
    NvidiaNvof8Engine nvof8;''')
    s=between(s,'    library_=LoadLibraryExW(L"nvofapi64.dll"','    auto& c=*cudaApi_;','''    cudaLibrary_=LoadLibraryExW(L"nvcuda.dll",nullptr,LOAD_LIBRARY_SEARCH_SYSTEM32);
    if(!cudaLibrary_){Shutdown();return false;}
    cudaApi_=new CudaApi{};
''')
    s=between(s,'    if(!creator||','    bool ok=false;','''    c.alloc=Function<CudaApi::Alloc>(cudaLibrary_,"cuMemAlloc_v2");
    c.free=Function<CudaApi::Free>(cudaLibrary_,"cuMemFree_v2");
    if(!c.alloc||!c.free||
       !c.push||!c.pop||!c.copy||!c.copyLinear||!c.createStream||!c.destroyStream||!c.syncStream||
       !c.createEvent||!c.destroyEvent||!c.recordEvent||!c.queryEvent||!c.waitEvent||
       !c.importMem||!c.mapBuffer||!c.destroyMem||!c.importSem||!c.destroySem||!c.waitSem||!c.signalSem){
        if(log_)log_(L"NVIDIA NVOF AI CUDA driver API incomplete; no fallback.");Shutdown();return false;
    }
    if(c.push(cudaContext_)!=0){Shutdown();return false;}
''')
    s=between(s,'        NV_OF_STATUS st=c.fn.nvCreateOpticalFlowCuda','        ok=true;','''        grid_=requestedGrid;flowW_=(width_+grid_-1)/grid_;flowH_=(height_+grid_-1)/grid_;
        if(c.createEvent(&c.inputsReady,2)!=0){if(log_)log_(L"NVIDIA NVOF: CUDA dependency event allocation failed");break;}
        if(!c.nvof8.Init()){if(log_)log_(c.nvof8.Error());break;}
        bool buffersReady=true;
        for(UINT i=0;i<3;++i){
            if(c.alloc(&cudaSourcePointers_[i],size_t(rawPitchBytes_)*height_)!=0){buffersReady=false;break;}
            sourceHandles_[i]=reinterpret_cast<void*>(cudaSourcePointers_[i]);
            cudaSourcePitches_[i]=rawPitchBytes_;
        }
        if(!buffersReady){if(log_)log_(L"NVIDIA NVOF: CUDA history buffer allocation failed");break;}
        if(!InitCudaInterop()){if(log_)log_(L"NVIDIA NVOF: D3D12 shared flow buffer or fence import failed");break;}
        for(UINT i=0;i<kFlowSlots;++i){
            cudaOutputPointers_[i]=cudaFlowPointers_[i];
            cudaOutputPitches_[i]=flowW_*4;
        }
''')
    s=between(s,'        NV_OF_BUFFER_DESCRIPTOR input{};input.width=width_;input.height=height_;','        if(!all)break;','''        bool all=true;
        const UINT count=dynamicHistoryPool_?6u:4u;
        for(UINT j=3;j<count;++j) {
            if(api.alloc(&cudaSourcePointers_[j],size_t(rawPitchBytes_)*height_)!=0){all=false;break;}
            sourceHandles_[j]=reinterpret_cast<void*>(cudaSourcePointers_[j]);
            cudaSourcePitches_[j]=rawPitchBytes_;
            sourceUseValue_[j]=cudaSourceReady_[j]=0;
        }
''')
    s=between(s,'        NV_OF_EXECUTE_INPUT_PARAMS inParams{};','        if(nativePrepEvents_) {','''        // Join the cache-prep dependencies before launching on the ordered output stream.
        if(c.recordEvent(c.inputsReady,cudaStream_)!=0 ||
           c.waitEvent(cudaOutputStream_,c.inputsReady,0)!=0)break;
        if(!c.nvof8.Run(cudaSourcePointers_[sourceIndex],cudaSourcePitches_[sourceIndex],
                         cudaSourcePointers_[referenceIndex],cudaSourcePitches_[referenceIndex],
                         width_,height_,cudaFlowPointers_[flowSlot],flowW_*4,cudaOutputStream_)){
            if(log_)log_(c.nvof8.Error());break;
        }
''')
    s=between(s,'        const size_t flowRowBytes=size_t(flowW_)*4;','        const void* signal[]={flowDoneSemaphore_};','''        // MMA writes directly into the D3D12-shared packed flow allocation.
        if(cudaDirectMotion_&&!LaunchCudaMotion(flowSlot))break;
''')
    s=between(s,'            if(session_&&c.fn.nvOFDestroyGPUBufferCuda){','            if(inputDoneSemaphore_','''            for(UINT i=0;i<6;++i){
                if(cudaSourcePointers_[i]&&c.free)c.free(cudaSourcePointers_[i]);
                cudaSourcePointers_[i]=0;sourceHandles_[i]=nullptr;
            }
            c.nvof8.Shutdown();
            if(c.inputsReady&&c.destroyEvent)c.destroyEvent(c.inputsReady);
            for(auto& ptr:cudaOutputPointers_)ptr=0;
''')
    s=replace(s,'        if(session_&&c.fn.nvOFDestroy)c.fn.nvOFDestroy(static_cast<NvOFHandle>(session_));','        // No hardware optical flow session in NVIDIA NVOF AI.')
    s=replace(s,'    if(log_)log_(L"V55 CUDA-ONLY NVOFA ACTIVE: native 100%, 4x4 FAST cost OFF; split input/output CUDA streams, per-slot input-copy events, pitched/linear CUDA transfer; no legacy backend.");','    if(log_)log_(L"NVIDIA NVOF 1.0 TensorRT 512x320, native 8x8 shared motion grid; no NvOFA.");')
    s=s.replace('V52 native CUDA NvOFA initialization failed (buffer allocation or external-memory/fence interop). No fallback.','NVIDIA NVOF 1.0 initialization failed: verify Windows engine, plugins, runtime and CUDA interop. No fallback.')
    if 'c.fn.' in s or 'api.fn.' in s: raise RuntimeError("Remaining CUDA hardware OFA calls")
    s=replace(s,"requestedGrid!=4||","requestedGrid!=8||")
    return s
edit("nvof_cuda_bridge.cpp",bridge)
def core(s):
    return between(s,'    Shutdown();log_=std::move(log);device_=device;','\nbool NvofBridge::SubmitDx12(','''    Shutdown();
    if(log)log(L"NVIDIA NVOF AI: DX12 hardware optical flow disabled; no fallback.");
    return false;
}
''')
edit("nvof_core_cuda.cpp",core)
def main(s):
    s=s.replace('Turing NvOFA capture exceeds 4096x4096','NVIDIA NVOF AI capture exceeds 4096x4096')
    s=s.replace('NvOFA CUDA 4x4 FAST raw motion; confidence cost OFF; native 100% only.','NVIDIA NVOF AI-T TensorRT; no NvOFA fallback.')
    s=s.replace('V52 CUDA-ONLY 100% NvOFA starting. NvFBC CUDA + native 4x4 FAST cost OFF; no DX12 optical-flow backend or scaled motion modes. Independent flip remains OS-selected.','NVIDIA NVOF AI-T TensorRT starting; NvFBC CUDA; no hardware OFA fallback.')
    s=s.replace("nvofGrid_{4}","nvofGrid_{8}").replace("nvofGrid_=4; // Turing: 4x4 FAST only.","nvofGrid_=8; // NVIDIA neural OF, 8x8 grid.")
    if "nvofGrid_=8;" not in s: raise RuntimeError("8x8 selector patch failed")
    s=replace(s,'                NvofBridge probe;\n                if(probe.InitCuda','''                std::wstring probeDetails;
                NvofBridge probe;
                if(probe.InitCuda''')
    s=replace(s,'[](const std::wstring& line){gLog.Write(L"V102 probe: "+line);},','''[&](const std::wstring& line){
                                      gLog.Write(L"NVIDIA NVOF probe: "+line);
                                      if(!probeDetails.empty())probeDetails+=L" | ";
                                      probeDetails+=line;
                                  },''')
    s=replace(s,'else why=L"CUDA OFA capability probe initialization failed";','''else why=L"NVIDIA NVOF AI startup failed: "+(probeDetails.empty()?std::wstring(L"CUDA context or GPU interop failed before engine load"):probeDetails);''')
    s=s.replace('V106 strict CUDA required; no fallback: ','NVIDIA NVOF 1.0 strict CUDA startup; no fallback: ')
    return s
edit("main.cpp",main)
def dlss(s):
    s=replace(s,'if (nvofGrid!=4) throw std::runtime_error("FG requires NvOFA 4x4 FAST.");','if (nvofGrid!=8) throw std::runtime_error("FG requires NVIDIA NVOF 1.0 AI 8x8.");')
    return s.replace("Selected NvOFA ","Selected NVIDIA AI NVOF ").replace(" FAST unavailable or initialization failed; no fallback."," unavailable or initialization failed; no fallback.")
edit("dlss_bridge.cpp",dlss)
print("Tensor bridge patched; hardware CUDA OFA calls removed.")

import shutil
shutil.copyfile("nvidia-nvof8/nvof8_engine.h",root/"nvof8_engine.h")

# Fail explicitly before loading TensorRT when the model has not been installed.
edit("nvof8_engine.h",lambda s:replace(s,'   dll_=LoadLibraryExW','''   const auto model=folder/L"nvidia-nvof-optical-flow.engine";
   std::error_code ec;
   if(!std::filesystem::is_regular_file(model,ec)){
       failure_=L"Official NVIDIA NVOF 1.0 engine missing beside FG.exe: nvidia-nvof-optical-flow.engine";
       return false;
   }
   dll_=LoadLibraryExW'''))
