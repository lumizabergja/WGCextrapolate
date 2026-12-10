from pathlib import Path
root=Path("fg/source")
def one(s,a,b):
    if s.count(a)!=1: raise RuntimeError("V4 camera anchor: "+a[:150]+" count="+str(s.count(a)))
    return s.replace(a,b,1)
def edit(n,f):
    p=root/n;p.write_text(f(p.read_text(encoding="utf-8")),encoding="utf-8")

# Camera displacement is estimated from mouse counts over the captured
# real pair, independent of the median object/image displacement.
# Preserve the original full optical-flow prediction and mask classifier.
def header(s):
    return one(s,"inline float cameraVertical=73.74f,cameraAspect=4.f/3.f;",r'''struct CameraShift {float x=0,y=0;};
inline CameraShift EmbeddedCamera(float alpha,float medianX,float medianY,
                                  bool calibrated,float mouseX,float mouseY){
    // Backward optical flow convention; raw fit describes forward color motion.
    // Reject nonsensical or grossly contradictory fits rather than introduce
    // a large correction that is absent from the generated picture.
    const CameraShift fallback{alpha*medianX,alpha*medianY};
    if(!calibrated||!std::isfinite(mouseX)||!std::isfinite(mouseY))return fallback;
    const float disagreement=std::hypot(mouseX+medianX,mouseY+medianY);
    const float limit=std::max(12.f,2.f*std::hypot(medianX,medianY));
    if(disagreement>limit)return fallback;
    return {-alpha*mouseX,-alpha*mouseY};
}
inline float cameraVertical=73.74f,cameraAspect=4.f/3.f;''')
edit("jf_camera_history.h",header)
def mouse(s):
    return s+r'''
// The calibration predicts output-pixel displacement, without predictive
// lead. The interval is the same delayed pair used during model fitting.
bool MousePairMotion(LONGLONG t0,LONGLONG t1,float& sx,float& sy){
    std::lock_guard<std::mutex> lk(mu);
    sx=sy=0;
    if(t0<=0||t1<=t0||t1-t0>QpcFreq()*.25||(!fit[0].ok&&!fit[1].ok))return false;
    const auto view=ring.Snapshot();
    if(view.begin==view.end)return false;
    const auto lag=LONGLONG(delay_ms*QpcFreq()/1000.);
    const auto a=t0-lag,b=t1-lag;
    Sample oldest{};
    if(!ring.Read(view.begin,oldest)||a<oldest.t)return false;
    double c[2][2];if(!Sum(a,b,c,view))return false;
    for(int k=0;k<2;++k){
        if(!fit[k].ok&&(c[k][0]!=0||c[k][1]!=0))return false;
        if(fit[k].ok){sx+=float(fit[k].gx*c[k][0]);sy+=float(fit[k].gy*c[k][1]);}
    }
    return std::isfinite(sx)&&std::isfinite(sy);
}
'''
edit("jf_mouse.cpp",mouse)
edit("jf_mouse.h",lambda s:s+"\nbool MousePairMotion(LONGLONG t0,LONGLONG t1,float& sx,float& sy);\n")

def main(s):
    s=one(s,"jfCacheResidualX=v130CacheAlpha*jfMedianX[jfFlow]*float(d.width)/d.sourceWidth;\n                            jfCacheResidualY=v130CacheAlpha*jfMedianY[jfFlow]*float(d.height)/d.sourceHeight;",
'''float cameraX=0.f,cameraY=0.f;
                            const bool cameraValid=MousePairMotion(jfT0[jfFlow],jfT1[jfFlow],cameraX,cameraY);
                            const auto embedded=jf::EmbeddedCamera(v130CacheAlpha,
                                jfMedianX[jfFlow]*float(d.width)/d.sourceWidth,
                                jfMedianY[jfFlow]*float(d.height)/d.sourceHeight,
                                cameraValid,cameraX,cameraY);
                            jfCacheResidualX=embedded.x;jfCacheResidualY=embedded.y;''')
    s=one(s,"const bool doWarp=presentation.ShouldWarp(real) && learned && jfFlow>=0 && jf::BoundWarp(sx,sy,float(d.height),cap);",
'''// Eligibility depends on coherent context, not on whether a
                    // mouse report happened before this early scheduler check.
                    const bool allowWarp=presentation.ShouldWarp(real)&&learned&&jfFlow>=0;
                    const bool doWarp=allowWarp&&jf::BoundWarp(sx,sy,float(d.height),cap);''')
    s=one(s,"latestTime,cap,real?0.f:jfCacheResidualX,real?0.f:jfCacheResidualY);",
        "latestTime,cap,real?0.f:jfCacheResidualX,real?0.f:jfCacheResidualY,allowWarp);")
    # Since final latching can trigger a warp even if doWarp was initially
    # false, protect the input flow's GPU lifetime on the actual submit result.
    s=one(s,"if(doWarp && jfFlow>=0)historyReadDone[jfFlow]=warpDone;",
        "if(evaluatedWarp && jfFlow>=0)historyReadDone[jfFlow]=warpDone;")
    return s
