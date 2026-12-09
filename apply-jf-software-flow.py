from pathlib import Path
import re
import shutil
root=Path("fg/source")
assets=Path("fg/justflow-original")
def sub(s,a,b):
    assert s.count(a)==1, "software flow anchor mismatch: "+a[:150]
    return s.replace(a,b,1)
def edit(n,f):
    p=root/n
    p.write_text(f(p.read_text(encoding="utf-8")),encoding="utf-8")

shutil.copyfile("jf_software_flow.h",root/"jf_software_flow.h")
# Convert the existing GPU-resident, normalized software field into the
# same native-pixel history that the extrapolation and HUD code expects.
def convert(s):
    s=sub(s,"ByteAddressBuffer packedFlow:register(t0);",
      "Texture2D<float2> softwareFlow:register(t0);")
    s,n=re.subn(r"float2 ReadFlow\(int2 p\)\{.*?\n\}","",s,count=1,flags=re.S)
    assert n==1
    a=s.index(" const int2 limit=int2(fw-1,fh-1);")
    b=s.index(" outputFlow[id.xy]=v;",a)
    s=s[:a]+""" const float2 uvFlow=(float2(id.xy)+0.5)/float2(w,h);
 float2 v=softwareFlow.SampleLevel(samp,uvFlow,0)*float2(w,h);
 if(length(v)<.5)v=0;
 v=float2(f16tof32(f32tof16(v.x)),f16tof32(f32tof16(v.y)));
"""+s[b:]
    return s
p=assets/"expand-protect-fused.hlsl"
p.write_text(convert(p.read_text(encoding="utf-8")),encoding="utf-8")

def extrap(s):
    s=sub(s,'#include "jf_original.h"','#include "jf_original.h"\n#include "jf_software_flow.h"')
    s=sub(s,"class V117Extrapolator {","class V117Extrapolator {\n    jf::SoftwareFlow software_;")
    s,n=re.subn(r'        if\(!compact \|\| compact->GetDesc\(\)\.Dimension!=D3D12_RESOURCE_DIMENSION_BUFFER\).*?\n','',s,count=1)
    assert n==1
    s,n=re.subn(r'        if\(!flowW_\|\|!flowH_\|\|compact->GetDesc\(\)\.Width<UINT64\(flowW_\)\*flowH_\*4\).*?\n',
      '        if(!flowW_||!flowH_)throw std::runtime_error("Software flow extent invalid");\n',s,count=1)
    assert n==1
    s=sub(s,"        rectBuffer_=jf::Buf(dev,1024,",
      "        software_.Init(dev,w_,h_,gray_[0].Get(),gray_[1].Get());\n        rectBuffer_=jf::Buf(dev,1024,")
    a=s.index('R"CONVERT(')+len('R"CONVERT(');b=s.index(')CONVERT";',a)
    s=s[:a]+convert(s[a:b])+s[b:]
    a=s.index("    void SaveMotion(")
    b=s.index("    ID3D12Resource* Flow(",a)
    segment=s[a:b]
    segment=sub(segment,"        auto* dst=flowHistory_[index].Get();",
      "        software_.Record(list,index);\n        auto* dst=flowHistory_[index].Get();")
    segment,n=re.subn(r'        D3D12_SHADER_RESOURCE_VIEW_DESC raw\{\};.*?dev->CreateShaderResourceView\(motion,&raw,cpu\);cpu.ptr\+=stride_;',
      '        jf::Srv(dev,software_.Result(),cpu);cpu.ptr+=stride_;',segment,count=1,flags=re.S)
    assert n==1
    s=s[:a]+segment+s[b:]
    return s
edit("v117_extrapolation.h",extrap)

# Keep Streamline presenter Reflex configuration, but return before
# NvOFA initialization or the legacy compact/depth allocation path.
def bridge(s):
    s=sub(s,"    auto sourceDesc=source0->GetDesc();",
      '    log(L"Software DIS-style optical flow: no NvOFA initialization");\n    return;\n    auto sourceDesc=source0->GetDesc();')
    return s
edit("dlss_bridge.cpp",bridge)

