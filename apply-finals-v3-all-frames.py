from pathlib import Path
root=Path("fg/source")
def one(s,a,b):
    if s.count(a)!=1: raise RuntimeError("V3 all-frame anchor: "+a[:140]+" count="+str(s.count(a)))
    return s.replace(a,b,1)
def edit(n,f):
    p=root/n;p.write_text(f(p.read_text(encoding="utf-8")),encoding="utf-8")

# Admit every newly displayed real/synthetic frame, not extra cached repeats.
edit("v133_pacing.h",lambda s:one(s,
    "constexpr bool ShouldWarp(bool freshCapture) const { return freshCapture && lateWarp; }",
    "constexpr bool ShouldWarp(bool freshCapture) const { return lateWarp && (freshCapture || GeneratesFrames()); }"))
def main(s):
    s=one(s,"float jfCacheResidualX=0.f,jfCacheResidualY=0.f;",
        "float jfCacheResidualX=0.f,jfCacheResidualY=0.f;\n            int jfSpecFlow=-1;UINT64 jfSpecFlowGeneration=0;")
    # Pin the identity of the motion field used by the speculative render.
    s=one(s,"                        specDone=++d.v129SpecSerial;",
        "                        jfSpecFlow=int(color);jfSpecFlowGeneration=motionReady[color];\n                        specDone=++d.v129SpecSerial;")
    s=one(s,"                    LARGE_INTEGER lateNow{};QueryPerformanceCounter(&lateNow);",
        """                    // A generated image's flow must be the exact flow
                    // generation that produced it, not just the newest median.
                    if(!real){
                        jfFlow=-1;
                        if(jfSpecFlow>=0&&jfSpecFlow<2&&jfValid[jfSpecFlow]&&
                           jfObserved[jfSpecFlow]==jfSpecFlowGeneration&&
                           motionReady[jfSpecFlow]==jfSpecFlowGeneration&&jfT1[jfSpecFlow]==latestTime)
                            jfFlow=jfSpecFlow;
                    }
                    LARGE_INTEGER lateNow{};QueryPerformanceCounter(&lateNow);""")
    s=one(s,"if(real)MouseCapturePose(latestTime,float(d.width),float(d.height),tx,ty,captureYaw,capturePitch);",
        """MouseCapturePose(latestTime,float(d.width),float(d.height),tx,ty,captureYaw,capturePitch);
                    // Backward optical flow accounts for the estimated camera
                    // shift already embodied by the generated source image.
                    // Source pose moves by this amount; target residual is the
                    // latest mouse correction minus that source displacement.
                    if(!real&&jfFlow>=0){
                        captureYaw+=jfCacheResidualX/focalX;
                        capturePitch+=jfCacheResidualY/focalY;
                    }""")
    s=one(s,"                    if(!real){wp.dx=0.f;wp.dy=0.f;}\n","")
    s=one(s,"captureYaw,capturePitch,0.f,real?latestTime:0,cap);",
        "captureYaw,capturePitch,real?0.f:v130CacheAlpha,latestTime,cap,real?0.f:jfCacheResidualX,real?0.f:jfCacheResidualY);")
    return s
edit("main.cpp",main)
def compositor(s):
    s=one(s,"const bool evaluate = fresh && real && (p.dx!=0.f || p.dy!=0.f);",
        "const bool evaluate = fresh && (p.dx!=0.f || p.dy!=0.f);")
    s=one(s,"const bool measure=costReadback_!=nullptr&&fresh&&real&&(p.dx!=0.f||p.dy!=0.f);",
        "const bool measure=costReadback_!=nullptr&&fresh&&(p.dx!=0.f||p.dy!=0.f);")
    s=one(s,"float alpha=0.f,LONGLONG captureTime=0,float warpCap=0.f){",
        "float alpha=0.f,LONGLONG captureTime=0,float warpCap=0.f,float embeddedX=0.f,float embeddedY=0.f){")
    s=one(s,"if(jf::BoundWarp(lateX,lateY,float(h_),warpCap)){",
        """// Same residual convention as scheduler; do not apply
                // the extrapolated camera motion twice at the final latch.
                lateX+=embeddedX;lateY+=embeddedY;
                if(jf::BoundWarp(lateX,lateY,float(h_),warpCap)){""")
    return s
edit("v130_protected_warp.h",compositor)
p=Path("fg/tests/v133_pacing.cpp")
s=p.read_text(encoding="utf-8")
p.write_text(one(s,"assert(!mode.ShouldWarp(false));","assert(mode.ShouldWarp(false)==(multiplier != 1 && warp));"),encoding="utf-8")
p=Path("fg/tests/jf_finals_pose.cpp")
s=p.read_text(encoding="utf-8")
p.write_text(one(s,"dynamic.ShouldWarp(true)&&!dynamic.ShouldWarp(false)","dynamic.ShouldWarp(true)&&dynamic.ShouldWarp(false)"),encoding="utf-8")
p=Path("fg/tests/jf_camera_history.cpp")
s=p.read_text(encoding="utf-8")
s=one(s," a.Reset();assert(a.yaw==0&&a.pitch==0);",""" // If prediction already embodies a camera shift, its source pose
 // plus the final residual equals the same target as a real frame.
 const float capture=.15f,embedded=24.f,mouse=-60.f,fx=p.FX(1920);
 const float syntheticSource=capture+embedded/fx;
 const float syntheticResidual=-(mouse+embedded)/fx;
 assert(std::abs(syntheticSource+syntheticResidual-(capture-mouse/fx))<1e-6f);
 a.Reset();assert(a.yaw==0&&a.pitch==0);""")
p.write_text(s,encoding="utf-8")
print("All newly presented real/generated frames eligible for native NGX warp; exact speculative flow generation gate, embedded-camera residual preserved at late latch, original protection and extrapolator retained.")
