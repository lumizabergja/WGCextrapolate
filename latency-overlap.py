# Applied after native-zero-copy.py; strict anchors, no binary patching.
from pathlib import Path
root=Path(__file__).resolve().parent
fg=root/'fg'

def edit(path,pairs):
    p=fg/path
    s=p.read_text(encoding='utf-8')
    for old,new in pairs:
        if s.count(old)!=1:
            raise RuntimeError(f'Latency patch {path}: expected one {old[:100]!r}, found {s.count(old)}')
        s=s.replace(old,new,1)
    p.write_text(s,encoding='utf-8',newline='\n')

# Luma is an existing NvOFA allocation, not an extra full-color copy.
# Only the render thread may pre-stage, and only after the worker has
# published completed allocation. AsyncFlow::UsesSlot guards both readers.
# The display stream signals Vulkan only after its luma read completes.
# NvOFA may consume cached luma before raw-color ownership returns, but
# sceneGate MUST wait for both raw capture allocations to return to CUDA.
edit('src/cuda_pipeline.h',[
 ('CUevent ready{},lastDisplayRead{},directRelease{};',
  'CUevent ready{},lastDisplayRead{},directRelease{},lumaReady{};'),
 ('    bool nativeFlowResolution=true;',
  '    bool nativeFlowResolution=true;\n    std::atomic<bool> flowAllocated{false};'),
 ('state.directRelease=cu.event();',
  'state.directRelease=cu.event();state.lumaReady=cu.event();'),
 ('        if (state.stagedSequence==frame.sequence) return;',
  '''        if (state.stagedSequence==frame.sequence){
            cu.check(cu.waitEvent(flowInputStream,state.lumaReady,0),"Wait for cached NvOFA luma");
            return;
        }
        cu.check(cu.waitEvent(flowInputStream,state.directRelease,0),"Wait for raw capture ownership before staging");'''),
 ('        state.stagedSequence=frame.sequence;',
  '''        cu.check(cu.recordEvent(state.lumaReady,flowInputStream),"Publish worker-staged luma");
        state.stagedSequence=frame.sequence;'''),
 ('    SourcePair pair(int current,int previous,bool useVectors) const {',
  '''    void PrestageNative(int index){
        if(!flowAllocated.load(std::memory_order_acquire)||!nativeFlowResolution)return;
        auto& state=states[index];const auto& frame=capture.frames[index];
        if(state.stagedSequence==frame.sequence)return;
        // This uses the already allocated luma buffer and existing native kernel.
        // The render thread owns this capture slot and has called NewFrame().
        if(frame.width!=flowWidth||frame.height!=flowHeight)return;
        auto pixels=frame.pixels;
        UINT pitch=frame.pitchPixels,width=frame.width,height=frame.height;
        void* args[]={&pixels,&pitch,&state.input.pixels,&state.input.pitchElements,&width,&height};
        cu.launch(stageKernel,displayStream,width,height,args);
        cu.check(cu.recordEvent(state.lumaReady,displayStream),"Publish native pre-staged luma");
        state.stagedSequence=frame.sequence;
    }
    SourcePair pair(int current,int previous,bool useVectors) const {'''),
 ('if (!flow){MarkCrashStage(CrashStage::FlowInit);initializeFlow(frame.width,frame.height);}',
  '''if (!flow){MarkCrashStage(CrashStage::FlowInit);initializeFlow(frame.width,frame.height);
            flowAllocated.store(true,std::memory_order_release);}'''),
 ('''        // Wait on the returned external ownership before any CUDA reader
        // touches either source. Unrecorded events are initially complete.
        for(int slot:{previous,current}){
            cu.check(cu.waitEvent(flowInputStream,states[slot].directRelease,0),"Wait for direct source return to CUDA (input)");
            cu.check(cu.waitEvent(flowOutputStream,states[slot].directRelease,0),"Wait for direct source return to CUDA (output)");
        }
        stage(previous);
        stage(current);''',
  '''        // Only a cache miss needs raw-color ownership on the input stream.
        // Cached luma is a separate allocation and can feed NvOFA immediately.
        stage(previous);
        stage(current);'''),
 ('        lastFlowSequence=frame.sequence;',
  '''        lastFlowSequence=frame.sequence;
        // NvOFA uses only its own luma and vector buffers. The scene gate
        // below reads raw color and cannot overlap Vulkan ownership.
        for(int slot:{previous,current})
            cu.check(cu.waitEvent(flowOutputStream,states[slot].directRelease,0),"Wait for raw capture ownership before scene gate");'''),
 ('float horizon,FrameKind kind,bool geometryReady,float radius,float feather)',
  'float horizon,FrameKind kind,bool geometryReady,bool stageForFlow,float radius,float feather)'),
 ('        const bool direct=kind==FrameKind::Real;',
  '''        const bool direct=kind==FrameKind::Real;
        if(direct&&stageForFlow)PrestageNative(current);'''),
 ('if(state.directRelease)cu.destroyEvent(state.directRelease);',
  'if(state.directRelease)cu.destroyEvent(state.directRelease);\n            if(state.lumaReady)cu.destroyEvent(state.lumaReady);'),
])
edit('src/main.cpp',[
 ('const bool useFlow=pairEligible && (factor>1 || warpEnabled);',
  'const bool useFlow=pairEligible && (factor>1 || (warpEnabled&&g_estimateWarpDepth));'),
 ('gpu.Draw(dx,current,previous>=0?previous:current,prediction,kind,flowReady,',
  'gpu.Draw(dx,current,previous>=0?previous:current,prediction,kind,flowReady,useFlow,'),
])

