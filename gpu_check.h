#pragma once
#include <vector>
#include <sstream>
#include <iomanip>
// Optional diagnostic only. No window is captured and no game is needed.
// All synchronous copies and waits below stay out of the live presenter.
struct TestBuffer {
    CUdeviceptr address{};
    void allocate(size_t bytes){check(cuMemAlloc(&address,bytes));}
    ~TestBuffer(){if(address)cuMemFree(address);}
};
#include "scene.h"
inline void runCase(std::wostringstream& report,int w,int h,int mode){
    const int stride=w+16;
    const size_t pixels=size_t(w)*h;
    Capture format;
    format.width=w;format.height=h;format.stride=stride;
    TestBuffer ref,cur,out;
    ref.allocate(size_t(stride)*h*4);
    cur.allocate(size_t(stride)*h*4);
    out.allocate(pixels*4);
    Global g;
    g.init(format,mode,90);
    std::vector<unsigned> image(size_t(stride)*h);
    for(int frame=0;frame<2;frame++){
        makeScene(image.data(),w,h,stride,mode,frame);
        check(cuMemcpyHtoD(frame?cur.address:ref.address,image.data(),image.size()*4));
    }
    Distribution analysis,warp;
    GpuSpan a,b;
    a.init();b.init();
    for(int i=0;i<136;i++){
        g.prepare(ref.address,false);
        a.start(g.stream);g.prepare(cur.address,true);a.finish(g.stream);
        b.start(g.stream);g.generate(cur.address,out.address,.5f);b.finish(g.stream);
        check(cuEventSynchronize(b.end));
        double aa=a.take(),bb=b.take();
        if(i>=8){analysis.add(aa);warp.add(bb);}
    }
    int shift[5]{};
    check(cuMemcpyDtoH(shift,g.shift,sizeof shift));
    if(shift[0]!=8||shift[1]!=4||!shift[4])throw std::runtime_error("GPU motion validation failed");
    std::vector<unsigned char> gray(pixels),reduced(pixels/16);
    check(cuMemcpyDtoH(gray.data(),g.planes[0],pixels));
    check(cuMemcpyDtoH(reduced.data(),g.smallPlanes[0],reduced.size()));
    for(int y=0;y<h;y++)for(int x=0;x<w;x++){
        if(gray[y*w+x]!=(image[y*stride+x]&255))throw std::runtime_error("GPU luma mismatch");
        if(x%4==0&&y%4==0){
            int sum=0;
            for(int j=0;j<4;j++)for(int k=0;k<4;k++)sum+=gray[(y+j)*w+x+k];
            if(reduced[(y/4)*(w/4)+x/4]!=(sum+8)/16)throw std::runtime_error("GPU downsample mismatch");
        }
    }
    unsigned center=0;
    check(cuMemcpyDtoH(&center,out.address+4*((h/2)*w+w/2),4));
    if(center!=0xffffffffu)throw std::runtime_error("GPU HUD sample mismatch");
    report<<w<<L" x "<<h<<(mode==2?L" scrolling":L" perspective")<<L"\n"
          <<L"Analysis p50 / p95     "<<analysis.quantile(50)<<L" / "<<analysis.quantile(95)<<L" us\n"
          <<L"Prediction p50 / p95   "<<warp.quantile(50)<<L" / "<<warp.quantile(95)<<L" us\n\n";
}
inline int checkGpu(){
    CUdevice device{};
    CUcontext ctx{};
    int result=1;
    bool pushed=false;
    try{
        check(cuInit(0));check(cuDeviceGet(&device,0));
        check(cuDevicePrimaryCtxRetain(&ctx,device));check(cuCtxPushCurrent(ctx));pushed=true;
        char name[256]{};check(cuDeviceGetName(name,sizeof name,device));
        std::wostringstream report;
        report<<L"CUDA check passed on "<<name<<L"\n128 measured synthetic pairs per case, HUD on\n\n";
        runCase(report,1920,1080,2);
        runCase(report,1280,960,3);
        report<<L"CUDA kernel intervals only. Capture, display and input delay are excluded.";
        MessageBoxW(nullptr,report.str().c_str(),L"FG V10 GPU check",MB_OK|MB_ICONINFORMATION);
        result=0;
    }catch(const std::exception& e){MessageBoxA(nullptr,e.what(),"FG V10 GPU check failed",MB_OK|MB_ICONERROR);}
    if(pushed){CUcontext old{};cuCtxPopCurrent(&old);}
    if(ctx)cuDevicePrimaryCtxRelease(device);
    return result;
}
