#pragma once
#include "ptx.h"
struct Global {
    CUmodule module{};
    CUfunction gray{},score{},choose{},warp{};
    CUstream stream{},remap{};
    CUevent mapped{};
    CUdeviceptr planes[3]{},cost{},shift{};
    int w{},h{},stride{},valid{},local{};
    int profile=1;
    float fx=0,fy=0;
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
        check(cuModuleGetFunction(&score,module,"score"));
        check(cuModuleGetFunction(&choose,module,"choose"));
        check(cuModuleGetFunction(&warp,module,"predict"));
        for(auto& p:planes) check(cuMemAlloc(&p,size_t(w)*h));
        check(cuMemAlloc(&cost,4225*sizeof(int)));
        check(cuMemAlloc(&shift,5*sizeof(int)));
        check(cuMemsetD32Async(shift,0,5,stream));
    }
    void convert(CUdeviceptr color){
        std::rotate(planes,planes+2,planes+3);
        void* args[]={&color,&stride,&planes[0],&w,&h};
        launch(gray,args);
    }
    void estimate(){
        void* args[]={&planes[1],&planes[0],&w,&h,&cost,&fx,&fy};
        check(cuLaunchKernel(score,4225,1,1,256,1,1,0,stream,args,nullptr));
        void* pick[]={&cost,&shift};
        check(cuLaunchKernel(choose,1,1,1,256,1,1,0,stream,pick,nullptr));
        valid=std::min(2,valid+1);
    }
    void generate(CUdeviceptr color,CUdeviceptr dest,float fraction,int mx,int my){
        int use=local&&valid>=2&&profile<=2;
        void* args[]={&color,&stride,&dest,&w,&h,&fraction,&shift,&planes[0],&planes[1],&planes[2],&use,&mx,&my,&profile,&fx,&fy};
        launch(warp,args);
    }
    void launch(CUfunction fn,void** args){
        check(cuLaunchKernel(fn,(w+31)/32,(h+7)/8,1,32,8,1,0,stream,args,nullptr));
    }
    ~Global(){
        if(remap) cuStreamSynchronize(remap);
        if(stream) cuStreamSynchronize(stream);
        for(auto p:planes) if(p) cuMemFree(p);
        if(cost) cuMemFree(cost);
        if(shift) cuMemFree(shift);
        if(module) cuModuleUnload(module);
        if(mapped) cuEventDestroy(mapped);
        if(remap) cuStreamDestroy(remap);
        if(stream) cuStreamDestroy(stream);
    }
};
