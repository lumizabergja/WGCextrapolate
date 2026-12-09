from pathlib import Path
import re
root=Path("fg/source")
assets=Path("fg/justflow-original")
def sub(s,a,b):
    assert s.count(a)==1,"direct mouse anchor mismatch: "+a[:160]
    return s.replace(a,b,1)
def edit(n,f):
    p=root/n;p.write_text(f(p.read_text(encoding="utf-8")),encoding="utf-8")

# Camera command is per generated frame, not stored in the historical
# field. Historical correspondences must remain untouched for scoring.
def shader(s):
    s=sub(s,"uint priorHudValid; };","uint priorHudValid; float2 mouseAngle; float2 oldCameraAngle; float2 cameraTan; uint mouseControl; uint cameraPadding; };")
    a=s.index("float CandidateScore(")
    b=s.index("float StaticWeight(",a)
    old=s[a:b]
    # Disabled mode retains the original implementation byte-for-byte.
    new=old.replace("CandidateScore(","OriginalCandidateScore(").replace("CandidateGather(","OriginalCandidateGather(")
    new+=r"""
// Inverse project the target ray through calibrated camera rotation.
// Mouse angles refer to the last real image, not velocity per frame.
float2 CameraUV(float2 uv,float2 yawSC,float2 pitchSC){
    float3 ray=float3((uv.x*2-1)*cameraTan.x,(1-uv.y*2)*cameraTan.y,1);
    float sy=yawSC.x,cy=yawSC.y,sp=pitchSC.x,cp=pitchSC.y;
    float3 q=float3(cy*ray.x+sy*sp*ray.y+sy*cp*ray.z,
                    cp*ray.y-sp*ray.z,
                    -sy*ray.x+cy*sp*ray.y+cy*cp*ray.z);
    return .5+float2(q.x/cameraTan.x,-q.y/cameraTan.y)*(.5/max(q.z,.001));
}
float2 HistoricalCamera(float2 uv,float2 ys,float2 ps){
    return CameraUV(uv,ys,ps)-uv;
}
float ControlledScore(float2 cameraUV,float2 sampleAt,float2 back,float2 extent,
                      float2 ys,float2 ps,out float2 source){
    // Predict object residual from flow, but use the commanded camera pose
    // for the target. Do not use corrected vectors for history matching.
    float2 residual=back-HistoricalCamera(sampleAt,ys,ps);
    source=cameraUV+residual*t;
    float2 previous=source+back;
    if(any(source<0.0)||any(source>1.0)||any(previous<0.0)||any(previous>1.0))return 1e6;
    float2 local=mv.SampleLevel(samp,source,0)/extent;
    float2 localResidual=local-HistoricalCamera(source,ys,ps);
    float error=length((localResidual-residual)*extent);
    float match=abs(gcur.SampleLevel(samp,source,0)-gprev.SampleLevel(samp,previous,0));
    return .25*error+8*match;
}
float4 CandidateGather(float2 uv,float2 initial){
    [branch] if(mouseControl==0)return OriginalCandidateGather(uv,initial);
    float2 extent=float2(ww,wh);
    float sy,cy,sp,cp,hsy,hcy,hsp,hcp;
    sincos(mouseAngle.x,sy,cy);sincos(mouseAngle.y,sp,cp);
    sincos(oldCameraAngle.x,hsy,hcy);sincos(oldCameraAngle.y,hsp,hcp);
    float2 ys=float2(hsy,hcy),ps=float2(hsp,hcp);
    float2 q=CameraUV(uv,float2(sy,cy),float2(sp,cp));
    float2 anchor=saturate(q);
    float2 seed=mv.SampleLevel(samp,anchor,0)/extent;
    float2 chosen;
    float best=ControlledScore(q,anchor,seed,extent,ys,ps,chosen);
    float2 support=saturate(chosen);
    [loop]for(int y=-1;y<=1;++y){
        [loop]for(int x=-1;x<=1;++x){
            float2 at=saturate(support+float2(x,y)*2.0/extent);
            float2 candidate=mv.SampleLevel(samp,at,0)/extent;
            float2 source;
            float cost=ControlledScore(q,at,candidate,extent,ys,ps,source);
            cost+=.04+.015*length((candidate-seed)*extent);
            if(cost<best){best=cost;chosen=source;}
        }
    }
    if(best>=1e6)chosen=q;
    if(any(chosen<0.0)||any(chosen>1.0))return src.SampleLevel(samp,uv,0);
    // Keep stationary screen layers intact at BOTH ends of the mapping.
    // The existing destination HUD and rectangle protection still follows.
    float2 p=chosen*extent;
    [loop]for(uint k=0;k<min(nrects,64u);++k){
        if(p.x>=rects[k*4]&&p.y>=rects[k*4+1]&&p.x<rects[k*4+2]&&p.y<rects[k*4+3])
            return src.SampleLevel(samp,uv,0);
    }
    float2 d=(chosen-.5)*outputSize;
    if(radius>0&&length(d)<=radius)return src.SampleLevel(samp,uv,0);
    [branch]if(reuseWeights!=0 && cachedWeight.SampleLevel(samp,chosen,0)>.9)
        return src.SampleLevel(samp,uv,0);
    return src.SampleLevel(samp,chosen,0);
}
"""
    return s[:a]+new+s[b:]
for name in ("warp-native-center.hlsl","warp-direct-cached.hlsl"):
    p=assets/name;p.write_text(shader(p.read_text(encoding="utf-8")),encoding="utf-8")

