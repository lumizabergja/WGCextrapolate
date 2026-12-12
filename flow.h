#pragma once
#include "ptx.h"
struct Global {
    CUmodule module{};
    CUfunction prep{},score{},choose{},warp{},hud{};
    CUstream stream{},direct{};
    CUdeviceptr planes[3]{},smallPlanes[2]{},cost{},shift{},history[2]{},mask{};
    int w{},h{},stride{},valid{},local{},profile=1;
    bool protect=true;
    int* result=nullptr; // pinned host snapshot, read only after the analysis event
    bool recover=false;
    float fx=0,fy=0;
    // direct only releases newly captured resources for the real draw.
    // The work stream owns all remaps, analyses and prediction reads.
    void init(const Capture& src,int mode,int fov){
        profile=mode;
        w=src.width;h=src.height;stride=src.stride;
        if(mode==3){fx=w*.5f;fy=h*(2.f/3.f);}
        if(mode==4)fx=fy=h*(2.f/3.f);
        if(mode==5)fx=fy=w*.5f/std::tan(fov*.00872664626f);
        if(w<320||h<256) throw std::runtime_error("Minimum capture 320 x 256");
        if(profile>2)local=0;
        int least{},greatest{};
        check(cuCtxGetStreamPriorityRange(&least,&greatest));
        check(cuStreamCreateWithPriority(&direct,CU_STREAM_NON_BLOCKING,greatest));
        check(cuStreamCreateWithPriority(&stream,CU_STREAM_NON_BLOCKING,least));
        check(cuModuleLoadData(&module,ptx));
        check(cuModuleGetFunction(&prep,module,"prepare"));
        check(cuModuleGetFunction(&score,module,"score"));
        check(cuModuleGetFunction(&choose,module,"choose"));
        check(cuModuleGetFunction(&warp,module,"predict"));
        if(protect){
            check(cuModuleGetFunction(&hud,module,"protectHud"));
            for(auto& p:history)check(cuMemAlloc(&p,size_t(w)*h));
            check(cuMemAlloc(&mask,size_t(w)*h));
        }
        // Two frames suffice unless the optional brightness trend is used.
        for(int i=0;i<(local?3:2);i++)check(cuMemAlloc(&planes[i],size_t(w)*h));
        for(auto& p:smallPlanes)check(cuMemAlloc(&p,size_t(w/4)*(h/4)));
        check(cuMemAlloc(&cost,1090*sizeof(int)));
        check(cuMemAlloc(&shift,7*sizeof(int)));
        check(cuMemsetD32Async(shift,0,7,stream));
        check(cuMemAllocHost(reinterpret_cast<void**>(&result),7*sizeof(int)));
        std::fill(result,result+7,0);
    }
    void prepare(CUdeviceptr color,bool continuous){
        if(!continuous)valid=0;
        if(local)std::rotate(planes,planes+2,planes+3);
        else std::swap(planes[0],planes[1]);
        std::swap(smallPlanes[0],smallPlanes[1]);
        void* args[]={&color,&stride,&planes[0],&smallPlanes[0],&w,&h};
        launch(prep,args);
        if(valid==0){
            check(cuMemsetD32Async(shift,0,7,stream));
            valid=1;
            if(protect)check(cuMemsetD8Async(mask,0,size_t(w)*h,stream));
            check(cuMemcpyDtoHAsync(result,shift,7*sizeof(int),stream));
            return;
        }
        int wide=recover?1:0;
        for(int stage=0;stage<2;stage++){
            auto* p=stage?planes:smallPlanes;
            void* search[]={&p[1],&p[0],&w,&h,&cost,&fx,&fy,&shift,&stage,&wide};
            check(cuLaunchKernel(score,stage?(wide?171:99):(wide?1089:289),1,1,256,1,1,0,stream,search,nullptr));
            void* pick[]={&cost,&shift,&stage,&wide};
            check(cuLaunchKernel(choose,1,1,1,256,1,1,0,stream,pick,nullptr));
        }
        if(protect){
            int reset=valid==1;
            void* tile[]={&planes[0],&planes[1],&history[0],&history[1],&mask,&w,&h,&shift,&fx,&fy,&reset};
            check(cuLaunchKernel(hud,(w+31)/32,(h+15)/16,1,32,8,1,0,stream,tile,nullptr));
            std::swap(history[0],history[1]);
        }
        valid=std::min(3,valid+1);
        check(cuMemcpyDtoHAsync(result,shift,7*sizeof(int),stream));
    }
    void generate(CUdeviceptr color,CUdeviceptr dest,float fraction){
        int use=local&&valid>=3;
        CUdeviceptr refined=shift+5*sizeof(int);
        void* args[]={&color,&stride,&dest,&w,&h,&fraction,&shift,&planes[0],&planes[1],&planes[2],&use,&mask,&fx,&fy,&refined};
        launch(warp,args);
    }
    void launch(CUfunction fn,void** args){
        check(cuLaunchKernel(fn,(w+31)/32,(h+7)/8,1,32,8,1,0,stream,args,nullptr));
    }
    ~Global(){
        if(direct)cuStreamSynchronize(direct);
        if(stream)cuStreamSynchronize(stream);
        for(auto p:planes)if(p)cuMemFree(p);
        for(auto p:smallPlanes)if(p)cuMemFree(p);
        for(auto p:history)if(p)cuMemFree(p);
        if(mask)cuMemFree(mask);
        if(result)cuMemFreeHost(result);
        if(cost)cuMemFree(cost);
        if(shift)cuMemFree(shift);
        if(module)cuModuleUnload(module);
        if(direct)cuStreamDestroy(direct);
        if(stream)cuStreamDestroy(stream);
    }
};