edit("main.cpp",main)

def compositor(s):
    s=one(s,"float warpCap=0.f,float embeddedX=0.f,float embeddedY=0.f){",
        "float warpCap=0.f,float embeddedX=0.f,float embeddedY=0.f,bool allowWarp=false){")
    s=one(s,"const bool evaluate = fresh && (p.dx!=0.f || p.dy!=0.f);",
        "const bool evaluate = fresh && allowWarp;")
    s=one(s,"const bool measure=costReadback_!=nullptr&&fresh&&(p.dx!=0.f||p.dy!=0.f);",
        "const bool measure=costReadback_!=nullptr&&fresh&&allowWarp;")
    s=one(s,"native_.Evaluate(l,ngxColor,mask,p.dx,p.dy,p.tanX,p.tanY,anchorX,anchorY);",
        "native_.Evaluate(l,ngxColor,mask,p.dx,p.dy,p.tanX,p.tanY,anchorX,anchorY,real);")
    s=one(s,"void ResetHistory(){haveCache_=haveReal_=cacheIsReal_=false;worldReady_=false;",
        "void ResetHistory(){haveCache_=haveReal_=cacheIsReal_=false;worldReady_=false;native_.ResetCameraHistory();")
    return s
edit("v130_protected_warp.h",compositor)

# Keep previous registered real camera/projection separate from the current
# source and late target. Synthetic registration never promotes its pose
# into the real camera history. Clear only on session/history reset.
def native(s):
    s=one(s,"float proj_[16]{},source_[16]{},target_[16]{};",
          "float proj_[16]{},source_[16]{},target_[16]{},previousReal_[16]{},previousProj_[16]{};bool previousRealValid_=false;")
    s=one(s,"    void Invalidate(){registered_=false;registeredColor_=registeredMask_=nullptr;}",
          "    void Invalidate(){registered_=false;registeredColor_=registeredMask_=nullptr;}\n    void ResetCameraHistory(){previousRealValid_=false;Invalidate();}")
    s=one(s,"float anchorYaw=0.f,float anchorPitch=0.f){",
          "float anchorYaw=0.f,float anchorPitch=0.f,bool realCapture=true){")
    s=one(s,'p->Set("Latewarp.PrevRenderedWorldToViewMatrix",static_cast<void*>(source_));p->Set("Latewarp.PrevRenderedViewToClipMatrix",static_cast<void*>(proj_));',
          '''p->Set("Latewarp.PrevRenderedWorldToViewMatrix",static_cast<void*>(previousRealValid_?previousReal_:source_));
        p->Set("Latewarp.PrevRenderedViewToClipMatrix",static_cast<void*>(previousRealValid_?previousProj_:proj_));''')
    s=one(s,"eval(0);Uav(l,output_.Get());",
          """eval(0);Uav(l,output_.Get());
        if(realCapture){
            memcpy(previousReal_,source_,sizeof(source_));
            memcpy(previousProj_,proj_,sizeof(proj_));
            previousRealValid_=true;
        }""")
    return s
edit("justflow-native-latewarp.h",native)
p=Path("fg/tests/jf_camera_history.cpp")
s=p.read_text(encoding="utf-8")
s=one(s," a.Reset();assert(a.yaw==0&&a.pitch==0);",''' auto mouseOnly=jf::EmbeddedCamera(.5f,30.f,8.f,true,-20.f,-4.f);
 assert(mouseOnly.x==10.f&&mouseOnly.y==2.f);
 auto stationary=jf::EmbeddedCamera(.5f,12.f,0.f,true,0.f,0.f);
 assert(stationary.x==0.f&&stationary.y==0.f);
 auto fallback=jf::EmbeddedCamera(.5f,30.f,8.f,false,0.f,0.f);
 assert(fallback.x==15.f&&fallback.y==4.f);
 auto reject=jf::EmbeddedCamera(.5f,30.f,8.f,true,1000.f,0.f);
 assert(reject.x==fallback.x&&reject.y==fallback.y);
 a.Reset();assert(a.yaw==0&&a.pitch==0);''')
p.write_text(s,encoding="utf-8")
print("V4 calibrated pairwise camera estimate, independent real camera history, zero-motion eligible evaluation, final GPU flow lifetime guard; original FG and protection retained.")
