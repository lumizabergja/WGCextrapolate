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
    s=replace(s,'#include "nvOpticalFlowCuda.h"','#include "nvOpticalFlowCuda.h"\n#include "tensor_cubin.h"')
    s=replace(s,'    NV_OF_CUDA_API_FUNCTION_LIST fn{};','''    using Alloc=int(__stdcall*)(uint64_t*,size_t);
    using Free=int(__stdcall*)(uint64_t);
    Alloc alloc{};Free free{};
    void* tensorModule{};void* coarse{};void* fine{};void* inputsReady{};
    uint64_t scratch{};''')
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
        if(log_)log_(L"Tensor V1 CUDA driver API incomplete; no fallback.");Shutdown();return false;
    }
    if(c.push(cudaContext_)!=0){Shutdown();return false;}
''')
    s=between(s,'        NV_OF_STATUS st=c.fn.nvCreateOpticalFlowCuda','        ok=true;','''        grid_=requestedGrid;flowW_=(width_+3)/4;flowH_=(height_+3)/4;
        if(c.moduleLoad(&c.tensorModule,kTensorCubin)!=0||
           c.moduleGet(&c.coarse,c.tensorModule,"tensor_coarse")!=0||
           c.moduleGet(&c.fine,c.tensorModule,"tensor_fine")!=0||
           c.createEvent(&c.inputsReady,2)!=0||
           c.alloc(&c.scratch,size_t((width_+31)/32)*((height_+31)/32)*4)!=0)break;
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
        uint64_t a=cudaSourcePointers_[sourceIndex],b=cudaSourcePointers_[referenceIndex];
        int pa=int(cudaSourcePitches_[sourceIndex]/4),pb=int(cudaSourcePitches_[referenceIndex]/4);
        int w=int(width_),h=int(height_);
        uint64_t out=cudaFlowPointers_[flowSlot];
        void* coarseArgs[]={&a,&b,&pa,&pb,&w,&h,&c.scratch};
        void* fineArgs[]={&a,&b,&pa,&pb,&w,&h,&c.scratch,&out};
        const unsigned coarseN=((width_+31)/32)*((height_+31)/32);
        const unsigned fineN=((width_+7)/8)*((height_+7)/8);
        if(c.launch(c.coarse,(coarseN+3)/4,1,1,128,1,1,0,cudaOutputStream_,coarseArgs,nullptr)!=0||
           c.launch(c.fine,(fineN+3)/4,1,1,128,1,1,0,cudaOutputStream_,fineArgs,nullptr)!=0)break;
''')
    s=between(s,'        const size_t flowRowBytes=size_t(flowW_)*4;','        const void* signal[]={flowDoneSemaphore_};','''        // MMA writes directly into the D3D12-shared packed flow allocation.
        if(cudaDirectMotion_&&!LaunchCudaMotion(flowSlot))break;
''')
    s=between(s,'            if(session_&&c.fn.nvOFDestroyGPUBufferCuda){','            if(inputDoneSemaphore_','''            for(UINT i=0;i<6;++i){
                if(cudaSourcePointers_[i]&&c.free)c.free(cudaSourcePointers_[i]);
                cudaSourcePointers_[i]=0;sourceHandles_[i]=nullptr;
            }
            if(c.scratch&&c.free)c.free(c.scratch);
            if(c.inputsReady&&c.destroyEvent)c.destroyEvent(c.inputsReady);
            if(c.tensorModule&&c.moduleUnload)c.moduleUnload(c.tensorModule);
            for(auto& ptr:cudaOutputPointers_)ptr=0;
''')
    s=replace(s,'        if(session_&&c.fn.nvOFDestroy)c.fn.nvOFDestroy(static_cast<NvOFHandle>(session_));','        // No hardware optical flow session in Tensor V1.')
    s=replace(s,'    if(log_)log_(L"V55 CUDA-ONLY NVOFA ACTIVE: native 100%, 4x4 FAST cost OFF; split input/output CUDA streams, per-slot input-copy events, pitched/linear CUDA transfer; no legacy backend.");','    if(log_)log_(L"Blackwell Tensor V1 active: native SM120 MMA, 8x8 local motion, direct shared output, no NvOFA.");')
    if 'c.fn.' in s or 'api.fn.' in s: raise RuntimeError("Remaining CUDA hardware OFA calls")
    return s
edit("nvof_cuda_bridge.cpp",bridge)
def core(s):
    return between(s,'    Shutdown();log_=std::move(log);device_=device;','\nbool NvofBridge::SubmitDx12(','''    Shutdown();
    if(log)log(L"Tensor V1: DX12 hardware optical flow disabled; no fallback.");
    return false;
}
''')
edit("nvof_core_cuda.cpp",core)
def main(s):
    s=s.replace('Turing NvOFA capture exceeds 4096x4096','Tensor V1 capture exceeds 4096x4096')
    s=s.replace('NvOFA CUDA 4x4 FAST raw motion; confidence cost OFF; native 100% only.','Blackwell Tensor V1 native MMA; no NvOFA fallback.')
    s=s.replace('V52 CUDA-ONLY 100% NvOFA starting. NvFBC CUDA + native 4x4 FAST cost OFF; no DX12 optical-flow backend or scaled motion modes. Independent flip remains OS-selected.','Blackwell Tensor V1 starting. NvFBC CUDA + native SM120 FP16 MMA; no hardware OFA fallback.')
    return s
edit("main.cpp",main)
print("Tensor bridge patched; hardware CUDA OFA calls removed.")