def extrap(s):
    for tag in ("JFCOMPUTE","JFDIRECT"):
        a=s.index('R"'+tag+'(')+len('R"'+tag+'(')
        b=s.index(')'+tag+'";',a)
        s=s[:a]+shader(s[a:b])+s[b:]
    s=sub(s,"params[1].Constants.Num32BitValues=14;","params[1].Constants.Num32BitValues=22;")
    s=sub(s,"bool reuseWeights=false,bool priorHudValid=false) {",
      """bool reuseWeights=false,bool priorHudValid=false,
              bool mouseControl=false,float mouseYaw=0,float mousePitch=0,
              float oldYaw=0,float oldPitch=0,float tanX=1,float tanY=1) {""")
    s=sub(s,"UINT reuseWeights,priorHudValid;};",
      "UINT reuseWeights,priorHudValid;float mouseYaw,mousePitch,oldYaw,oldPitch,tanX,tanY;UINT mouseControl,padding;};")
    s=sub(s,"static_assert(sizeof(Constants)==56);","static_assert(sizeof(Constants)==88);")
    s=sub(s,"reuseWeights?1u:0u,priorHudValid?1u:0u};",
      "reuseWeights?1u:0u,priorHudValid?1u:0u,mouseYaw,mousePitch,oldYaw,oldPitch,tanX,tanY,mouseControl?1u:0u,0u};")
    s=sub(s,"list->SetGraphicsRoot32BitConstants(1,14,&args,0);","list->SetGraphicsRoot32BitConstants(1,22,&args,0);")
    s=sub(s,"list->SetComputeRoot32BitConstants(1,14,&args,0);","list->SetComputeRoot32BitConstants(1,22,&args,0);")
    return s
edit("v117_extrapolation.h",extrap)

def main(s):
    s=sub(s,'L"Mouse-driven (Camera reprojection)"','L"Mouse-driven extrapolation"')
    # Remove allocation and execution of the separate compositor. Retain
    # the checkbox's read-only calibration worker, history observation and
    # reset behavior. Old cache is never initialized, so its cadence is off.
    s,n=re.subn(r'if\(v130WarpEnabled_\)\{\s*d\.v130Warp\.Init\(.*?;\s*gLog\.Write\(L"Camera-separated RGB reprojection ON:.*?;\s*\}', 
      'if(v130WarpEnabled_)gLog.Write(L"Direct mouse-controlled extrapolation; no second warp pass.");',s,count=1,flags=re.S)
    assert n==1
    a=s.index("                // V130: sample real input after selecting")
    b=s.index("                // Anchor pacing to the actual Present call",a)
    s=s[:a]+s[b:]
    s=sub(s,"if(!reuseWarp && !v130WarpEnabled_){ID3D12CommandList* lists[]={d.v129CopyLists[frame].Get()};",
      "if(!reuseWarp){ID3D12CommandList* lists[]={d.v129CopyLists[frame].Get()};")
    # Sample as late as the original shader recording allows, after the
    # history and allocator admission tests. Use calibration for this exact
    # real pair. Before calibration, the same selected optical-flow engine
    # continues ordinary extrapolation; never switch capture or OF engine.
    a=s.index("                    d.extrapolator.Draw(d.v129SpecList.Get()")
    s=s[:a]+"""                    jfPoll();
                    float mouseYaw=0.f,mousePitch=0.f,oldYaw=0.f,oldPitch=0.f;
                    const float ty=tanf(60.f*.00872664626f);
                    const float tx=ty*float(d.sourceWidth)/d.sourceHeight;
                    bool mouseControl=false;
                    if(v130WarpEnabled_ && jfValid[color] &&
                       jfT1[color]==latestTime && jfObserved[color]==motionReady[color]){
                        LARGE_INTEGER mouseNow{};QueryPerformanceCounter(&mouseNow);
                        float sx=0.f,sy=0.f;
                        mouseControl=MousePredict(latestTime,mouseNow.QuadPart,sx,sy);
                        if(mouseControl){
                            const double ageMs=1000.*double(std::max<LONGLONG>(0,mouseNow.QuadPart-latestTime))/double(freq);
                            const double intervalMs=1000.*double(realInterval)/double(freq);
                            const float cap=jf::AdaptiveWarpCap(float(jf::maxWarpPixels),ageMs,intervalMs,0.,true);
                            jf::BoundWarp(sx,sy,float(d.height),cap);
                            mouseYaw=atanf(-sx*2.f*tx/float(d.width));
                            mousePitch=atanf(-sy*2.f*ty/float(d.height));
                            oldYaw=atanf(jfMedianX[color]*2.f*tx/float(d.sourceWidth));
                            oldPitch=atanf(jfMedianY[color]*2.f*ty/float(d.sourceHeight));
                        }
                    }
"""+s[a:]
    s=sub(s,"previousTime>0&&jfHudTime[1-color]==previousTime);",
      """previousTime>0&&jfHudTime[1-color]==previousTime,
                        mouseControl,mouseYaw,mousePitch,oldYaw,oldPitch,tx,ty);""")
    # The ordinary prediction path owns the single final color result.
    # Avoid unrelated compositor latency bookkeeping.
    s=s.replace("if(v130WarpEnabled_)warpBudget=std::min(displayStep,\n                    d.v130Warp.PollCost(d.frameFence->GetCompletedValue(),freq));","warpBudget=0;")
    return s
edit("main.cpp",main)
print("Direct mouse-controlled ten-candidate extrapolation, no separate camera compositor.")
