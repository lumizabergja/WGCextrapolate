from pathlib import Path
import hashlib
root=Path("fg/source")
p=root/"main.cpp"
def one(s,a,b):
    if s.count(a)!=1: raise RuntimeError("Expected unique anchor: "+a[:120])
    return s.replace(a,b,1)
# Keep the exact V1 capture, flow, protection and final compositor.
protected=[root/n for n in ("nvof_bridge.h","nvof_cuda_bridge.cpp","dlss_bridge.h","v130_protected_warp.h")]
digests={q:hashlib.sha256(q.read_bytes()).digest() for q in protected}
s=p.read_text(encoding="utf-8")
s=one(s,"                    jf::DirectCamera camera{}; // pure world prediction; final pose is late-latched",'''                    // Input is sampled for each new generated frame, before its existing draw.
                    // No final-pass camera adjustment and no mouse extrapolation.
                    jf::DirectCamera camera{};
                    if(jf::mouseFrames && previousTime>0 && latestTime>previousTime &&
                       v130TanX>0.f && v130TanY>0.f){
                        LARGE_INTEGER inputNow{};QueryPerformanceCounter(&inputNow);
                        double counts[4]{};
                        if(inputNow.QuadPart>=latestTime &&
                           inputNow.QuadPart-latestTime<=freq/20 &&
                           MouseAnglesInput(previousTime,latestTime,inputNow.QuadPart,counts)){
                            constexpr double rad=.017453292519943295;
                            const double gx=gMouseSensitivity*gMouseYawDegreesPerCount*rad;
                            const double gy=gMouseSensitivity*gMousePitchDegreesPerCount*rad;
                            if(jf::SafeRotation(counts[0],counts[1],gx,gy)&&
                               jf::SafeRotation(counts[2],counts[3],gx,gy)){
                                camera.tanX=v130TanX;camera.tanY=v130TanY;
                                camera.prior=jf::MouseRotation(counts[0],counts[1],gx,gy);
                                camera.current=jf::MouseRotation(counts[2],counts[3],gx,gy);
                            }
                        }
                    }''')
s=one(s,"DirectLatency V1: optical-flow extrapolation only; camera reprojection disabled; original presenter.","DirectLatency V1 Interactive Math: raw input conditions generated frames; identity final presenter.")
assert "params.dx=0.f;params.dy=0.f;" in s
p.write_text(s,encoding="utf-8")
h=root/"jf_direct_camera.h"
s=h.read_text(encoding="utf-8")
s=one(s,"inline Rotation MouseRotation(",'''// Decline large or invalid input intervals instead of projecting behind the view.
inline bool SafeRotation(double dx,double dy,double gx,double gy){
    const double yaw=dx*gx,pitch=dy*gy;
    return std::isfinite(yaw)&&std::isfinite(pitch)&&
           std::abs(yaw)<=.30&&std::abs(pitch)<=.30;
}
inline Rotation MouseRotation(''')
h.write_text(s,encoding="utf-8")
# Exact inverse perspective from the existing dormant shader; remove historical
# camera displacement from backward OF, and condition the same synthesis on
# actual input. No extra shader dispatch, GPU buffer, or final warp.
for q in [root/"v117_extrapolation.h",Path("fg/justflow-original/warp-direct-cached.hlsl"),Path("fg/justflow-original/warp-native-center.hlsl")]:
    s=q.read_text(encoding="utf-8")
    old="const float2 candidate=cameraSample(uv,currentRot)+t*(duv-(cameraSample(uv,priorRot)-uv));"
    new="""const float2 liveSource=cameraSample(uv,currentRot);
        const float2 historicalCamera=cameraSample(uv,priorRot)-uv;
        const float2 residual=duv-historicalCamera;
        const float2 candidate=liveSource+t*residual;"""
    if old not in s: raise RuntimeError("Dormant mathematical predictor missing: "+str(q))
    s=s.replace(old,new)
    # Existing out-of-bounds and HUD protection checks are retained.
    q.write_text(s,encoding="utf-8")
q=Path("fg/FrameWarp.ini")
s=q.read_text(encoding="utf-8")
import re
if re.search(r"(?m)^\[MouseFrames\]\s*$",s):
    s,n=re.subn(r"(?m)(^\[MouseFrames\][^\[]*?^enabled=)[01]",r"\g<1>1",s,count=1)
    if n!=1: raise RuntimeError("MouseFrames enable setting missing")
else:
    s+="\n[MouseFrames]\nenabled=1\n"
q.write_text(s,encoding="utf-8")
q=Path("fg/tests/jf_mouse_frames.cpp")
s=q.read_text(encoding="utf-8")
s=one(s,"int main(){",'''int main(){
    // Exact zero-input and opposite-sign rotation; reject unsafe intervals.
    assert(jf::SafeRotation(0,0,.001,.001));
    assert(jf::SafeRotation(100,-100,.001,.001));
    assert(!jf::SafeRotation(1000,0,.001,.001));
    assert(!jf::SafeRotation(0,0,std::numeric_limits<double>::infinity(),.001));
    const auto mathZero=jf::MouseRotation(0,0,.001,.001);
    const auto mathRight=jf::MouseRotation(100,0,.001,.001);
    const auto mathLeft=jf::MouseRotation(-100,0,.001,.001);
    assert(mathZero.sy==0&&mathZero.cy==1);
    assert(std::abs(mathRight.sy+mathLeft.sy)<1e-6);
    // At center, exact pinhole inverse yaw = tan(yaw).
    assert(std::abs(mathRight.sy/mathRight.cy-std::tan(.1))<1e-6);
''')
q.write_text(s,encoding="utf-8")
for q,d in digests.items():
    assert hashlib.sha256(q.read_bytes()).digest()==d,"Changed protected base: "+str(q)
print("Interactive math: original V1 final presenter, masks and flow preserved; actual input conditions existing generated-frame synthesis.")
