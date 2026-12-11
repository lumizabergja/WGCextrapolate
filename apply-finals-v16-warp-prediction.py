from pathlib import Path
import re
root=Path("fg/source")
def one(s,a,b):
    if s.count(a)!=1: raise RuntimeError("V16 anchor: "+a[:150]+" count="+str(s.count(a)))
    return s.replace(a,b,1)
def edit(p,f):
    p.write_text(f(p.read_text(encoding="utf-8")),encoding="utf-8")

def pacing(s):
    s=one(s,"constexpr bool AllowsCachedWarp() const { return false; }",
          "constexpr bool AllowsCachedWarp() const { return GeneratesFrames() && lateWarp; }")
    s=one(s,"constexpr bool ShouldWarp(bool freshCapture) const { return lateWarp && freshCapture; }",
          "constexpr bool ShouldWarp(bool freshCapture) const { return lateWarp && (freshCapture || AllowsCachedWarp()); }")
    return one(s,"constexpr bool CanPresent(bool freshCapture) const { return freshCapture || GeneratesFrames(); }",
          "constexpr bool CanPresent(bool freshCapture) const { return freshCapture || AllowsCachedWarp(); }")
edit(root/"v133_pacing.h",pacing)

def main(s):
    # Disable the old speculative color engine in ALL V16 modes.
    # Retain allocations and motion capture machinery for compatibility.
    s,n=re.subn(r'UINT generatedLimit=[^;\n]+;', 'UINT generatedLimit=0;',s)
    assert n==1,n
    a=s.index("auto updatePacing=[&]() {")
    b=s.index("\n            };",a)
    s=s[:a]+"""auto updatePacing=[&]() {
                generatedLimit=0;
                step=minStep;"""+s[b:]
    s=one(s,"jf::IntelPredict intelPredict(presentation.GeneratesFrames() && v130WarpEnabled_);",
          "jf::IntelPredict intelPredict(false);")
    # No speculative image or future input is required to admit a camera
    # refresh. Existing DXGI credits, allocator fences, latest capture
    # arbitration and the busy final-queue gate are retained.
    a=s.index("                const auto warpDeadline=(!presentation.AllowsCachedWarp()")
    b=s.index(";",a)+1
    s=s[:a]+"                const auto warpDeadline=nextWarp;"+s[b:]
    s=one(s,"const bool due=haveReal && synthetic<generatedLimit && now.QuadPart>=nextSynthetic;",
          "const bool due=false; // V16 native warp only")
    s=one(s,"const bool prepare=haveReal && synthetic<generatedLimit && now.QuadPart>=nextSynthetic-lead;",
          "const bool prepare=false; // never enqueue optical-flow color prediction")
    a=s.index("                const bool completedPrediction=")
    b=s.index(";",a)+1
    s=s[:a]+"                const bool completedPrediction=false;"+s[b:]
    s=one(s,"const bool reuseWarp=!real && asyncDue && !completedPrediction;",
          "const bool reuseWarp=!real && asyncDue;")
    # Retain real-frame pose across cached refreshes; never add the
    # optical-flow synthetic source displacement.
    s=one(s,"float jfCacheResidualX=0.f,jfCacheResidualY=0.f;",
          "float jfCacheResidualX=0.f,jfCacheResidualY=0.f;\n            float jfAnchorYaw=0.f,jfAnchorPitch=0.f;")
    a=s.index("                    // A generated image's flow must be the exact flow")
    b=s.index("                    LARGE_INTEGER lateNow",a)
    s=s[:a]+s[b:]
    s=one(s,"bool learned=real&&MousePredict(latestTime,lateNow.QuadPart,sx,sy);",
          "bool learned=MousePredict(latestTime,lateNow.QuadPart,sx,sy);")
    a=s.index("                    if(!real&&!reuseWarp){\n                        jfCacheResidualX=jfCacheResidualY=0.f;")
    b=s.index("                    if(!real){sx+=jfCacheResidualX;sy+=jfCacheResidualY;}",a)
    b+=len("                    if(!real){sx+=jfCacheResidualX;sy+=jfCacheResidualY;}")
    s=s[:a]+"                    jfCacheResidualX=jfCacheResidualY=0.f;"+s[b:]
    s=one(s,"const bool allowWarp=real&&presentation.ShouldWarp(real)&&learned&&jfFlow>=0;",
          "const bool allowWarp=presentation.ShouldWarp(real)&&learned&&jfFlow>=0;")
    a=s.index("                    float captureYaw=0.f,capturePitch=0.f;")
    b=s.index("                    }",s.index("                    if(!real&&jfFlow>=0){",a))+len("                    }")
    s=s[:a]+"""                    if(real){
                        jfAnchorYaw=jfAnchorPitch=0.f;
                        MouseCapturePose(latestTime,float(d.width),float(d.height),tx,ty,jfAnchorYaw,jfAnchorPitch);
                    }
                    const float captureYaw=jfAnchorYaw,capturePitch=jfAnchorPitch;"""+s[b:]
    # V16 uses only real texture copies or retained real texture reads.
    # Preserve actual native Warp submission and exact generation fences.
    s=one(s,"(!real&&!reuseWarp)?d.v129Surface.Get():nullptr,jfFlow>=0?jfObserved[jfFlow]:0,",
          "nullptr,jfFlow>=0?jfObserved[jfFlow]:0,")
    # Update log/status to describe the new mode.
    s=one(s,'L"NVIDIA LateWarp on real and generated frames."',
          'L"NVIDIA LateWarp camera-only prediction from retained real captures."')
    return s