# Keep NGX calls, matrices, frame routing, output and parameter values
# identical. Eliminate per-real-frame string allocations in rect binding.
edit('native_ngx/latewarp_vk.h',[
 ('''inline void rect(NVSDK_NGX_Parameter* p, const char* prefix, Rect r) {
    const std::string k(prefix);
    p->Set((k+".Subrect.Base.X").c_str(),r.x);
    p->Set((k+".Subrect.Base.Y").c_str(),r.y);
    p->Set((k+".Subrect.Width").c_str(),r.w);
    p->Set((k+".Subrect.Height").c_str(),r.h);
}''',
  '''inline void rect(NVSDK_NGX_Parameter* p,const char* x,const char* y,const char* w,const char* h,Rect r){
    p->Set(x,r.x);p->Set(y,r.y);p->Set(w,r.w);p->Set(h,r.h);
}'''),
 ('''    for(auto k:{"Latewarp.Backbuffer","Latewarp.HudlessColor","Latewarp.UIColorAlpha","Latewarp.Output"}) rect(p,k,in.color);
    rect(p,"Latewarp.Depth",in.depthRect); rect(p,"Latewarp.MV",in.depthRect);
    if(in.mask) rect(p,"Latewarp.NoWarpMask",in.maskRect);''',
  '''#define FG_RECT(P,R) rect(p,P ".Subrect.Base.X",P ".Subrect.Base.Y",P ".Subrect.Width",P ".Subrect.Height",R)
    FG_RECT("Latewarp.Backbuffer",in.color);
    FG_RECT("Latewarp.HudlessColor",in.color);
    FG_RECT("Latewarp.UIColorAlpha",in.color);
    FG_RECT("Latewarp.Output",in.color);
    FG_RECT("Latewarp.Depth",in.depthRect);
    FG_RECT("Latewarp.MV",in.depthRect);
    if(in.mask) FG_RECT("Latewarp.NoWarpMask",in.maskRect);
#undef FG_RECT'''),
])
with (fg/'README.md').open('a',encoding='utf-8') as f:
    f.write('\n## Latency experiment: native luma pre-stage\nAfter initial NvOFA allocation, a newly captured real frame can stage its existing native luma input on the display CUDA stream before handing the shared color allocation to Vulkan. Cached luma is synchronized by per-slot CUDA events. The optical-flow worker may execute from cached luma without waiting for raw-color ownership return, but its scene gate still waits for both raw capture buffers. The existing slot retirement and single in-flight Vulkan policy remain. Non-native NvOFA settings and initial allocation use the original staging path. Rotation-only Reflex 2 in Off/x1 no longer launches unnecessary flow. NGX rectangle parameter binding uses static strings; native evaluation, conservative prediction, final blit and real-frame-only routing are unchanged. No extra full-color copy, no driver changes, no fallback. Windows compilation and target-GPU correctness, performance and image quality remain to be verified. Luma preparation itself adds work before real-frame handoff; compare p50/p95 real and generated motion latency against the original. Test offline first.\n')
print('Native luma overlap and allocation-free NGX rectangle binding applied.')
