from pathlib import Path
root=Path("fg/source")
def sub(s,a,b):
    assert s.count(a)==1, "live geometry anchor mismatch: "+a[:150]
    return s.replace(a,b,1)
def edit(n,f):
    p=root/n;p.write_text(f(p.read_text(encoding="utf-8")),encoding="utf-8")
(root/"jf_live_geometry.h").write_text(Path("scene3d/jf_live_geometry.h").read_text(encoding="utf-8"),encoding="utf-8")

def compositor(s):
    s=sub(s,'#include "justflow-native-latewarp.h"','#include "justflow-native-latewarp.h"\n#include "jf_live_geometry.h"\n#include <functional>')
    s=sub(s,"JfNativeLatewarp native_;","JfNativeLatewarp native_;jf_live::Geometry geometry_;")
    s=sub(s,"native_.Init(dev,queue,w_,h_,workW_,workH_);",
      "geometry_.Init(dev);\n        native_.Init(dev,queue,w_,h_,geometry_.Active()?w_:workW_,geometry_.Active()?h_:workH_);")
    s=sub(s,"void ResetHistory(){","void ResetHistory(){geometry_.Reset();")
    s=sub(s,"ID3D12Resource* generatedSource,UINT64 maskGeneration,bool temporalHudReady){",
      "ID3D12Resource* generatedSource,UINT64 maskGeneration,bool temporalHudReady,const std::function<void(Params&)>& lateSample={}){")
    s=sub(s,"if(p.dx==0.f && p.dy==0.f) {","if(!geometry_.Active() && p.dx==0.f && p.dy==0.f) {")
    s=sub(s,"native_.Evaluate(l,ngxColor,mask,p.dx,p.dy,p.tanX,p.tanY);",
      """if(geometry_.Active()){
                geometry_.Acquire(l,alloc_[slot].Get(),queue,ngxColor,slot,fresh);
                // Re-read the real raw input AFTER potentially expensive inference.
                if(lateSample)lateSample(p);
                auto scene=geometry_.Input(p.dx,p.dy);
                native_.Evaluate(l,ngxColor,mask,p.dx,p.dy,p.tanX,p.tanY,&scene);
                p.keyThreshold=1.f;
            }else{
                native_.Evaluate(l,ngxColor,mask,p.dx,p.dy,p.tanX,p.tanY);
                p.keyThreshold=0.f;
            }""")
    # Retain existing protected pixel / source footprint guards. For geometry
    # mode don't reject genuine disocclusion pixels solely for disagreeing
    # with the old RGB-only analytic rotation reference.
    s=sub(s,"    float4 outColor=lerp(corrected,ngx,confidence);",
      "    float4 outColor=unused>.5?ngx:lerp(corrected,ngx,confidence);")
    return s
edit("v130_protected_warp.h",compositor)

def main(s):
    anchor="(!real&&!reuseWarp)?d.v129Surface.Get():nullptr,jfFlow>=0?jfObserved[jfFlow]:0,\n                        jfFlow>=0 && jfHudTime[jfFlow]==latestTime && jfT1[jfFlow]==latestTime &&\n                        jfWeightGeneration[jfFlow]==motionReady[jfFlow] &&\n                        d.v120HistoryFence->GetCompletedValue()>=motionReady[jfFlow]);"
    s=sub(s,anchor,
      """(!real&&!reuseWarp)?d.v129Surface.Get():nullptr,jfFlow>=0?jfObserved[jfFlow]:0,
                        jfFlow>=0 && jfHudTime[jfFlow]==latestTime && jfT1[jfFlow]==latestTime &&
                        jfWeightGeneration[jfFlow]==motionReady[jfFlow] &&
                        d.v120HistoryFence->GetCompletedValue()>=motionReady[jfFlow],
                        [&](V130ProtectedWarp::Params& late){
                            LARGE_INTEGER nowInput{};QueryPerformanceCounter(&nowInput);
                            float x=0.f,y=0.f;
                            const bool ok=MousePredict(latestTime,nowInput.QuadPart,x,y);
                            if(!real){x+=jfCacheResidualX;y+=jfCacheResidualY;}
                            const double elapsed=1000.*double(std::max<LONGLONG>(0,nowInput.QuadPart-latestTime))/double(freq);
                            const float limitNow=jf::AdaptiveWarpCap(limit,elapsed,intervalMs,flowAgeMs,jfFlow>=0);
                            const bool warp=ok&&jf::BoundWarp(x,y,float(d.height),limitNow);
                            late.dx=warp?atanf(-x/focalX):0.f;late.dy=warp?atanf(-y/focalY):0.f;
                        });""")
    return sub(s,"if(doWarp && jfFlow>=0)historyReadDone[jfFlow]=warpDone;","if((doWarp || jf_live::Enabled()) && jfFlow>=0)historyReadDone[jfFlow]=warpDone;")
edit("main.cpp",main)
print("Opt-in live DA3 geometry connected to actual FG native LateWarp submission for real and synthetic anchors. Blocking quality-first CUDA PyTorch worker; no flat fallback in live mode.")
