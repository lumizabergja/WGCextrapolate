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

struct Global {
    HMODULE lib{};
    NV_OF_CUDA_API_FUNCTION_LIST api{};
    NvOFHandle session{};
    Plane inputs[3],vectors,globalVector;
    int pitch{};
    CUmodule module{};
    CUfunction gray{},validate{},warp{},classify{},feather{};
    CUstream stream{},remap{};
    CUevent mapped{};
    CUdeviceptr shift{},history{},mask{};
    int w{},h{},stride{},valid{},local{};
    bool protect=true;
    int profile=1;
    float fx=0,fy=0;
    void allocate(Plane& p,bool output,bool global=false){
        NV_OF_BUFFER_DESCRIPTOR desc{};
        desc.width=output?(w+3)/4:w;
        desc.height=output?(h+3)/4:h;
        desc.bufferUsage=output?NV_OF_BUFFER_USAGE_OUTPUT:NV_OF_BUFFER_USAGE_INPUT;
        desc.bufferFormat=output?NV_OF_BUFFER_FORMAT_SHORT2:NV_OF_BUFFER_FORMAT_GRAYSCALE8;
        if(global){
            desc.width=desc.height=1;
            desc.bufferUsage=NV_OF_BUFFER_USAGE_GLOBAL_FLOW;
        }
        ofCheck(api.nvOFCreateGPUBufferCuda(session,&desc,NV_OF_CUDA_BUFFER_TYPE_CUDEVICEPTR,&p.handle),global?"NVOFA global vector allocation":"NVOFA plane allocation");
        p.ptr=api.nvOFGPUBufferGetCUdeviceptr(p.handle);
        NV_OF_CUDA_BUFFER_STRIDE_INFO layout{};
        ofCheck(api.nvOFGPUBufferGetStrideInfo(p.handle,&layout),"NVOFA layout");
        p.bytes=layout.strideInfo[0].strideXInBytes;
        if(!p.ptr||!layout.numPlanes||p.bytes<int(desc.width)*(output?4:1)||(output&&p.bytes%4))
            throw std::runtime_error("Invalid NVOFA pitch");
    }
    void init(const Capture& src,int mode,int fov){
        profile=mode;
        w=src.width; h=src.height; stride=src.stride;
        if(mode==3){fx=w*.5f;fy=h*(2.f/3.f);}
        if(mode==4)fx=fy=h*(2.f/3.f);
        if(mode==5)fx=fy=w*.5f/std::tan(fov*.00872664626f);
        if(w<320||h<256) throw std::runtime_error("Minimum capture 320 x 256");
        check(cuStreamCreate(&stream,CU_STREAM_NON_BLOCKING));
        check(cuStreamCreate(&remap,CU_STREAM_NON_BLOCKING));
        check(cuEventCreate(&mapped,CU_EVENT_DISABLE_TIMING));
        check(cuModuleLoadData(&module,ptx));
        check(cuModuleGetFunction(&gray,module,"luminance"));
        check(cuModuleGetFunction(&validate,module,"validateGlobal"));
        check(cuModuleGetFunction(&warp,module,"predict"));
        if(protect){
            check(cuModuleGetFunction(&classify,module,"classify"));
            check(cuModuleGetFunction(&feather,module,"feather"));
            check(cuMemAlloc(&history,size_t(w)*h));
            check(cuMemAlloc(&mask,size_t(w)*h));
        }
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
        opts.enableGlobalFlow=NV_OF_TRUE;
        ofCheck(api.nvOFInit(session,&opts),"NVOFA 4x4 FAST Global Flow");
        for(auto& p:inputs) allocate(p,false);
        allocate(vectors,true);
        allocate(globalVector,true,true);
        pitch=inputs[0].bytes;
        if(inputs[1].bytes!=pitch||inputs[2].bytes!=pitch)throw std::runtime_error("Mismatched NVOFA luma pitch");
        check(cuMemAlloc(&shift,5*sizeof(float)));
        check(cuMemsetD32Async(shift,0,5,stream));
    }
    void convert(CUdeviceptr color){
        std::rotate(inputs,inputs+2,inputs+3);
        void* args[]={&color,&stride,&inputs[0].ptr,&pitch,&w,&h};
        launch(gray,args);
    }
    void estimate(){
        NV_OF_EXECUTE_INPUT_PARAMS in{};
        in.inputFrame=inputs[1].handle;
        in.referenceFrame=inputs[0].handle;
        in.disableTemporalHints=NV_OF_TRUE;
        NV_OF_EXECUTE_OUTPUT_PARAMS out{};
        out.outputBuffer=vectors.handle;
        out.globalFlowBuffer=globalVector.handle;
        ofCheck(api.nvOFExecute(session,&in,&out),"NVOFA Global Flow execute");
        void* args[]={&globalVector.ptr,&inputs[1].ptr,&inputs[0].ptr,&w,&h,&pitch,&fx,&fy,&shift};
        check(cuLaunchKernel(validate,1,1,1,256,1,1,0,stream,args,nullptr));
        if(protect){
            int reset=valid==0;
            void* classifyArgs[]={&inputs[0].ptr,&inputs[1].ptr,&history,&w,&h,&shift,&fx,&fy,&reset,&pitch};
            launch(classify,classifyArgs);
            void* featherArgs[]={&history,&mask,&w,&h};
            launch(feather,featherArgs);
        }
        valid=std::min(2,valid+1);
    }
    void generate(CUdeviceptr color,CUdeviceptr dest,float fraction){
        int use=local&&valid>=2&&profile<=2;
        void* args[]={&color,&stride,&dest,&w,&h,&fraction,&shift,&inputs[0].ptr,&inputs[1].ptr,&inputs[2].ptr,&use,&mask,&fx,&fy,&pitch};
        launch(warp,args);
    }
    void launch(CUfunction fn,void** args){
        check(cuLaunchKernel(fn,(w+31)/32,(h+7)/8,1,32,8,1,0,stream,args,nullptr));
    }
    ~Global(){
        if(remap) cuStreamSynchronize(remap);
        if(stream) cuStreamSynchronize(stream);
        for(auto p:{inputs[0],inputs[1],inputs[2],vectors,globalVector})
            if(p.handle) api.nvOFDestroyGPUBufferCuda(p.handle);
        if(session) api.nvOFDestroy(session);
        if(lib) FreeLibrary(lib);
        if(mask)cuMemFree(mask);
        if(history)cuMemFree(history);
        if(shift) cuMemFree(shift);
        if(module) cuModuleUnload(module);
        if(mapped) cuEventDestroy(mapped);
        if(remap) cuStreamDestroy(remap);
        if(stream) cuStreamDestroy(stream);
    }
};
