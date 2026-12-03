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
    s=replace(s,'#include "nvOpticalFlowCuda.h"','#include "nvOpticalFlowCuda.h"\n#include "tensor_cubin.h"\n#include "flowseek_engine.h"')
    s=replace(s,'    NV_OF_CUDA_API_FUNCTION_LIST fn{};','''    using Alloc=int(__stdcall*)(uint64_t*,size_t);
    using Free=int(__stdcall*)(uint64_t);
    Alloc alloc{};Free free{};
    void* tensorModule{};void* coarse{};void* fine{};void* inputsReady{};
    FlowSeekEngine flowseek;''')
    s=between(s,'    library_=LoadLibraryExW(L"nvofapi64.dll"','    auto& c=*cudaApi_;','''    cudaLibrary_=LoadLibraryExW(L"nvcuda.dll",nullptr,LOAD_LIBRARY_SEARCH_SYSTEM32);
    if(!cudaLibrary_){Shutdown();return false;}
    cudaApi_=new CudaApi{};
''')
    s=between(s,'    if(!creator||','    bool ok=false;','''    c.alloc=Function<CudaApi::Alloc>(cudaLibrary_,"cuMemAlloc_v2");
    c.free=Function<CudaApi::Free>(cudaLibrary_,"cuMemFree_v2");
    c.moduleLoad=Function<CudaApi::CuModuleLoad>(cudaLibrary_,"cuModuleLoadData");
    c.moduleGet=Function<CudaApi::CuModuleGet>(cudaLibrary_,"cuModuleGetFunction");
    c.moduleUnload=Function<CudaApi::CuModuleUnload>(cudaLibrary_,"cuModuleUnload");
    c.launch=Function<CudaApi::CuLaunch>(cudaLibrary_,"cuLaunchKernel");
    if(!c.alloc||!c.free||!c.moduleLoad||!c.moduleGet||!c.moduleUnload||!c.launch||
       !c.push||!c.pop||!c.copy||!c.copyLinear||!c.createStream||!c.destroyStream||!c.syncStream||
       !c.createEvent||!c.destroyEvent||!c.recordEvent||!c.queryEvent||!c.waitEvent||
       !c.importMem||!c.mapBuffer||!c.destroyMem||!c.importSem||!c.destroySem||!c.waitSem||!c.signalSem){
        if(log_)log_(L"FlowSeek CUDA driver API incomplete; no fallback.");Shutdown();return false;
    }
    if(c.push(cudaContext_)!=0){Shutdown();return false;}
''')
    s=between(s,'        NV_OF_STATUS st=c.fn.nvCreateOpticalFlowCuda','        ok=true;','''        grid_=requestedGrid;flowW_=(width_+3)/4;flowH_=(height_+3)/4;
        if(c.moduleLoad(&c.tensorModule,kTensorCubin)!=0||
           c.moduleGet(&c.coarse,c.tensorModule,"flowseek_input")!=0||
           c.moduleGet(&c.fine,c.tensorModule,"flowseek_pack")!=0||
           c.createEvent(&c.inputsReady,2)!=0||
           !c.flowseek.Init()||!c.flowseek.Allocate(c.alloc))break;
        bool buffersReady=true;
        for(UINT i=0;i<3;++i){
            if(c.alloc(&cudaSourcePointers_[i],size_t(rawPitchBytes_)*height_)!=0){buffersReady=false;break;}
            sourceHandles_[i]=reinterpret_cast<void*>(cudaSourcePointers_[i]);
            cudaSourcePitches_[i]=rawPitchBytes_;
        }
        if(!buffersReady||!InitCudaInterop())break;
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
        int w=int(width_),h=int(height_);
        for(int i=0;i<2;++i){
            UINT src=i?referenceIndex:sourceIndex;
            uint64_t raw=cudaSourcePointers_[src],dst=c.flowseek.input[i];
            int pitch=int(cudaSourcePitches_[src]),halfIO=c.flowseek.inHalf[i];
            void* args[]={&raw,&pitch,&w,&h,&dst,&halfIO};
            if(c.launch(c.coarse,30,17,1,16,16,1,0,cudaOutputStream_,args,nullptr)!=0){inputsCopied=false;break;}
        }
        if(!inputsCopied||!c.flowseek.Run(cudaOutputStream_))break;
        uint64_t f=c.flowseek.output,out=cudaFlowPointers_[flowSlot];
        int fp16=c.flowseek.outHalf,inter=c.flowseek.inter;
        void* args[]={&f,&fp16,&inter,&w,&h,&out};
        if(c.launch(c.fine,(flowW_+15)/16,(flowH_+15)/16,1,16,16,1,0,cudaOutputStream_,args,nullptr)!=0)break;
''')
    s=between(s,'        const size_t flowRowBytes=size_t(flowW_)*4;','        const void* signal[]={flowDoneSemaphore_};','''        // MMA writes directly into the D3D12-shared packed flow allocation.
        if(cudaDirectMotion_&&!LaunchCudaMotion(flowSlot))break;
''')
    s=between(s,'            if(session_&&c.fn.nvOFDestroyGPUBufferCuda){','            if(inputDoneSemaphore_','''            for(UINT i=0;i<6;++i){
                if(cudaSourcePointers_[i]&&c.free)c.free(cudaSourcePointers_[i]);
                cudaSourcePointers_[i]=0;sourceHandles_[i]=nullptr;
            }
            if(c.free)c.flowseek.Shutdown(c.free);
            if(c.inputsReady&&c.destroyEvent)c.destroyEvent(c.inputsReady);
            if(c.tensorModule&&c.moduleUnload)c.moduleUnload(c.tensorModule);
            for(auto& ptr:cudaOutputPointers_)ptr=0;
''')
    s=replace(s,'        if(session_&&c.fn.nvOFDestroy)c.fn.nvOFDestroy(static_cast<NvOFHandle>(session_));','        // No hardware optical flow session in FlowSeek.')
    s=replace(s,'    if(log_)log_(L"V55 CUDA-ONLY NVOFA ACTIVE: native 100%, 4x4 FAST cost OFF; split input/output CUDA streams, per-slot input-copy events, pitched/linear CUDA transfer; no legacy backend.");','    if(log_)log_(L"FlowSeek-T TensorRT 480x270 active, direct shared output, no NvOFA.");')
    s=s.replace('V52 native CUDA NvOFA initialization failed (buffer allocation or external-memory/fence interop). No fallback.','FlowSeek initialization failed: verify engine, TensorRT DLLs, input-name sidecar and CUDA interop. No fallback.')
    if 'c.fn.' in s or 'api.fn.' in s: raise RuntimeError("Remaining CUDA hardware OFA calls")
    return s
edit("nvof_cuda_bridge.cpp",bridge)
def core(s):
    return between(s,'    Shutdown();log_=std::move(log);device_=device;','\nbool NvofBridge::SubmitDx12(','''    Shutdown();
    if(log)log(L"FlowSeek: DX12 hardware optical flow disabled; no fallback.");
    return false;
}
''')
edit("nvof_core_cuda.cpp",core)
def main(s):
    s=s.replace('Turing NvOFA capture exceeds 4096x4096','FlowSeek capture exceeds 4096x4096')
    s=s.replace('NvOFA CUDA 4x4 FAST raw motion; confidence cost OFF; native 100% only.','FlowSeek-T TensorRT; no NvOFA fallback.')
    s=s.replace('V52 CUDA-ONLY 100% NvOFA starting. NvFBC CUDA + native 4x4 FAST cost OFF; no DX12 optical-flow backend or scaled motion modes. Independent flip remains OS-selected.','FlowSeek-T TensorRT starting; NvFBC CUDA; no hardware OFA fallback.')
    return s
edit("main.cpp",main)
print("Tensor bridge patched; hardware CUDA OFA calls removed.")

import shutil
shutil.copyfile("flowseek_engine.h",root/"flowseek_engine.h")
