from pathlib import Path
root=Path("fg/source")
def one(s,a,b):
    if s.count(a)!=1: raise RuntimeError("all-frame anchor: "+a[:160]+" count="+str(s.count(a)))
    return s.replace(a,b,1)
def edit(n,f):
    p=root/n;p.write_text(f(p.read_text(encoding="utf-8")),encoding="utf-8")

# Warp each admitted output, without adding refresh-only cached presents.
# FG Off remains strictly real-only. A generated image retains the source
# camera displacement captured when that prediction was selected.
edit("v133_pacing.h",lambda s:one(s,
    "constexpr bool ShouldWarp(bool freshCapture) const { return freshCapture && lateWarp; }",
    "constexpr bool ShouldWarp(bool freshCapture) const { return lateWarp && CanPresent(freshCapture); }"))
def main(s):
    s=one(s,"                    if(!real){wp.dx=0.f;wp.dy=0.f;}\n                    const UINT64 warpDone=d.nextAllocatorFenceValue++;",
            "                    const UINT64 warpDone=d.nextAllocatorFenceValue++;")
    # The stored residual is the backward flow corresponding to the
    # extrapolated camera shift. The existing predictor adds this residual
    # once, before computing the late delta. Do not apply it a second time.
    # Calibrate projection for the source's actual aspect ratio. A nominal
    # CS2 4:3 vertical FOV of 73.74 degrees implies tan(vfov/2)=0.75.
    s=one(s,"const float focal=float(d.height)*.5f/tanf(60.f*.00872664626f);\n                    const float ty=tanf(60.f*.00872664626f),tx=ty*float(d.width)/d.height;",
          "const float ty=.75f,tx=ty*float(d.sourceWidth)/std::max(1u,d.sourceHeight);\n                    const float focalX=float(d.width)*.5f/tx,focalY=float(d.height)*.5f/ty;")
    s=one(s,"doWarp?atanf(-sx/focal):0.f,doWarp?atanf(-sy/focal):0.f,",
          "doWarp?atanf(-sx/focalX):0.f,doWarp?atanf(-sy/focalY):0.f,")
    return s
edit("main.cpp",main)

def compositor(s):
    s=one(s,"const bool evaluate = fresh && real && (p.dx!=0.f || p.dy!=0.f);",
            "const bool evaluate = fresh && (p.dx!=0.f || p.dy!=0.f);")
    s=one(s,"const bool measure=costReadback_!=nullptr&&fresh&&real&&(p.dx!=0.f||p.dy!=0.f);",
            "const bool measure=costReadback_!=nullptr&&fresh&&(p.dx!=0.f||p.dy!=0.f);")
    s=one(s,"native_.Evaluate(l,ngxColor,mask,p.dx,p.dy,p.tanX,p.tanY,0.f,0.f);",
          """const float ay=cacheIsReal_?0.f:atanf(2.f*anchorX*p.tanX/float(w_));
            const float ap=cacheIsReal_?0.f:atanf(2.f*anchorY*p.tanY/float(h_));
            native_.Evaluate(l,ngxColor,mask,p.dx,p.dy,p.tanX,p.tanY,ay,ap);""")
    # Preserve binary real-pixel restoration and native output, no blend.
    assert "return realNow.Load(int3(p,0));\n    return nativeWarp.Load(int3(p,0));" in s
    return s
edit("v130_protected_warp.h",compositor)
p=Path("fg/tests/v133_pacing.cpp")
s=p.read_text(encoding="utf-8")
s=one(s,"assert(!mode.ShouldWarp(false));","assert(mode.ShouldWarp(false)==(warp && multiplier!=1));")
p.write_text(s,encoding="utf-8")
p=Path("fg/tests/jf_finals_pose.cpp")
s=p.read_text(encoding="utf-8")
s=one(s,"dynamic.ShouldWarp(true)&&!dynamic.ShouldWarp(false)","dynamic.ShouldWarp(true)&&dynamic.ShouldWarp(false)")
p.write_text(s,encoding="utf-8")
print("All admitted real/generated frames eligible for NGX, FG Off real-only, no cached refreshes; source camera residual and 4:3 source projection, unchanged protection.")
