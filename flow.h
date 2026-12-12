#pragma once
#include <nvOpticalFlowCuda.h>
#include "ptx.h"

void ofCheck(NV_OF_STATUS status,const char* stage){
    if(status!=NV_OF_SUCCESS) throw std::runtime_error(std::string(stage)+" status "+std::to_string(status));
}

struct Plane {
    NvOFGPUBufferHandle handle{};
    CUdeviceptr ptr{};
    int bytes{};
};

struct Flow {
    HMODULE lib{};
    NV_OF_CUDA_API_FUNCTION_LIST api{};
    NvOFHandle session{};
    CUmodule module{};
    CUfunction gray{},warp{},tracker{};
    CUdeviceptr state{},masked{},middle{},code{};
    CUfunction conditionFn{},filterFn{};
    void enableInteractive(){
        check(cuModuleGetFunction(&conditionFn,module,"condition6"));
        check(cuModuleGetFunction(&filterFn,module,"filter6"));
        size_t pixels=size_t(w)*h;
        check(cuMemAlloc(&masked,pixels*4));
        check(cuMemAlloc(&middle,pixels*4));
        check(cuMemAlloc(&code,pixels*8));
    }
    bool tracked=false;
    CUstream stream{};
    Plane inputs[2],vectors;
    int w{},h{},stride{},index{};

