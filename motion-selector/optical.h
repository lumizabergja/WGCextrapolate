#pragma once
#include <nvOpticalFlowCuda.h>
struct Optical {
    HMODULE dll{}; NV_OF_CUDA_API_FUNCTION_LIST api{}; NvOFHandle handle{};
    NvOFGPUBufferHandle images[2]{}, vectors[2]{}; CUdeviceptr input[2]{}, field[2]{};
    int pitch[2]{}, fieldPitch[2]{}, gw{},gh{},index{};
    static void verify(NV_OF_STATUS s){if(s!=NV_OF_SUCCESS)throw std::runtime_error("NVOFA error "+std::to_string(int(s)));}
    void init(int w,int h,CUstream stream){
        dll=LoadLibraryExW(L"nvofapi64.dll",nullptr,LOAD_LIBRARY_SEARCH_SYSTEM32);
        if(!dll)throw std::runtime_error("NVOFA driver library not found");
        using Factory=NV_OF_STATUS(NVOFAPI*)(uint32_t,NV_OF_CUDA_API_FUNCTION_LIST*);
        auto entry=reinterpret_cast<Factory>(GetProcAddress(dll,"NvOFAPICreateInstanceCuda"));
        if(!entry)throw std::runtime_error("NVOFA CUDA entry unavailable");
        verify(entry(NV_OF_API_VERSION,&api)); CUcontext ctx{};check(cuCtxGetCurrent(&ctx));
        verify(api.nvCreateOpticalFlowCuda(ctx,&handle));
        verify(api.nvOFSetIOCudaStreams(handle,stream,stream));
        NV_OF_INIT_PARAMS p{};p.width=w;p.height=h;p.outGridSize=NV_OF_OUTPUT_VECTOR_GRID_SIZE_2;p.mode=NV_OF_MODE_OPTICALFLOW;p.perfLevel=NV_OF_PERF_LEVEL_FAST;p.enableOutputCost=NV_OF_FALSE;
        p.inputBufferFormat=NV_OF_BUFFER_FORMAT_GRAYSCALE8;p.hintGridSize=NV_OF_HINT_VECTOR_GRID_SIZE_UNDEFINED;p.enableExternalHints=NV_OF_FALSE;p.predDirection=NV_OF_PRED_DIRECTION_FORWARD;
        verify(api.nvOFInit(handle,&p));
        auto alloc=[&](NvOFGPUBufferHandle& b,CUdeviceptr& ptr,int& pitchBytes,int x,int y,NV_OF_BUFFER_USAGE usage,NV_OF_BUFFER_FORMAT format){
            NV_OF_BUFFER_DESCRIPTOR d{};d.width=x;d.height=y;d.bufferUsage=usage;d.bufferFormat=format;
            verify(api.nvOFCreateGPUBufferCuda(handle,&d,NV_OF_CUDA_BUFFER_TYPE_CUDEVICEPTR,&b));
            ptr=api.nvOFGPUBufferGetCUdeviceptr(b);NV_OF_CUDA_BUFFER_STRIDE_INFO s{};verify(api.nvOFGPUBufferGetStrideInfo(b,&s));pitchBytes=int(s.strideInfo[0].strideXInBytes);
            if(!ptr||!s.numPlanes||pitchBytes<x*(format==NV_OF_BUFFER_FORMAT_SHORT2?4:1))throw std::runtime_error("Invalid NVOFA buffer pitch");
        };
        for(int i=0;i<2;i++)alloc(images[i],input[i],pitch[i],w,h,NV_OF_BUFFER_USAGE_INPUT,NV_OF_BUFFER_FORMAT_GRAYSCALE8);
        gw=(w+1)/2;gh=(h+1)/2;for(int i=0;i<2;i++)alloc(vectors[i],field[i],fieldPitch[i],gw,gh,NV_OF_BUFFER_USAGE_OUTPUT,NV_OF_BUFFER_FORMAT_SHORT2);
    }
    void run(bool reset){NV_OF_EXECUTE_INPUT_PARAMS in{};NV_OF_EXECUTE_OUTPUT_PARAMS out{};in.inputFrame=images[index];in.referenceFrame=images[index^1];in.disableTemporalHints=reset?NV_OF_TRUE:NV_OF_FALSE;out.outputBuffer=vectors[index];verify(api.nvOFExecute(handle,&in,&out));}
    void close(){if(handle){for(auto b:images)if(b)api.nvOFDestroyGPUBufferCuda(b);for(auto b:vectors)if(b)api.nvOFDestroyGPUBufferCuda(b);api.nvOFDestroy(handle);}if(dll)FreeLibrary(dll);handle=nullptr;dll=nullptr;}
    ~Optical(){close();}
};
