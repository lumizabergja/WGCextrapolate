#pragma once
#include <windows.h>
#include <cstdint>
#include <stdexcept>
#include <string>
#include "nvOpticalFlowCuda.h"
namespace fg {
inline void checkOf(NV_OF_STATUS r,const char* op){if(r!=NV_OF_SUCCESS)throw std::runtime_error(std::string(op)+" failed: "+std::to_string(int(r)));}
struct Copy2D { size_t srcXInBytes,srcY; int srcMemoryType; const void* srcHost; uint64_t srcDevice; void* srcArray; size_t srcPitch;
    size_t dstXInBytes,dstY; int dstMemoryType; void* dstHost; uint64_t dstDevice; void* dstArray; size_t dstPitch; size_t WidthInBytes,Height; };
static_assert(sizeof(Copy2D)==128,"CUDA x64 ABI required");
class Cuda {
    HMODULE lib=LoadLibraryW(L"nvcuda.dll");
    template<class T> T sym(const char* name){auto f=reinterpret_cast<T>(GetProcAddress(lib,name));if(!f)throw std::runtime_error(std::string("Missing CUDA export: ")+name);return f;}
    using Copy=int(WINAPI*)(const Copy2D*);using Sync=int(WINAPI*)();using GetDev=int(WINAPI*)(int*);using GetLuid=int(WINAPI*)(char*,unsigned*,int);
    Copy copy=nullptr;Sync sync=nullptr;GetDev getDev=nullptr;GetLuid getLuid=nullptr;
public:
    Cuda(){if(!lib)throw std::runtime_error("NVIDIA CUDA driver not found");try{copy=sym<Copy>("cuMemcpy2D_v2");sync=sym<Sync>("cuCtxSynchronize");getDev=sym<GetDev>("cuCtxGetDevice");getLuid=sym<GetLuid>("cuDeviceGetLuid");}catch(...){FreeLibrary(lib);throw;}}
    ~Cuda(){FreeLibrary(lib);}
    void synchronize(){int r=sync();if(r)throw std::runtime_error("cuCtxSynchronize: "+std::to_string(r));}
    LUID luid(){int d=0;unsigned mask=0;LUID id{};if(getDev(&d)||getLuid(reinterpret_cast<char*>(&id),&mask,d))throw std::runtime_error("CUDA adapter LUID unavailable");return id;}
    void rows(uint64_t dst,size_t dp,uint64_t src,size_t sp,size_t width,size_t height){
        if(!dst||!src||dp<width||sp<width)throw std::runtime_error("Invalid CUDA copy footprint");
        Copy2D x{};x.srcMemoryType=x.dstMemoryType=2;x.srcDevice=src;x.dstDevice=dst;x.srcPitch=sp;x.dstPitch=dp;x.WidthInBytes=width;x.Height=height;
        int r=copy(&x);if(r)throw std::runtime_error("cuMemcpy2D: "+std::to_string(r));
    }
};
class Flow {
    HMODULE lib=nullptr;NV_OF_CUDA_API_FUNCTION_LIST api{};NvOFHandle handle=nullptr;NvOFGPUBufferHandle input[2]{},out=nullptr;Cuda& cuda;
    UINT w,h,gw,gh;UINT inPitch[2]{},outPitch=0;CUdeviceptr inPtr[2]{},outPtr=0;
    void release(){if(api.nvOFDestroyGPUBufferCuda){for(auto p:input)if(p)api.nvOFDestroyGPUBufferCuda(p);if(out)api.nvOFDestroyGPUBufferCuda(out);}if(handle&&api.nvOFDestroy)api.nvOFDestroy(handle);if(lib)FreeLibrary(lib);}
    NvOFGPUBufferHandle alloc(UINT width,UINT height,NV_OF_BUFFER_USAGE usage,NV_OF_BUFFER_FORMAT format){NV_OF_BUFFER_DESCRIPTOR d{};d.width=width;d.height=height;d.bufferUsage=usage;d.bufferFormat=format;NvOFGPUBufferHandle p=nullptr;checkOf(api.nvOFCreateGPUBufferCuda(handle,&d,NV_OF_CUDA_BUFFER_TYPE_CUDEVICEPTR,&p),"nvOFCreateGPUBufferCuda");return p;}
    void info(NvOFGPUBufferHandle p,CUdeviceptr& addr,UINT& pitch){NV_OF_CUDA_BUFFER_STRIDE_INFO s{};checkOf(api.nvOFGPUBufferGetStrideInfo(p,&s),"nvOFGPUBufferGetStrideInfo");addr=api.nvOFGPUBufferGetCUdeviceptr(p);pitch=s.strideInfo[0].strideXInBytes;if(!addr||!pitch||!s.numPlanes)throw std::runtime_error("NVOFA buffer layout unavailable");}
public:
    Flow(Cuda& c,CUcontext ctx,UINT width,UINT height):cuda(c),w(width),h(height),gw((w+1)/2),gh((h+1)/2){try{
        lib=LoadLibraryW(L"nvofapi64.dll");if(!lib)throw std::runtime_error("nvofapi64.dll not found");
        auto create=reinterpret_cast<decltype(&NvOFAPICreateInstanceCuda)>(GetProcAddress(lib,"NvOFAPICreateInstanceCuda"));if(!create)throw std::runtime_error("NVOFA CUDA API missing");
        checkOf(create(NV_OF_API_VERSION,&api),"NvOFAPICreateInstanceCuda");
        checkOf(api.nvCreateOpticalFlowCuda(ctx,&handle),"nvCreateOpticalFlowCuda");
        NV_OF_INIT_PARAMS p{};p.width=w;p.height=h;p.outGridSize=NV_OF_OUTPUT_VECTOR_GRID_SIZE_2;p.mode=NV_OF_MODE_OPTICALFLOW;p.perfLevel=NV_OF_PERF_LEVEL_FAST;
        checkOf(api.nvOFInit(handle,&p),"NVOFA 2x2 FAST init (no fallback)");
        for(int i=0;i<2;i++){input[i]=alloc(w,h,NV_OF_BUFFER_USAGE_INPUT,NV_OF_BUFFER_FORMAT_ABGR8);info(input[i],inPtr[i],inPitch[i]);}
        out=alloc(gw,gh,NV_OF_BUFFER_USAGE_OUTPUT,NV_OF_BUFFER_FORMAT_SHORT2);info(out,outPtr,outPitch);
    }catch(...){release();throw;}}
    ~Flow(){release();}
    void ingest(unsigned slot,uint64_t raw,UINT rawPitch){cuda.rows(inPtr[slot],inPitch[slot],raw,rawPitch,size_t(w)*4,h);}
    void estimate(unsigned latest,unsigned previous,uint64_t sharedMotion){
        NV_OF_EXECUTE_INPUT_PARAMS in{};in.inputFrame=input[latest];in.referenceFrame=input[previous];in.disableTemporalHints=NV_OF_TRUE;
        NV_OF_EXECUTE_OUTPUT_PARAMS o{};o.outputBuffer=out;
        checkOf(api.nvOFExecute(handle,&in,&o),"nvOFExecute");cuda.synchronize();
        cuda.rows(sharedMotion,gw*4,outPtr,outPitch,gw*4,gh);cuda.synchronize();
    }
};
}
