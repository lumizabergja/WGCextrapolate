from pathlib import Path
p=Path("fg/source/v3_camera_presenter.h")
s=p.read_text(encoding="utf-8-sig")
def sub(a,b):
    global s
    if s.count(a)!=1: raise RuntimeError("V3 distinct anchor mismatch: "+a[:100]+" count="+str(s.count(a)))
    s=s.replace(a,b,1)
# Hash every active RGB pixel on the CUDA context already used for capture.
# Only 32 KiB of signatures are copied back; no image readback.
sub("struct Options {",r'''class FrameSignature {
    using Load=int(__stdcall*)(void**,const void*);
    using Unload=int(__stdcall*)(void*);
    using Function=int(__stdcall*)(void**,void*,const char*);
    using Alloc=int(__stdcall*)(uint64_t*,size_t);
    using Free=int(__stdcall*)(uint64_t);
    using Launch=int(__stdcall*)(void*,unsigned,unsigned,unsigned,unsigned,unsigned,unsigned,unsigned,void*,void**,void**);
    using Copy=int(__stdcall*)(void*,uint64_t,size_t);
    Unload unload_{};Free free_{};Launch launch_{};Copy copy_{};
    void* module_{};void* kernel_{};uint64_t buf_{};
    std::array<uint32_t,8192> previous_{},current_{};
    bool have_=false;
    static constexpr char Ptx[]=R"V3HASH(
.version 6.4
.target sm_52
.address_size 64
.visible .entry v3sig(
.param .u64 src,
.param .u64 dst,
.param .u32 width,
.param .u32 height,
.param .u32 pitch)
{
.reg .pred %p<3>;
.reg .b32 %r<15>;
.reg .b64 %d<5>;
ld.param.u64 %d0,[src];
ld.param.u64 %d1,[dst];
ld.param.u32 %r0,[width];
ld.param.u32 %r1,[height];
ld.param.u32 %r2,[pitch];
mov.u32 %r3,%ctaid.x;
mov.u32 %r4,%tid.x;
mov.u32 %r5,%r3;
mov.u32 %r6,2166136261;
ROW:
setp.ge.u32 %p0,%r5,%r1;
@%p0 bra DONE;
mov.u32 %r7,%r4;
mul.lo.u32 %r8,%r5,%r2;
COL:
setp.ge.u32 %p1,%r7,%r0;
@%p1 bra NEXTROW;
add.u32 %r9,%r8,%r7;
mul.wide.u32 %d2,%r9,4;
add.u64 %d3,%d0,%d2;
ld.global.u32 %r10,[%d3];
and.b32 %r10,%r10,16777215;
xor.b32 %r6,%r6,%r10;
mul.lo.u32 %r6,%r6,16777619;
add.u32 %r7,%r7,128;
bra COL;
NEXTROW:
add.u32 %r5,%r5,64;
bra ROW;
DONE:
mad.lo.u32 %r11,%r3,128,%r4;
mul.wide.u32 %d2,%r11,4;
add.u64 %d4,%d1,%d2;
st.global.u32 [%d4],%r6;
ret;
}
)V3HASH";
    template<class T> static T Symbol(HMODULE m,const char* name){auto f=reinterpret_cast<T>(GetProcAddress(m,name));if(!f)throw std::runtime_error(std::string("V3 signature CUDA symbol missing: ")+name);return f;}
    static void C(int r,const char* op){if(r)throw std::runtime_error(std::string("V3 signature ")+op+" CUDA="+std::to_string(r));}
public:
    FrameSignature()=default;
    FrameSignature(const FrameSignature&)=delete;FrameSignature& operator=(const FrameSignature&)=delete;
    ~FrameSignature(){if(buf_&&free_)free_(buf_);if(module_&&unload_)unload_(module_);}
    void Init(){
        auto m=GetModuleHandleW(L"nvcuda.dll");Require(m!=nullptr,"V3 signature CUDA driver missing");
        auto load=Symbol<Load>(m,"cuModuleLoadData");unload_=Symbol<Unload>(m,"cuModuleUnload");
        auto get=Symbol<Function>(m,"cuModuleGetFunction");auto alloc=Symbol<Alloc>(m,"cuMemAlloc_v2");
        free_=Symbol<Free>(m,"cuMemFree_v2");launch_=Symbol<Launch>(m,"cuLaunchKernel");copy_=Symbol<Copy>(m,"cuMemcpyDtoH_v2");
        C(load(&module_,Ptx),"load");C(get(&kernel_,module_,"v3sig"),"kernel");C(alloc(&buf_,sizeof(current_)),"alloc");
    }
    void Reset(){have_=false;}
    bool Changed(uint64_t ptr,unsigned w,unsigned h,unsigned pitch){
        void* args[]={&ptr,&buf_,&w,&h,&pitch};
        C(launch_(kernel_,64,1,1,128,1,1,0,nullptr,args,nullptr),"launch");
        C(copy_(current_.data(),buf_,sizeof(current_)),"read");
        bool changed=!have_||previous_!=current_;if(changed)previous_=current_;have_=true;return changed;
    }
};
struct Options {''')
sub("std::atomic<bool> captureActive{false},captureFailed{false};","std::atomic<bool> captureActive{false},captureFailed{false};\n    std::atomic<uint64_t> captureEpoch{0},duplicates{0};")
sub("context=true;\n            SetThreadPriority","context=true;\n            FrameSignature signature;signature.Init();uint64_t lastEpoch=~0ull;int64_t nextProbe=0;\n            SetThreadPriority")
sub("lastM=0,lastD=0,lastI=0;","lastM=0,lastD=0,lastI=0,lastDup=0;")
sub("const auto c=captured.load(),a=anchors.load(),p=presented.load(),wcount=warpPresent.load(),m=poseChanges.load(),d=drops.load(),i=validInput.load();","const auto c=captured.load(),a=anchors.load(),p=presented.load(),wcount=warpPresent.load(),m=poseChanges.load(),d=drops.load(),i=validInput.load(),dup=duplicates.load();")
sub('<<"\\nCapture successes: "<<c-lastC<<"\\nAdopted capture anchors: "<<a-lastA','<<"\\nCapture successes: "<<c-lastC<<"\\nDuplicate capture signatures: "<<dup-lastDup<<"\\nAdopted capture anchors: "<<a-lastA')
sub("lastI=i;reportAt=tick+freq;","lastI=i;lastDup=dup;reportAt=tick+freq;")
sub("if(!captureActive.load()){Sleep(1);continue;}","if(!captureActive.load()){signature.Reset();lastEpoch=~0ull;nextProbe=0;Sleep(1);continue;}\n                const auto session=captureEpoch.load(std::memory_order_acquire);\n                if(lastEpoch!=session){signature.Reset();lastEpoch=session;nextProbe=0;}\n                // Bound full-image GPU signature work to roughly 640 probes/s.\n                if(tick<nextProbe){Sleep(1);continue;}nextProbe=tick+std::max<int64_t>(1,freq/640);")
sub("                    {\n                        std::lock_guard<std::mutex> lock(slotMu);\n                        auto& dst=slots[free];dst.ready=value;dst.q=q.QuadPart;dst.valid=true;\n                    }\n                    ++captured;",r'''                    // The capture-ready fence is emitted on an ordered CUDA stream.
                    // Wait only on the capture worker, never on the presenter.
                    while(ready->GetCompletedValue()<value&&!token.stop_requested()&&!stop.load())Sleep(0);
                    if(ready->GetCompletedValue()==UINT64_MAX)throw std::runtime_error("V3 signature capture device removed");
                    if(token.stop_requested()||stop.load())break;
                    const bool changed=signature.Changed(cap.SlotPointer(UINT(free)),w,h,pitch);
                    const bool sameSession=captureActive.load()&&captureEpoch.load(std::memory_order_acquire)==session;
                    {
                        std::lock_guard<std::mutex> lock(slotMu);
                        auto& dst=slots[free];dst.ready=value;dst.q=q.QuadPart;dst.valid=changed&&sameSession;
                    }
                    ++captured;if(!changed)++duplicates;''')
sub("resumeQ=Now();captureActive.store(true);","resumeQ=Now();captureEpoch.fetch_add(1,std::memory_order_acq_rel);captureActive.store(true);")
p.write_text(s,encoding="utf-8")
print("V3 full RGB signature admission: duplicates keep original anchor; bounded capture worker, no image readback.")