def main(s):
    # The same external CUDA capture and native renderer handles both
    # generated and Off/native-only modes; no hardware-motion fallback.
    s=sub(s,"d.v117Extrapolate=multiplier_!=1;","d.v117Extrapolate=true;")
    a=s.index("        if(gV102DirectOfa && !frameWarpEnabled_ && multiplier_!=1) {")
    b=s.index("        gDLSS.SetSharedDx12Ofa",a)
    s=s[:a]+"""        // NvFBC RAW allocations are imported directly into D3D12.
        // No NVOFA capabilities probe, allocation, or dedicated history.
        d.directOfaInput=false;
        d.independentCudaHistory=false;
        gSharedDx12Ofa=false;
"""+s[b:]
    a=s.index("        if(d.directOfaInput) {",s.index("        gDLSS.Init("))
    b=s.index("        // Request ownership at creation",a)
    s=s[:a]+"""        d.colorReadyFence=d.cudaReadyFence;
"""+s[b:]
    s=sub(s,"const bool directRawEligible=(!frameWarpEnabled_ || gDirectPostWarpColor) &&\n            gDLSS.HardwareMotionAvailable() &&",
      "const bool directRawEligible=(!frameWarpEnabled_ || gDirectPostWarpColor) &&")
    a=s.index("        if(!gSharedDx12Ofa) if((gDedicatedHistory")
    b=s.index("        d.v115NativeTarget=",a)
    s=s[:a]+"""        c.dedicatedHistory=false; // D3D12 history textures own the last two real frames.
"""+s[b:]
    s=sub(s,"if(!gDLSS.CanReuseMotionSource(i)) {","if(!d.v117Extrapolate && !gDLSS.CanReuseMotionSource(i)) {")
    s=sub(s,"if(gDLSS.RawReuseDependency(i,&rawFence,&rawValue))",
      "if(!d.v117Extrapolate && gDLSS.RawReuseDependency(i,&rawFence,&rawValue))")
    s=sub(s,"if(!d.independentCudaHistory || !c.dedicatedHistory || gSharedDx12Ofa ||",
      "if(gSharedDx12Ofa ||")
    s=s.replace("V120 requires native CUDA RAW + independent NvOFA history + DXGI waitable swapchain.",
                "Software flow requires native CUDA RAW + DXGI waitable swapchain.")
    s=sub(s,"gDLSS.CompactFlowResource(0)","nullptr")
    s=sub(s,"gDLSS.CompactFlowResource(flow)","nullptr")
    s=s.replace("gDLSS.CompactFlowWidth()","std::max(1u,(d.sourceWidth*35+99)/100)")
    s=s.replace("gDLSS.CompactFlowHeight()","std::max(1u,(d.sourceHeight*35+99)/100)")
    # Retain the existing RAW mailbox ownership handshake, but the
    # hardware motion worker becomes a no-op and never reads a capture.
    a=s.index("                    try {\n                        if(epoch!=work.epoch)")
    b=s.index("                    }catch(...){jobError=std::current_exception();}",a)
    s=s[:a]+"""                    try {
                        // Software motion is recorded only after the exact real
                        // color pair has been copied on the history queue.
                        (void)work;
"""+s[b:]
    # Only the original flow-resolution worker used this path. Software
    # flow is submitted after real Present and its RAW release signal.
    a=s.index("                if(!realReady && flowPending && !gDLSS.MotionWouldBlockNow()")
    b=s.index("                // V129: launch one prediction",a)
    s=s[:a]+s[b:]
    anchor="                    c.lastReleaseDone[slot].store(release,std::memory_order_release);"
    s=sub(s,anchor,anchor+"""
                    // The same ordered history queue contains both real
                    // captures; the shader uses no RAW capture pointer.
                    if(multiplier_!=1 && previousTime>0 && latestTime>previousTime &&
                       v133::ValidSourcePeriod(latestTime-previousTime,freq)){
                        const bool priorHud=jfHudTime[1-color]==previousTime;
                        ID3D12CommandList* motion[]={d.v121CompactLists[0][color][priorHud?1:0].Get()};
                        d.v120HistoryQueue->ExecuteCommandLists(1,motion);
                        motionReady[color]=++d.v120HistorySerial;
                        jfT0[color]=previousTime;jfT1[color]=latestTime;jfValid[color]=false;
                        jfWeightGeneration[color]=motionReady[color];jfHudTime[color]=latestTime;
                        HR(d.v120HistoryQueue->Signal(d.v120HistoryFence.Get(),motionReady[color]),"Software flow history ready");
                        flowResolved=true;flowPending=false;
                    }
""")
    # Strict PID admission: never publish a known mismatched capture.
    s=sub(s,"                    if(observedPid&&observedPid!=nvfbc.TargetPid())++pidMismatchStreak;else pidMismatchStreak=0;\n                    if(pidMismatchStreak>=3) throw std::runtime_error(\"NvFBC CUDA PID lock was lost.\");",
      """                    if(observedPid && observedPid!=nvfbc.TargetPid())
                        throw std::runtime_error("Strict NvFBC CUDA PID capture: target PID mismatch; no fallback.");
                    pidMismatchStreak=0;""")
    # Keep the existing mouse checkbox independent; numeric legacy grid
    # CLI field stays for backward compatibility but is never evaluated.
    s=s.replace("2x2 FAST","DIS-style 35%")
    return s
edit("main.cpp",main)
print("GPU-only software flow attached to the existing native capture/history/prediction path. NvOFA startup and real-pair worker bypassed.")
