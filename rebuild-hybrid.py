# Rebuild a hybrid from the existing checked V2 reconstruction.
from pathlib import Path
import shutil, zipfile, re, hashlib
src=Path("base/adaptive/Source")
assert src.is_dir()
with zipfile.ZipFile("base/V3-source.zip") as z:
    for name in ["fg.ico","app.rc","app.manifest","warp_api.def"]:
        if not (src/name).exists():
            (src/name).write_bytes(z.read("FG/Source/"+name))
def edit(name, replacements):
    p=src/name
    s=p.read_text(encoding="utf-8")
    for old,new in replacements:
        if s.count(old)!=1:
            raise RuntimeError(f"{name}: unexpected source anchor: {old[:120]}")
        s=s.replace(old,new,1)
    p.write_text(s,encoding="utf-8")
def write(name,s):
    (src/name).write_text(s,encoding="utf-8")

write("fixed_clock.h",r'''#pragma once
#include <cmath>
struct FixedClock {
    static constexpr double step=1./320.;
    double next{};
    void reset(double now){next=now;}
    int advance(double now){
        next+=step;int missed=0;
        if(next<=now){missed=int(std::floor((now-next)/step))+1;next+=missed*step;}
        return missed;
    }
};
''')
write("optical.h",r'''#pragma once
#include <nvOpticalFlowCuda.h>
struct Optical {
    HMODULE dll{}; NV_OF_CUDA_API_FUNCTION_LIST api{}; NvOFHandle handle{};
    NvOFGPUBufferHandle images[2]{}, vectors{}; CUdeviceptr input[2]{}, field{};
    int pitch[2]{}, fieldPitch{}, gw{},gh{},index{};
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
        gw=(w+1)/2;gh=(h+1)/2;alloc(vectors,field,fieldPitch,gw,gh,NV_OF_BUFFER_USAGE_OUTPUT,NV_OF_BUFFER_FORMAT_SHORT2);
    }
    void run(bool reset){NV_OF_EXECUTE_INPUT_PARAMS in{};NV_OF_EXECUTE_OUTPUT_PARAMS out{};in.inputFrame=images[index];in.referenceFrame=images[index^1];in.disableTemporalHints=reset?NV_OF_TRUE:NV_OF_FALSE;out.outputBuffer=vectors;verify(api.nvOFExecute(handle,&in,&out));}
    void close(){if(handle){for(auto b:images)if(b)api.nvOFDestroyGPUBufferCuda(b);if(vectors)api.nvOFDestroyGPUBufferCuda(vectors);api.nvOFDestroy(handle);}if(dll)FreeLibrary(dll);handle=nullptr;dll=nullptr;}
    ~Optical(){close();}
};
''')
write("motion_weights.h",r'''// Synthetic-only pretrained weights.
#ifdef CPU_TEST
#define MOTION_CONST static constexpr
#else
#define MOTION_CONST __device__ __constant__
#endif
MOTION_CONST float motionW[72] = {2.653174475e-01f,3.684087829e-01f,1.246317432e+00f,1.067107778e+00f,1.265528120e-01f,2.927036636e-01f,-9.482311118e-01f,-3.161426975e-01f,2.560333624e-01f,6.273037667e-01f,-6.477235595e-01f,-6.620575944e-01f,4.120513825e-01f,5.880126403e-01f,-8.735821825e-01f,2.634396407e-01f,1.075723986e+00f,1.340330256e-02f,7.210722602e-01f,8.284467818e-01f,-5.992836324e-01f,-3.505723650e-01f,-1.074705175e+00f,-9.167807463e-01f,-1.585140500e-01f,5.319480052e-01f,4.184102840e-01f,-3.830227041e-01f,-1.397353514e+00f,-1.563494472e-02f,7.288996310e-01f,2.881789856e-01f,4.313210232e-01f,1.591575638e+00f,1.194969896e+00f,-1.397522997e-01f,-1.763347826e+00f,9.994297519e-01f,-3.734820508e-01f,4.268342684e-01f,-7.298734009e-01f,2.838523380e-01f,-6.858974408e-01f,3.473815011e-01f,-5.859213531e-01f,-3.282317724e-01f,-6.375996219e-01f,3.242588216e-01f,1.953102471e-01f,2.023066851e-01f,-7.330044074e-01f,-1.226202580e-01f,-8.761308877e-01f,-3.193262009e-01f,1.504301454e-01f,8.746044489e-02f,1.195679548e+00f,1.265343259e-01f,-2.127951953e-01f,-6.327156852e-01f,3.927618808e-01f,-3.943719013e-01f,1.018876917e+00f,-1.747304632e+00f,-5.791743751e-01f,-1.042914584e+00f,-1.050967044e+00f,-9.889608216e-02f,-4.561507572e-01f,-2.917435997e-01f,5.123225301e-01f,1.061443287e+00f};
MOTION_CONST float motionB[24] = {-6.638266610e-01f,4.029781243e-01f,2.435994234e-01f,3.102554899e-01f,-5.600196877e-01f,-4.248897066e-01f,-7.283019712e-01f,4.677301213e-01f,3.104635207e-01f,4.783308743e-01f,6.486837052e-01f,-2.988677328e-01f,-6.436871330e-01f,-1.025349755e-01f,5.961091342e-01f,2.659290144e-01f,4.237763718e-01f,3.382284064e-01f,-7.761840458e-01f,4.542022601e-01f,-3.340049367e-02f,5.869944337e-01f,-7.612966561e-01f,-2.096048885e-01f};
MOTION_CONST float motionO[24] = {-6.973001426e-02f,6.273442996e-01f,3.387807453e-01f,1.246370551e+00f,1.111653856e+00f,5.036895336e-01f,-9.914778458e-01f,-3.816081588e-02f,1.965076394e-01f,-1.050528417e-02f,-5.715164086e-01f,-1.677302480e-01f,-5.628590947e-01f,-7.911114503e-01f,7.459771819e-01f,-1.778316129e-01f,-4.145125016e-01f,8.876918927e-02f,5.214370198e-01f,-1.794704043e+00f,1.745816610e-01f,-6.116774862e-02f,3.906764817e-01f,-5.188768121e-01f};
MOTION_CONST float motionC[1] = {2.195914326e-01f};
#undef MOTION_CONST
''')
with (src/"kernels.cu").open("a",encoding="utf-8") as f:
    f.write(r'''
#include "motion_weights.h"
__device__ float motionClamp(float v,float lim){return fmaxf(-lim,fminf(lim,v));}
__device__ float motionDelta(float a,float b,float c,float d){
    if(fabsf(d)<.35f)return 0;
    float x=motionClamp((a-d)/8.f,4),y=motionClamp((b-d)/8.f,4),z=motionClamp((c-d)/8.f,4),o=motionC[0];
    for(int i=0;i<24;i++)o+=motionO[i]*fmaxf(0,motionW[3*i]*x+motionW[3*i+1]*y+motionW[3*i+2]*z+motionB[i]);
    return motionClamp(o*8.f,8);
}
#ifndef CPU_TEST
struct MotionCell {float x[4],y[4],ax,ay;int count;};
extern "C" __global__ void ofInput(const Gray* src,Gray* dst,int pitch,int w,int h){
    int x=blockIdx.x*blockDim.x+threadIdx.x,y=blockIdx.y*blockDim.y+threadIdx.y;if(x<w&&y<h)dst[y*pitch+x]=src[y*w+x];
}
__device__ float2 readFlow(const char* f,int pitch,int gw,int gh,int x,int y){
    x=max(0,min(gw-1,x));y=max(0,min(gh-1,y));short2 s=reinterpret_cast<const short2*>(f+y*pitch)[x];return make_float2(s.x/32.f,s.y/32.f);
}
extern "C" __global__ void motionHistory(const char* f,int fp,int gw,int gh,const MotionCell* prev,MotionCell* next,int mw,int mh,float dt,int reset){
    int x=blockIdx.x*blockDim.x+threadIdx.x,y=blockIdx.y*blockDim.y+threadIdx.y;if(x>=mw||y>=mh)return;
    float2 v=readFlow(f,fp,gw,gh,x*4+2,y*4+2);int px=int(floorf(x+.5f+v.x/8.f)),py=int(floorf(y+.5f+v.y/8.f));
    MotionCell cell{};if(!reset&&px>=0&&px<mw&&py>=0&&py<mh)cell=prev[py*mw+px];
    float vx=motionClamp(v.x/dt,128),vy=motionClamp(v.y/dt,128);
    for(int i=0;i<3;i++){cell.x[i]=cell.x[i+1];cell.y[i]=cell.y[i+1];}cell.x[3]=vx;cell.y[3]=vy;cell.count=min(4,cell.count+1);
    cell.ax=cell.ay=0;if(cell.count==4){cell.ax=motionDelta(cell.x[0],cell.x[1],cell.x[2],vx);cell.ay=motionDelta(cell.y[0],cell.y[1],cell.y[2],vy);}
    next[y*mw+x]=cell;
}
extern "C" __global__ void hybridPredict(const uchar4* color,int stride,uchar4* dst,int pitch,int w,int h,float t,const char* f,int fp,int gw,int gh,const MotionCell* mem,int mw,float dt,const Gray* mask){
    int x=blockIdx.x*blockDim.x+threadIdx.x,y=blockIdx.y*blockDim.y+threadIdx.y;if(x>=w||y>=h)return;int i=y*w+x,o=y*pitch+x;uchar4 here=color[y*stride+x];
    if(t<=0||(mask&&mask[i]==255)){dst[o]=here;return;}
    auto v=readFlow(f,fp,gw,gh,x/2,y/2);auto m=mem[(y/8)*mw+x/8];
    float dx=v.x/dt,dy=v.y/dt;float agree=fmaxf(0.f,1.f-(fabsf(dx-m.x[3])+fabsf(dy-m.y[3]))/8.f);
    float q=.5f*(t*dt)*((t+1.f)*dt)*agree;
    float sx=x+t*v.x+q*m.ax,sy=y+t*v.y+q*m.ay;
    if(sx<0||sy<0||sx>w-1||sy>h-1){dst[o]=here;return;}
    int l=int(sx),r=min(w-1,l+1),a=int(sy),b=min(h-1,a+1),keep=0;
    if(mask)keep=max(int(mask[i]),int(mix4(mask[a*w+l],mask[a*w+r],mask[b*w+l],mask[b*w+r],sx-l,sy-a)));
    uchar4 A=color[a*stride+l],B=color[a*stride+r],C=color[b*stride+l],D=color[b*stride+r];
    uchar4 vout=make_uchar4(mix4(A.x,B.x,C.x,D.x,sx-l,sy-a),mix4(A.y,B.y,C.y,D.y,sx-l,sy-a),mix4(A.z,B.z,C.z,D.z,sx-l,sy-a),255);
    dst[o]=keep?make_uchar4(restore(vout.x,here.x,keep),restore(vout.y,here.y,keep),restore(vout.z,here.z,keep),255):vout;
}
#endif
''')
edit("flow.h",[
    ('#include "device.inc"','#include "device.inc"\n#include "optical.h"'),
    ('    int deviceSM{};','''    int deviceSM{};
    Optical ofa; CUfunction ofInput{},motionHistory{},hybridPredict{};
    CUdeviceptr motion[2]{};int mw{},mh{},motionIndex{},pairs{};float motionDt=1.f;bool hybrid=false;
    bool hybridReady()const{return hybrid&&pairs>0;}'''),
    ('Buffer* outputMask=nullptr){','Buffer* outputMask=nullptr,bool enableHybrid=false){'),
    ('        std::fill(result,result+7,0);','''        std::fill(result,result+7,0);
        hybrid=enableHybrid&&!outputMask;
        if(hybrid){
            ofa.init(w,h,stream);mw=(w+7)/8;mh=(h+7)/8;
            for(auto& m:motion)check(cuMemAlloc(&m,size_t(mw)*mh*44));
            check(cuModuleGetFunction(&ofInput,module,"ofInput"));
            check(cuModuleGetFunction(&motionHistory,module,"motionHistory"));
            check(cuModuleGetFunction(&hybridPredict,module,"hybridPredict"));
        }'''),
    ('void prepare(CUdeviceptr color,bool continuous){\n        if(!continuous)valid=0;','void prepare(CUdeviceptr color,bool continuous,double seconds=1./60.){\n        if(!continuous){valid=0;pairs=0;}'),
    ('        launch(prep,args);','''        launch(prep,args);
        if(hybrid){
            ofa.index^=1;
            void* copy[]={&planes[0],&ofa.input[ofa.index],&ofa.pitch[ofa.index],&w,&h};launch(ofInput,copy);
            if(valid){
                float dt=float(std::clamp(seconds*60.,.03,6.));motionDt=dt;int reset=pairs==0;
                ofa.run(reset);motionIndex^=1;
                void* a[]={&ofa.field,&ofa.fieldPitch,&ofa.gw,&ofa.gh,&motion[motionIndex^1],&motion[motionIndex],&mw,&mh,&dt,&reset};
                check(cuLaunchKernel(motionHistory,(mw+15)/16,(mh+7)/8,1,16,8,1,0,stream,a,nullptr));++pairs;
            }
        }'''),
    ('void generate(CUdeviceptr color,CUdeviceptr dest,float fraction){','''void generate(CUdeviceptr color,CUdeviceptr dest,float fraction){
        if(fraction<=0){void* a[]={&color,&stride,&dest,&pitch,&w,&h};launch(align,a);return;}
        if(hybridReady()){
            void* a[]={&color,&stride,&dest,&pitch,&w,&h,&fraction,&ofa.field,&ofa.fieldPitch,&ofa.gw,&ofa.gh,&motion[motionIndex],&mw,&motionDt,&mask};launch(hybridPredict,a);return;
        }'''),
    ('        if(mask)cuMemFree(mask);','        for(auto m:motion)if(m)cuMemFree(m);\n        if(mask)cuMemFree(mask);'),
    ('        if(module)cuModuleUnload(module);','        ofa.close();\n        if(module)cuModuleUnload(module);')
])
write("hybrid_loop.h",r'''#pragma once
#include "fixed_clock.h"
inline void hybridLoop(Shared& state,Capture& cap,Display& display,Global& flow,
                       GpuSpan& analysis,GpuSpan& pred,CUevent alignedRead){
    Timer timer;Stats stats;Pump pump(cap,state);FixedClock clock;
    bool active=false,have=false;int current=0,out=0,alignIndex=0;
    double stamp=0,prepared=0,gap=0,focusAfter=0,lead=.00045;
    auto stopped=[&]{return bool(state.stop)||!state.focus||pump.failed;};
    auto waitUntil=[&](double t){while(!stopped()&&secondsNow()<t)timer.idle(t,pump.wake.value);};
    auto collect=[&]{if(analysis.pending&&analysis.ready()){
        analysis.pending=false;
        if(flow.valid>=2){int edge=std::max(std::abs(flow.result[0]),std::abs(flow.result[1]));
            if(!flow.result[4])++stats.data.rejected;else if(!edge)++stats.data.still;}
    }};
    SetThreadPriority(GetCurrentThread(),THREAD_PRIORITY_ABOVE_NORMAL);pump.start();state.phase=3;state.native=0;
    while(!state.stop){
        if(pump.failed)throw std::runtime_error(pump.error);
        if(!state.focus){active=false;state.heartbeat=0;WaitForSingleObject(pump.wake.value,10);continue;}
        if(!active){active=true;have=false;prepared=gap=stamp=0;focusAfter=secondsNow();clock.reset(focusAfter);stats=Stats{};stats.since=focusAfter;stats.baseDrops=pump.mailbox.replaced.load();}
        if(!have&&!pump.mailbox.pending()){WaitForSingleObject(pump.wake.value,8);continue;}
        if(!have)clock.reset(secondsNow());
        waitUntil(clock.next-lead);if(stopped())continue;
        auto rc=WaitForSingleObject(display.available.value,2);
        if(rc==WAIT_TIMEOUT){stats.data.cancelled+=1+clock.advance(secondsNow());continue;}
        if(rc!=WAIT_OBJECT_0)throw std::runtime_error("DXGI frame wait failed");
        collect();
        if(pump.mailbox.pending()){
            check(cuEventRecord(pump.reusable[current],flow.stream));
            current=pump.mailbox.take(current);stamp=pump.stamp[current];have=true;
            check(cuStreamWaitEvent(flow.direct,cap.ready[current],0));
            auto* src=&display.raw[current];
            if(display.needsAlign){src=&display.aligned[alignIndex];alignIndex^=1;flow.repack(cap.color[current],src->map(flow.direct));check(cuEventRecord(alignedRead,flow.direct));}
            src->release(flow.direct);waitUntil(clock.next);
            double submitted=0;bool ok=display.present(*src,submitted);
            if(display.needsAlign)check(cuStreamWaitEvent(flow.stream,alignedRead,0));else src->map(flow.stream);
            if(ok){++stats.data.real;stats.submit.add(submitted-stamp);}
            collect();
            if(!analysis.pending){double delta=stamp-prepared;bool continuous=prepared>=focusAfter&&delta>.0005&&delta<=.100;
                gap=continuous?delta:0;flow.prepare(cap.color[current],continuous,delta);analysis.finish(flow.stream);prepared=stamp;}
        }else if(have){
            double age=std::max(0.,clock.next-stamp);
            float amount=0;
            if(!analysis.pending&&prepared==stamp&&gap>0&&age<=.050)amount=float(std::min(1.5,age/gap));
            auto& dst=display.generated[out];auto ptr=dst.map(flow.stream);
            double begin=secondsNow();pred.start(flow.stream);flow.generate(cap.color[current],ptr,amount);pred.finish(flow.stream);
            dst.release(flow.stream);waitUntil(clock.next);
            double submitted=0;bool ok=display.present(dst,submitted);out^=1;
            while(!pred.ready())timer.idle(secondsNow()+.00006,pump.wake.value);
            double cost=pred.take();lead=std::clamp(.85*lead+.15*std::max(cost,secondsNow()-std::max(begin,submitted)),.00015,.0012);
            if(ok){++stats.data.extra;stats.kernel.add(cost);}
        }else throw std::runtime_error("Fixed clock admitted without a reference frame");
        state.heartbeat=GetTickCount64();stats.data.cancelled+=clock.advance(secondsNow());
        stats.update(state,secondsNow(),pump.mailbox.replaced.load());
    }
    if(active)stats.update(state,secondsNow(),pump.mailbox.replaced.load(),true);
}
''')
edit("engine.h",[
    ('#include "present_loop.h"','#include "present_loop.h"\n#include "hybrid_loop.h"'),
    ('flow.init(cap.width,cap.height,cap.stride,state.profile);','flow.init(cap.width,cap.height,cap.stride,state.profile,nullptr,true);'),
    ('presentLoop(state,cap,display,flow,analysis,pred,alignedRead);','hybridLoop(state,cap,display,flow,analysis,pred,alignedRead);')
])
edit("session.h",[('data->hz1000=hz1000;','data->hz1000=warp?hz1000:320000;')])
edit("controls.inl",[('if(session.data)session.data->hz1000=rate1000;','if(session.data)session.data->hz1000=session.data->warp?rate1000:320000;'),('Frame extrapolation   V2','Frame extrapolation   V3 Hybrid')])
edit("compile_gpu.py",[
    ("Path('kernels.cu').read_bytes()",'''Path('kernels.cu').read_bytes().replace(b'#include "motion_weights.h"',Path('motion_weights.h').read_bytes())'''),
    ("'protectHud','predict','alignRows'","'protectHud','predict','alignRows','ofInput','motionHistory','hybridPredict'")
])
write("build-hybrid.cmd",r'''@echo off
setlocal
cd /d "%~dp0"
python compile_gpu.py || exit /b 1
if not exist Warp mkdir Warp
link /nologo /dll /machine:x64 /opt:ref,icf /out:Warp\FGWarp.dll /implib:FGWarp.lib /def:warp_api.def "%NGX_PATH%\lib\Windows_x86_64\nvsdk_ngx_d.lib" msvcrt.lib msvcprt.lib vcruntime.lib ucrt.lib kernel32.lib advapi32.lib user32.lib version.lib || exit /b 1
rc /nologo /foapp.res app.rc || exit /b 1
cl /nologo /EHsc /MT /O2 /std:c++20 /DNDEBUG /I"%CUDA_PATH%\include" /I"%NGX_PATH%\include" /I"%NVOF_PATH%" main.cpp latewarp.cpp app.res /Fe:FG.exe /link /SUBSYSTEM:WINDOWS /MANIFEST:NO d3d12.lib dxgi.lib dxguid.lib dwmapi.lib gdiplus.lib comctl32.lib gdi32.lib user32.lib shell32.lib ole32.lib uuid.lib bcrypt.lib advapi32.lib d3dcompiler.lib || exit /b 1
start "" /wait FG.exe --ui-test
if errorlevel 1 exit /b 1
''')
print("Hybrid source reconstructed",src)
