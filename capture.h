#pragma once
// NvFBC ABI and PID session parameters retained from the original FG backend.
namespace {
using NvU32=unsigned long; 
constexpr int NVFBC_SUCCESS=0;
constexpr NvU32 NVFBC_SHARED_CUDA=0x1007u;
constexpr NvU32 NVFBC_TOCUDA_ARGB=0u;
constexpr NvU32 NVFBC_TOCUDA_NOFLAGS=0u;
constexpr NvU32 NVFBC_TOCUDA_NOWAIT=1u;
constexpr NvU32 kCompat[4]={0xaef57ac5u,0x401d1a39u,0x1b856bbeu,0x9ed0cebau};
constexpr NvU32 Ver(size_t s,NvU32 r){return static_cast<NvU32>(s)|(r<<16)|(0x70u<<24);}
struct Status { NvU32 v; NvU32 possible:1,capturing:1,can:1,multi:1,diff:1,classify:1,resbits:26; NvU32 sdk,adapter; void* priv; NvU32 privSize; NvU32 res[59]; void* ptr[31]; };
struct Create { NvU32 v,type,maxW,maxH; void* device; void* priv; NvU32 privSize,ifaceVer; void* object; NvU32 adapter,sdk; void* cudaCtx; void* priv2; NvU32 priv2Size; NvU32 res[55]; void* ptr[27]; };
struct FrameInfo { DWORD w,h,bw,r0; BOOL overlay,recreate,first,mouse,protectedContent; DWORD driverError; BOOL stereo,igpu; DWORD pid,r3; DWORD hdr:1,b1:1,bits:30; DWORD waitMode; NvU32 res2[11]; };
struct PidCreate { NvU32 v,enable,pid,res[47]; };
struct PidStatus { NvU32 v,res0[2],flags,res[44]; };
struct Setup { NvU32 v,flags; void* cursor; NvU32 format; NvU32 res[61]; void* ptr[31]; };
struct Grab { NvU32 v,flags; CUdeviceptr buffer; FrameInfo* info; NvU32 waitMs; NvU32 res[61]; void* ptr[30]; };
static_assert(sizeof(Status)==512); static_assert(sizeof(Create)==512); static_assert(sizeof(FrameInfo)==108); static_assert(sizeof(PidCreate)==0xC8); static_assert(sizeof(PidStatus)==0xC0); static_assert(sizeof(Setup)==512); static_assert(sizeof(Grab)==512);


template<class T> T symbol(HMODULE module,const char* name){
    auto fn=reinterpret_cast<T>(GetProcAddress(module,name));
    if(!fn) throw std::runtime_error(name);
    return fn;
}
void fbc(int code,const char* where){
    if(code) throw std::runtime_error(std::string(where)+" failed ("+std::to_string(code)+")");
}
struct Capture {
    HMODULE lib{};
    void* session{};
    void** methods{};
    CUcontext ctx{};
    CUdeviceptr color[3]{};
    DWORD pid{},width{},height{},stride{},capacity{};
    CUevent ready{};
    void open(DWORD target){
        pid=target;
        check(cuInit(0));
        lib=LoadLibraryExW(L"NvFBC64.dll",nullptr,LOAD_LIBRARY_SEARCH_SYSTEM32);
        if(!lib) throw std::runtime_error("NvFBC64.dll missing in System32");
        Status st{};
        PidStatus ps{};
        st.v=Ver(sizeof(st),2);
        ps.v=Ver(sizeof(ps),1);
        st.priv=&ps;
        st.privSize=sizeof(ps);
        fbc(symbol<int(*)(void*)>(lib,"NvFBC_GetStatusEx")(&st),"NvFBC status");
        if(auto flags=GetProcAddress(lib,"NvFBC_SetGlobalFlags"))
            reinterpret_cast<void(*)(DWORD)>(flags)(2);
        Create cp{};
        cp.v=Ver(sizeof(cp),2);
        cp.type=NVFBC_SHARED_CUDA;
        NvU32 compat[4];
        memcpy(compat,kCompat,sizeof compat);
        cp.priv=compat;
        cp.privSize=sizeof compat;
        PidCreate pp{};
        pp.v=Ver(sizeof(pp),1);
        pp.enable=1;
        pp.pid=pid;
        cp.priv2=&pp;
        cp.priv2Size=sizeof pp;
        fbc(symbol<int(*)(void*)>(lib,"NvFBC_CreateEx")(&cp),"NvFBC PID CreateEx");
        session=cp.object;
        if(!session) throw std::runtime_error("Missing capture session");
        methods=*static_cast<void***>(session);
        check(cuCtxGetCurrent(&ctx));
        if(!ctx) throw std::runtime_error("Missing NvFBC CUDA context");
        fbc(reinterpret_cast<int(*)(void*,DWORD*)>(methods[0])(session,&capacity),"Capture capacity");
        Setup sp{};
        sp.v=Ver(sizeof(sp),1);
        sp.format=NVFBC_TOCUDA_ARGB;
        fbc(reinterpret_cast<int(*)(void*,void*)>(methods[1])(session,&sp),"Capture setup");

        check(cuEventCreate(&ready,CU_EVENT_DISABLE_TIMING|CU_EVENT_BLOCKING_SYNC));
    }
    void grab(int slot){
        FrameInfo info{};
        Grab g{};
        g.v=Ver(sizeof(g),1);
        g.buffer=color[slot];
        g.info=&info;
        int rc=reinterpret_cast<int(*)(void*,void*)>(methods[2])(session,&g);
        if(info.protectedContent||rc==-4) throw std::runtime_error("Protected capture");
        fbc(rc,"NvFBC grab");
        if(info.recreate || (info.pid && info.pid!=pid) || !info.w || !info.h ||
           info.bw<info.w || uint64_t(info.bw)*info.h*4>capacity ||
           (width && (info.w!=width || info.h!=height || info.bw!=stride)))
            throw std::runtime_error("Capture changed. Restart FG.");
        if(!width){width=info.w;height=info.h;stride=info.bw;}
        check(cuEventRecord(ready,0));
        check(cuEventSynchronize(ready));
    }
    ~Capture(){
        if(ctx){
            cuCtxSynchronize();
            if(ready) cuEventDestroy(ready);
            cuCtxPopCurrent(&ctx);
        }
        if(session) reinterpret_cast<int(*)(void*)>(methods[5])(session);
        if(lib) FreeLibrary(lib);
    }
};
}
