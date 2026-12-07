"""Remove calibration waits from the actual mouse path; refresh camera
input immediately before the generated draw, keeping original pacing."""
from pathlib import Path
root=Path("fg/source")
def sub(s,a,b):
    assert s.count(a)==1,"responsive mouse anchor mismatch: "+a[:140]+f" ({s.count(a)})"
    return s.replace(a,b,1)
def edit(p,f):
    p.write_text(f(p.read_text(encoding="utf-8")),encoding="utf-8")
def mouse(s):
    s=sub(s,"unsigned long long fitEpoch=0;","std::atomic<unsigned long long> fitEpoch{0};")
    s=sub(s,"    SetThreadPriority(GetCurrentThread(),THREAD_PRIORITY_ABOVE_NORMAL);",
          "    SetThreadPriority(GetCurrentThread(),THREAD_PRIORITY_HIGHEST);")
    # The fitting worker can never block mouse prediction or observation.
    s=sub(s,"    if (t1 <= t0) return;\n    std::lock_guard<std::mutex> lk(mu);",
          "    if (t1 <= t0) return;\n    std::unique_lock<std::mutex> lk(mu,std::try_to_lock);\n    if(!lk.owns_lock())return;")
    a=s.index("bool MousePredict(LONGLONG t_frame, LONGLONG t_now, float& sx, float& sy,bool allowLead)")
    p=s[:a];q=s[a:]
    q=sub(q,"    std::lock_guard<std::mutex> lk(mu);\n    sx = sy = 0;",
          "    sx = sy = 0;\n    const auto currentEpoch=fitEpoch.load(std::memory_order_acquire);")
    q=sub(q,r'''    static LONGLONG anchor=0;
    static unsigned long long epoch=~0ull;
    static Fit anchorFit[2];static double anchorDelay=0.;
    if(anchor!=t_frame||epoch!=fitEpoch){
        anchor=t_frame;epoch=fitEpoch;
        anchorFit[0]=fit[0];anchorFit[1]=fit[1];anchorDelay=delay_ms;
    }''',r'''    static thread_local LONGLONG anchor=0;
    static thread_local unsigned long long epoch=~0ull;
    static thread_local Fit anchorFit[2];static thread_local double anchorDelay=0.,anchorCap=0.;
    if(anchor!=t_frame||epoch!=currentEpoch){
        std::unique_lock<std::mutex> lk(mu,std::try_to_lock);
        if(lk.owns_lock()){
            epoch=fitEpoch.load(std::memory_order_acquire);
            anchor=t_frame;
            anchorFit[0]=fit[0];anchorFit[1]=fit[1];anchorDelay=delay_ms;anchorCap=predictionCap;
        }else{
            // Reuse a previously valid calibration from this session.
            // Never reuse calibration from before a discontinuity/reset.
            if(epoch!=currentEpoch)return false;
            anchor=t_frame;
        }
    }''')
    q=sub(q,"if(allowLead&&predictionCap>0&&view.end-view.begin>=4){",
          "if(allowLead&&anchorCap>0&&view.end-view.begin>=4){")
    q=sub(q,"const auto lead=jf::AdaptiveLead(last,0.,predictionCap);",
          "const auto lead=jf::AdaptiveLead(last,0.,anchorCap);")
    q=sub(q,"    return true;\n}","    if(epoch!=fitEpoch.load(std::memory_order_acquire)){sx=sy=0;return false;}\n    return true;\n}")
    return p+q
edit(root/"jf_mouse.cpp",mouse)
edit(root/"jf_mouse_frames.h",lambda s:sub(s,"inline bool mouseFrames=true;",
    "inline bool mouseFrames=true;\ninline unsigned actualMouseCap=48;"))
def main(s):
    a='    jf::mouseFrames=GetPrivateProfileIntW(L"MouseFrames",L"enabled",1,mouseIni.c_str())!=0;'
    s=sub(s,a,a+'\n    jf::actualMouseCap=std::min<UINT>(128,GetPrivateProfileIntW(L"MouseFrames",L"camera_cap_at_1080",48,mouseIni.c_str()));')
    s=sub(s,"embedded=jf::CameraCorrection(mx,my,bx,by,alpha,float(jf::maxWarpPixels)*float(d.height)/1080.f);",
      "embedded=jf::CameraCorrection(mx,my,bx,by,alpha,float(jf::actualMouseCap)*float(d.height)/1080.f);")
    # Regional motion is already calculated. Refresh only camera constants,
    # with the same frozen calibration and matching real-pair global flow.
    # No extra GPU pass, no modifying a command list already submitted.
    a="                    d.extrapolator.Draw(d.v129SpecList.Get()"
    s=sub(s,a,r'''                    if(mouseApplied){
                        LARGE_INTEGER newestInput{};QueryPerformanceCounter(&newestInput);
                        float freshX=0.f,freshY=0.f;
                        if(MousePredict(latestTime,newestInput.QuadPart,freshX,freshY,false)){
                            const float bx=jfMedianX[color]*float(d.width)/d.sourceWidth;
                            const float by=jfMedianY[color]*float(d.height)/d.sourceHeight;
                            embedded=jf::CameraCorrection(freshX,freshY,bx,by,alpha,float(jf::actualMouseCap)*float(d.height)/1080.f);
                            remaining=jf::RemainingCamera(bx,by,alpha,embedded);
                        }
                    }
'''+a)
    return s
edit(root/"main.cpp",main)
edit(Path("fg/FrameWarp.ini"),lambda s:sub(s,"[MouseFrames]\n","[MouseFrames]\n; Actual input correction cap, independent of disabled LateWarp; 0 uncapped.\ncamera_cap_at_1080=48\n"))
print("Responsive motion-only trial: nonblocking calibration, latest actual counts before draw, no added buffering, no future input prediction.")
