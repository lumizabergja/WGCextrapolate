from pathlib import Path
import shutil
root=Path("fg/source")
def sub(s,a,b):
    assert s.count(a)==1,"camera-separated anchor mismatch: "+a[:140]
    return s.replace(a,b,1)
def edit(name,fn):
    p=root/name;p.write_text(fn(p.read_text(encoding="utf-8")),encoding="utf-8")
shutil.copyfile("camera-separated-warp.h",root/"v130_protected_warp.h")
edit("v117_extrapolation.h",lambda s:sub(s,
    "ID3D12Resource* Hud(UINT i)const{return hud_[i].Get();}",
    "ID3D12Resource* Hud(UINT i)const{return hud_[i].Get();}\n    ID3D12Resource* Weight(UINT i)const{return weight_[i].Get();}"))
def main(s):
    s=sub(s,'L"Mouse-driven (LateWarp)"','L"Mouse-driven (Camera reprojection)"')
    s=sub(s,"d.extrapolator.Hud(0),d.extrapolator.Hud(1));",
      "d.extrapolator.Hud(0),d.extrapolator.Hud(1),d.extrapolator.Weight(0),d.extrapolator.Weight(1));")
    s=s.replace("JustFlow native NGX LateWarp ON: real and generated images; estimated residual camera pose.",
      "Camera-separated RGB reprojection ON: raw mouse rotation + independent object motion; no NGX Frame Warp.")
    # MousePredict is calibrated on captured real-frame timestamps.
    # Do not add the old FG camera residual to the raw mouse prediction:
    # the final shader removes the historical camera field per pixel.
    a=s.index("                    if(!real&&!reuseWarp){\n                        jfCacheResidualX=jfCacheResidualY=0.f;")
    b=s.index("                    const double ageMs=",a)
    s=s[:a]+s[b:]
    a=s.index("                    const bool doWarp=learned && jf::BoundWarp(")
    b=s.index("                    const float hx=0.f,hy=0.f;",a)
    s=s[:a]+"""                    if(learned)jf::BoundWarp(sx,sy,float(d.height),cap);
                    else sx=sy=0.f;
                    // A calibrated stop still needs camera cancellation on
                    // generated frames. Zero mouse rotation is not a reason
                    // to reuse the predicted historical camera movement.
                    const bool doWarp=learned;
                    const float ty=tanf(60.f*.00872664626f);
                    const float tx=ty*float(d.sourceWidth)/d.sourceHeight;
                    const float focalX=.5f*float(d.width)/tx,focalY=.5f*float(d.height)/ty;
                    const bool matching=jfFlow>=0 && jfT1[jfFlow]==latestTime;
                    V130ProtectedWarp::Params wp{
                        doWarp?atanf(-sx/focalX):0.f,doWarp?atanf(-sy/focalY):0.f,
                        jfFlow>=0?jfMedianX[jfFlow]:0.f,jfFlow>=0?jfMedianY[jfFlow]:0.f,
                        tx,ty,jfFlow>=0?1.f:0.f,real?0.f:1.f,
                        1.f/d.width,1.f/d.height,
                        real?0.f:v130CacheAlpha,matching?1.f:0.f,
                        float(std::max(0,jfFlow)),0.f,0.f,doWarp?1.f:0.f};
"""+s[b:]
    # Lock the exact flow resource until the final read completes, including
    # zero mouse rotation where camera separation still reads motion.
    assert "if(doWarp && jfFlow>=0)historyReadDone[jfFlow]=warpDone;" in s
    return s
edit("main.cpp",main)
p=Path("fg/FrameWarp.ini");s=p.read_text(encoding="utf-8")
s=s.replace("; Adaptive read-only camera lead, 0 disables, maximum 3 ms.",
            "; Adaptive read-only raw mouse lead for camera-separated RGB reprojection, 0 disables, maximum 3 ms.")
p.write_text(s,encoding="utf-8")
print("Camera-separated final reconstruction installed; no proprietary NGX Frame Warp evaluator.")
