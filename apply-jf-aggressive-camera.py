from pathlib import Path
import math
root=Path("fg/source")
def sub(s,a,b):
    assert s.count(a)==1, "mouse-driven LateWarp anchor mismatch: "+a[:140]
    return s.replace(a,b,1)
def edit(n,f):
    p=root/n
    p.write_text(f(p.read_text(encoding="utf-8")),encoding="utf-8")

# Keep all protection/compositor code unchanged. The existing scheduler invokes
# MousePredict at submission for both real and generated images, including
# cached synthetic refreshes; preserve that behavior and its flow residual.
edit("jf_prediction.h",lambda s:sub(s,
    "cap*stability-age",
    "cap*std::sqrt(stability)-age"))
edit("jf_warp_bound.h",lambda s:sub(s,
    "inline unsigned maxWarpPixels=24;",
    "inline unsigned maxWarpPixels=24,generatedWarpPixels=96;\ninline float verticalFovDegrees=73.7398f;\ninline float PredictionWarpCap(bool real,float realCap,float generatedCap){return real?realCap:generatedCap;}"))
def main(s):
    s=sub(s,'jf::maxWarpPixels=std::min<UINT>(256,GetPrivateProfileIntW(L"LateWarp",L"max_warp_pixels_at_1080",24,mouseIni.c_str()));',
      '''jf::maxWarpPixels=std::min<UINT>(256,GetPrivateProfileIntW(L"LateWarp",L"max_warp_pixels_at_1080",24,mouseIni.c_str()));
    jf::generatedWarpPixels=std::min<UINT>(256,GetPrivateProfileIntW(L"LateWarp",L"generated_warp_pixels_at_1080",96,mouseIni.c_str()));
    jf::verticalFovDegrees=float(std::clamp<UINT>(GetPrivateProfileIntW(L"LateWarp",L"vertical_fov_degrees",74,mouseIni.c_str()),30,120));''')
    s=sub(s,"const float cap=jf::AdaptiveWarpCap(float(jf::maxWarpPixels),ageMs,intervalMs,flowAgeMs,jfFlow>=0);",
      '''const float limit=jf::PredictionWarpCap(real,float(jf::maxWarpPixels),float(jf::generatedWarpPixels));
                    const float cap=jf::AdaptiveWarpCap(limit,ageMs,intervalMs,flowAgeMs,jfFlow>=0);''')
    s=sub(s,"const float focal=float(d.height)*.5f/tanf(60.f*.00872664626f);\n                    const float ty=tanf(60.f*.00872664626f),tx=ty*float(d.width)/d.height;",
      '''// Source aspect defines the game projection; output aspect defines
                    // the stretched pixel coordinates used by MousePredict.
                    const float ty=tanf(jf::verticalFovDegrees*.00872664626f);
                    const float tx=ty*float(d.sourceWidth)/std::max(1u,UINT(d.sourceHeight));
                    const float focalX=float(d.width)*.5f/tx;
                    const float focalY=float(d.height)*.5f/ty;''')
    s=sub(s,"doWarp?atanf(-sx/focal):0.f,doWarp?atanf(-sy/focal):0.f,",
      "doWarp?atanf(-sx/focalX):0.f,doWarp?atanf(-sy/focalY):0.f,")
    return s
edit("main.cpp",main)
p=Path("fg/FrameWarp.ini")
s=p.read_text(encoding="utf-8")
s=sub(s,"max_warp_pixels_at_1080=24","""max_warp_pixels_at_1080=24
; Larger bounded correction on generated frames, 0 disables cap.
generated_warp_pixels_at_1080=96
; CS2 4:3 profile assumption; adjust to actual in-game vertical FOV.
vertical_fov_degrees=74""")
p.write_text(s,encoding="utf-8")
p=Path("fg/tests/jf_warp_bound.cpp")
s=p.read_text(encoding="utf-8")
s=sub(s," float x=12,y=-5;",""" assert(jf::PredictionWarpCap(true,24,96)==24);
 assert(jf::PredictionWarpCap(false,24,96)==96);
 assert(jf::PredictionWarpCap(false,24,0)==0);
 float x=12,y=-5;""")
p.write_text(s,encoding="utf-8")
print("Generated-frame camera response: adaptive 0-3ms lead, independent 96px limit, source-aspect projection. Existing protection preserved. DA3 integration not implemented.")