edit(root/"main.cpp",main)

def compositor(s):
    s=one(s,"const bool evaluate = fresh && real && allowWarp;",
          "const bool evaluate = haveCache_ && cacheIsReal_ && allowWarp;")
    s=one(s,"const bool measure=costReadback_!=nullptr&&fresh&&real&&allowWarp;",
          "const bool measure=costReadback_!=nullptr&&haveCache_&&cacheIsReal_&&allowWarp;")
    # Cost timestamps may precede cache publication on the first capture.
    # Measure admitted real frames too.
    s=one(s,"const bool measure=costReadback_!=nullptr&&haveCache_&&cacheIsReal_&&allowWarp;",
          "const bool measure=costReadback_!=nullptr&&allowWarp&&(real||(haveCache_&&cacheIsReal_));")
    s=one(s,"bool worldReady_{};UINT64 maskGeneration_[2]{};",
          "bool worldReady_{};UINT64 maskGeneration_[2]{};LONGLONG nativeAnchorTime_=0;")
    s=one(s,"void ResetHistory(){haveCache_=haveReal_=cacheIsReal_=false;",
          "void ResetHistory(){nativeAnchorTime_=0;haveCache_=haveReal_=cacheIsReal_=false;")
    s=one(s,"maskGeneration_[flowIndex]=maskGeneration;maskHudValid_[flowIndex]=temporalHudReady;\n                    native_.Invalidate();",
          "maskGeneration_[flowIndex]=maskGeneration;maskHudValid_[flowIndex]=temporalHudReady;\n                    worldReady_=false;native_.Invalidate();")
    # Only first eligible evaluation for each real anchor advances native
    # history, including an anchor first warped on a later refresh.
    s=one(s,"native_.Evaluate(l,ngxColor,mask,p.dx,p.dy,p.tanX,p.tanY,anchorX,anchorY,true);",
          """const bool newAnchor=nativeAnchorTime_!=captureTime;
            native_.Evaluate(l,ngxColor,mask,p.dx,p.dy,p.tanX,p.tanY,anchorX,anchorY,newAnchor);
            nativeAnchorTime_=captureTime;""")
    return s
edit(root/"v130_protected_warp.h",compositor)
def native(s):
    s=one(s,"previousProj_[16]{};bool previousRealValid_=false;",
          "previousProj_[16]{},anchorPrevious_[16]{},anchorPreviousProj_[16]{};bool previousRealValid_=false;")
    s=one(s,'p->Set("Latewarp.PrevRenderedWorldToViewMatrix",static_cast<void*>(previousRealValid_?previousReal_:source_));\n        p->Set("Latewarp.PrevRenderedViewToClipMatrix",static_cast<void*>(previousRealValid_?previousProj_:proj_));',
          '''if(realCapture){
            memcpy(anchorPrevious_,previousRealValid_?previousReal_:source_,sizeof(source_));
            memcpy(anchorPreviousProj_,previousRealValid_?previousProj_:proj_,sizeof(proj_));
        }
        p->Set("Latewarp.PrevRenderedWorldToViewMatrix",static_cast<void*>(anchorPrevious_));
        p->Set("Latewarp.PrevRenderedViewToClipMatrix",static_cast<void*>(anchorPreviousProj_));''')
    return s
edit(root/"justflow-native-latewarp.h",native)

edit(Path("fg/tests/v133_pacing.cpp"),lambda s:one(one(one(s,
    "assert(!mode.AllowsCachedWarp());","assert(mode.AllowsCachedWarp()==(multiplier!=1&&warp));"),
    "assert(!mode.ShouldWarp(false));","assert(mode.ShouldWarp(false)==(multiplier!=1&&warp));"),
    "assert(mode.CanPresent(false) == (multiplier != 1));","assert(mode.CanPresent(false)==(multiplier!=1&&warp));"))
edit(Path("fg/tests/jf_finals_pose.cpp"),lambda s:one(s,
    "dynamic.ShouldWarp(true)&&!dynamic.ShouldWarp(false)&&!dynamic.AllowsCachedWarp()",
    "dynamic.ShouldWarp(true)&&dynamic.ShouldWarp(false)&&dynamic.AllowsCachedWarp()"))
edit(Path("fg/FrameWarp.ini"),lambda s:one(s,
    "; Warp is evaluated only for freshly captured real frames.",
    "; V16: with LateWarp on and Dynamic/2x-6x selected, reproject the latest real frame at the display cadence.\n; Off = fresh real frames only. No optical-flow color generation in any V16 mode.\n; Dynamic target caps the camera refresh rate; fixed multipliers use monitor refresh."))
print("V16 native NGX camera-only prediction. Original real anchor, flat depth, V7 protection, no speculative optical-flow color draws, no AI depth runtime. Runtime GPU validation pending.")