    void allocate(Plane& p,bool output){
        NV_OF_BUFFER_DESCRIPTOR desc{};
        desc.width=output?(w+3)/4:w;
        desc.height=output?(h+3)/4:h;
        desc.bufferUsage=output?NV_OF_BUFFER_USAGE_OUTPUT:NV_OF_BUFFER_USAGE_INPUT;
        desc.bufferFormat=output?NV_OF_BUFFER_FORMAT_SHORT2:NV_OF_BUFFER_FORMAT_GRAYSCALE8;
        ofCheck(api.nvOFCreateGPUBufferCuda(session,&desc,NV_OF_CUDA_BUFFER_TYPE_CUDEVICEPTR,&p.handle),"NVOFA allocation");
        p.ptr=api.nvOFGPUBufferGetCUdeviceptr(p.handle);
        NV_OF_CUDA_BUFFER_STRIDE_INFO layout{};
        ofCheck(api.nvOFGPUBufferGetStrideInfo(p.handle,&layout),"NVOFA layout");
        p.bytes=layout.strideInfo[0].strideXInBytes;
        if(!p.ptr||!layout.numPlanes||p.bytes<int(desc.width)*(output?4:1)||(output&&p.bytes%4))
            throw std::runtime_error("Invalid NVOFA pitch");
    }
    void init(const Capture& src){
        w=src.width; h=src.height; stride=src.stride;
        check(cuStreamCreate(&stream,CU_STREAM_NON_BLOCKING));
        check(cuModuleLoadData(&module,ptx));
        check(cuModuleGetFunction(&gray,module,"luminance"));
        check(cuModuleGetFunction(&warp,module,"predict"));
        check(cuModuleGetFunction(&tracker,module,"track"));
        check(cuMemAlloc(&state,6*sizeof(float)));
        resetTracking();
        lib=LoadLibraryExW(L"nvofapi64.dll",nullptr,LOAD_LIBRARY_SEARCH_SYSTEM32);
        using Factory=NV_OF_STATUS(NVOFAPI*)(uint32_t,NV_OF_CUDA_API_FUNCTION_LIST*);
        ofCheck(symbol<Factory>(lib,"NvOFAPICreateInstanceCuda")(NV_OF_API_VERSION,&api),"NVOFA API");
        ofCheck(api.nvCreateOpticalFlowCuda(src.ctx,&session),"NVOFA session");
        ofCheck(api.nvOFSetIOCudaStreams(session,stream,stream),"NVOFA stream");
        NV_OF_INIT_PARAMS opts{};
        opts.width=w;
        opts.height=h;
        opts.mode=NV_OF_MODE_OPTICALFLOW;
        opts.inputBufferFormat=NV_OF_BUFFER_FORMAT_GRAYSCALE8;
        opts.outGridSize=NV_OF_OUTPUT_VECTOR_GRID_SIZE_4;
        opts.hintGridSize=NV_OF_HINT_VECTOR_GRID_SIZE_UNDEFINED;
        opts.perfLevel=NV_OF_PERF_LEVEL_FAST;
        opts.enableOutputCost=NV_OF_FALSE;
        opts.enableExternalHints=NV_OF_FALSE;
        opts.predDirection=NV_OF_PRED_DIRECTION_FORWARD;
        ofCheck(api.nvOFInit(session,&opts),"NVOFA 4x4 FAST");
        for(auto& p:inputs) allocate(p,false);
        allocate(vectors,true);
    }
    void convert(CUdeviceptr color){
        index^=1;
        auto& p=inputs[index];
        void* args[]={&color,&stride,&p.ptr,&p.bytes,&w,&h};
        launch(gray,args);
    }
    void estimate(){
        NV_OF_EXECUTE_INPUT_PARAMS in{};
        in.inputFrame=inputs[index].handle;
        in.referenceFrame=inputs[index^1].handle;
        in.disableTemporalHints=NV_OF_TRUE;
        NV_OF_EXECUTE_OUTPUT_PARAMS out{};
        out.outputBuffer=vectors.handle;
        ofCheck(api.nvOFExecute(session,&in,&out),"NVOFA execute");
    }
    void resetTracking(){
        check(cuMemsetD32Async(state,0,6,stream));
        tracked=false;
    }
    void track(Correction input){
        int pitch=vectors.bytes/4;
        void* args[]={&vectors.ptr,&pitch,&w,&h,&input.oldX,&input.oldY,&state};
        check(cuLaunchKernel(tracker,1,1,1,128,1,1,0,stream,args,nullptr));
        tracked=true;
    }
    void generate(CUdeviceptr color,CUdeviceptr dest,float fraction,Options opt,Correction c){
        int pitch=vectors.bytes/4;
        auto& prev=inputs[index^1];
        // Null for a lone or stale anchor. Never read uninitialized NVOFA data.
        bool pair=fraction>0 || tracked;
        CUdeviceptr mv=pair?vectors.ptr:0, prior=pair?prev.ptr:0;
        CUdeviceptr pose=tracked?state:0;
        void* args[]={&color,&stride,&mv,&pitch,&dest,&w,&h,&fraction,
                      &opt.mask,&opt.radius,&c.x,&c.y,&c.oldX,&c.oldY,&prior,&prev.bytes,&pose};
        if(!opt.interactive){launch(warp,args);return;}
        void* features[]={&color,&stride,&mv,&pitch,&masked,&w,&h,&fraction,
                   &opt.mask,&opt.radius,&c.x,&c.y,&c.oldX,&c.oldY,&prior,&prev.bytes,&pose,&code};
        launch(conditionFn,features);
        int axis=0;
        void* horiz[]={&masked,&masked,&middle,&code,&w,&h,&axis};
        launch(filterFn,horiz);
        axis=1;
        void* vert[]={&middle,&masked,&dest,&code,&w,&h,&axis};
        launch(filterFn,vert);
    }
    void launch(CUfunction fn,void** args){
        check(cuLaunchKernel(fn,(w+31)/32,(h+7)/8,1,32,8,1,0,stream,args,nullptr));
    }
    ~Flow(){
        if(stream) cuStreamSynchronize(stream);
        for(auto ptr:{state,masked,middle,code}) if(ptr) cuMemFree(ptr);
        for(auto p:{inputs[0],inputs[1],vectors})
            if(p.handle) api.nvOFDestroyGPUBufferCuda(p.handle);
        if(session) api.nvOFDestroy(session);
        if(lib) FreeLibrary(lib);
        if(module) cuModuleUnload(module);
        if(stream) cuStreamDestroy(stream);
    }
};
