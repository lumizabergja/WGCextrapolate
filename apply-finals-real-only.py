from pathlib import Path
root=Path("fg/source")
def one(s,a,b):
    if s.count(a)!=1: raise RuntimeError("real-only native output anchor: "+a[:160]+" count="+str(s.count(a)))
    return s.replace(a,b,1)
def edit(n,f):
    p=root/n;p.write_text(f(p.read_text(encoding="utf-8")),encoding="utf-8")

# Only real capture admission can authorize Frame Warp, regardless of FG
# multiplier. No additional cache-only presentations. Keep the original
# extrapolation helper enabled in precisely its previous FG-on modes.
def pacing(s):
    return one(s,"constexpr bool AllowsCachedWarp() const { return GeneratesFrames() && lateWarp; }",
        "constexpr bool AllowsCachedWarp() const { return false; }\n    constexpr bool ShouldWarp(bool freshCapture) const { return freshCapture && lateWarp; }")
edit("v133_pacing.h",pacing)
def main(s):
    s=one(s,"jf::IntelPredict intelPredict(presentation.AllowsCachedWarp());",
        "jf::IntelPredict intelPredict(presentation.GeneratesFrames() && v130WarpEnabled_);")
    s=one(s,"const bool doWarp=learned && jfFlow>=0 && jf::BoundWarp(sx,sy,float(d.height),cap);",
        "const bool doWarp=presentation.ShouldWarp(real) && learned && jfFlow>=0 && jf::BoundWarp(sx,sy,float(d.height),cap);")
    # Defensive zero on synthetic frames independent of the calibration
    # branch and no latewarp source-pose extrapolation.
    s=one(s,"                    const UINT64 warpDone=d.nextAllocatorFenceValue++;",
        "                    if(!real){wp.dx=0.f;wp.dy=0.f;}\n                    const UINT64 warpDone=d.nextAllocatorFenceValue++;")
    s=one(s,'L"max_warp_pixels_at_1080",24,','L"max_warp_pixels_at_1080",0,')
    return s
edit("main.cpp",main)
# Keep the original mask generator, native center/rect protection and
# original extrapolation shaders intact. Final output is a binary select.
# Do not rely on the private runtime alone to preserve excluded pixels.
def compositor(s):
    s=one(s,"const bool evaluate = p.dx!=0.f || p.dy!=0.f;",
          "const bool evaluate = fresh && real && (p.dx!=0.f || p.dy!=0.f);")
    s=one(s,"const bool measure=costReadback_!=nullptr&&(p.dx!=0.f||p.dy!=0.f);",
          "const bool measure=costReadback_!=nullptr&&fresh&&real&&(p.dx!=0.f||p.dy!=0.f);")
    a=s.index("float2 SourceUV(float2 uv)")
    b=s.index("float4 PSSanitize",a)
    s=s[:a]+r'''float4 PSNative(V i):SV_Target{
    const int2 p=int2(i.p.xy);
    const float distancePx=length((i.uv-.5)/pixel);
    [branch] if((radius>0 && distancePx<=radius) || MaskAt(p)>.5)
        return realNow.Load(int3(p,0));
    return nativeWarp.Load(int3(p,0));
}
'''+s[b:]
    # Fresh real frames already have a matching source and zero alpha.
    # Never generate an alternative camera pose from an extrapolation.
    s=one(s,"const float ay=cacheIsReal_?0.f:atanf(2.f*anchorX*p.tanX/float(w_));\n            const float ap=cacheIsReal_?0.f:atanf(2.f*anchorY*p.tanY/float(h_));\n            native_.Evaluate(l,ngxColor,mask,p.dx,p.dy,p.tanX,p.tanY,ay,ap);",
        "native_.Evaluate(l,ngxColor,mask,p.dx,p.dy,p.tanX,p.tanY,0.f,0.f);")
    return s
edit("v130_protected_warp.h",compositor)
p=root/"jf_warp_bound.h"
s=p.read_text(encoding="utf-8")
p.write_text(one(s,"inline unsigned maxWarpPixels=24;","inline unsigned maxWarpPixels=0;"),encoding="utf-8")
p=Path("fg/FrameWarp.ini")
s=p.read_text(encoding="utf-8")
p.write_text(one(s,"max_warp_pixels_at_1080=24","max_warp_pixels_at_1080=0"),encoding="utf-8")
p=Path("fg/tests/v133_pacing.cpp")
s=p.read_text(encoding="utf-8")
s=one(s,"assert(mode.AllowsCachedWarp() == (multiplier != 1 && warp));",
    "assert(!mode.AllowsCachedWarp());\n            assert(mode.ShouldWarp(true)==warp);\n            assert(!mode.ShouldWarp(false));")
p.write_text(s,encoding="utf-8")
p=Path("fg/tests/jf_finals_pose.cpp")
s=p.read_text(encoding="utf-8")
s=one(s,"static_assert(off.UsesMotionPresenter()&&!off.GeneratesFrames()&&!off.AllowsCachedWarp());",
    "static_assert(off.UsesMotionPresenter()&&!off.GeneratesFrames()&&!off.AllowsCachedWarp());\n static_assert(off.ShouldWarp(true)&&!off.ShouldWarp(false));\n constexpr v133::PresentationMode dynamic{0,true};\n static_assert(dynamic.GeneratesFrames()&&dynamic.ShouldWarp(true)&&!dynamic.ShouldWarp(false)&&!dynamic.AllowsCachedWarp());")
p.write_text(s,encoding="utf-8")
print("Fresh real captures only; synthetic output copied untouched by LateWarp. Original detector; binary native pixel restore; native NGX world output; no custom blend; optional cap defaults off.")
