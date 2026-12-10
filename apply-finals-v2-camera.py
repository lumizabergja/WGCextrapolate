from pathlib import Path
root=Path("fg/source")
def one(s,a,b):
    if s.count(a)!=1: raise RuntimeError("V2 camera anchor: "+a[:140]+" count="+str(s.count(a)))
    return s.replace(a,b,1)
def edit(n,f):
    p=root/n;p.write_text(f(p.read_text(encoding="utf-8")),encoding="utf-8")
header=r'''#pragma once
#include <algorithm>
#include <cmath>
namespace jf {
inline constexpr double Pi=3.14159265358979323846;
struct Projection {
    float tx,ty;
    float FX(float width)const{return width/(2.f*tx);}
    float FY(float height)const{return height/(2.f*ty);}
};
inline Projection CameraProjection(double verticalDegrees,double aspect){
    verticalDegrees=std::clamp(verticalDegrees,20.,150.);
    aspect=std::clamp(aspect,.5,4.);
    const float ty=float(std::tan(verticalDegrees*Pi/360.));
    return {float(aspect)*ty,ty};
}
struct CameraHistory{
    double yaw=0,pitch=0;
    void Reset(){yaw=pitch=0;}
    void Advance(double sx,double sy,Projection p,float w,float h){
        if(!std::isfinite(sx)||!std::isfinite(sy)||w<=0||h<=0)return;
        // Gains are calibrated in captured/display pixel units per count.
        // Linear angular conversion accumulates counts additively, rather
        // than applying a different arctan for each packet or frame.
        yaw=std::remainder(yaw-sx/p.FX(w),2*Pi);
        pitch=std::clamp(pitch-sy/p.FY(h),-89.*Pi/180.,89.*Pi/180.);
    }
};
inline float cameraVertical=73.74f,cameraAspect=4.f/3.f;
}
'''
(root/"jf_camera_history.h").write_text(header,encoding="utf-8")

# Integrate the same calibrated raw input ring only over elapsed capture
# intervals. No predicted reports are inserted into the capture history.
# Calibration lag changes cannot rewind the consumed input timestamp.
def mouse(s):
    s=one(s,'#include "jf_prediction.h"','#include "jf_prediction.h"\n#include "jf_camera_history.h"')
    s+=r'''
bool MouseCapturePose(LONGLONG capture,float width,float height,float tx,float ty,float& yaw,float& pitch){
    std::lock_guard<std::mutex> lk(mu);
    static jf::CameraHistory pose;
    static LONGLONG consumed=0,lastCapture=0;
    static unsigned long long epoch=~0ull;
    yaw=pitch=0.f;
    if(epoch!=fitEpoch){epoch=fitEpoch;pose.Reset();consumed=lastCapture=0;}
    if(!fit[0].ok&&!fit[1].ok)return false;
    const LONGLONG delayed=capture-LONGLONG(delay_ms*QpcFreq()/1000.);
    if(!lastCapture||capture<lastCapture||capture-lastCapture>QpcFreq()*.25){
        consumed=delayed;lastCapture=capture;
        yaw=float(pose.yaw);pitch=float(pose.pitch);return true;
    }
    if(capture>lastCapture&&delayed>consumed){
        double c[2][2];Sum(consumed,delayed,c);
        double sx=0,sy=0;
        for(int k=0;k<2;++k)if(fit[k].ok){sx+=fit[k].gx*c[k][0];sy+=fit[k].gy*c[k][1];}
        pose.Advance(sx,sy,{tx,ty},width,height);
        consumed=delayed;
    }
    lastCapture=capture;
    yaw=float(pose.yaw);pitch=float(pose.pitch);return true;
}
'''
    return s
edit("jf_mouse.cpp",mouse)
edit("jf_mouse.h",lambda s:s+"\nbool MouseCapturePose(LONGLONG capture,float width,float height,float tx,float ty,float& yaw,float& pitch);\n")

def main(s):
    s=one(s,'#include "jf_warp_bound.h"','#include "jf_warp_bound.h"\n#include "jf_camera_history.h"')
    s=one(s,"    jf::LoadRects(mouseIni);",'''    jf::LoadRects(mouseIni);
    jf::cameraVertical=.01f*float(std::clamp<UINT>(GetPrivateProfileIntW(L"LateWarp",L"camera_vertical_fov_x100",7374,mouseIni.c_str()),2000u,15000u));
    const UINT aspectX=std::clamp<UINT>(GetPrivateProfileIntW(L"LateWarp",L"camera_aspect_x",4,mouseIni.c_str()),1u,32u);
    const UINT aspectY=std::clamp<UINT>(GetPrivateProfileIntW(L"LateWarp",L"camera_aspect_y",3,mouseIni.c_str()),1u,32u);
    jf::cameraAspect=float(aspectX)/float(aspectY);''')
    s=one(s,"const float focal=float(d.height)*.5f/tanf(60.f*.00872664626f);\n                    const float ty=tanf(60.f*.00872664626f),tx=ty*float(d.width)/d.height;",
'''const auto projection=jf::CameraProjection(jf::cameraVertical,jf::cameraAspect);
                    const float tx=projection.tx,ty=projection.ty;
                    const float focalX=projection.FX(float(d.width)),focalY=projection.FY(float(d.height));
                    float captureYaw=0.f,capturePitch=0.f;
                    if(real)MouseCapturePose(latestTime,float(d.width),float(d.height),tx,ty,captureYaw,capturePitch);''')
    s=one(s,"doWarp?atanf(-sx/focal):0.f,doWarp?atanf(-sy/focal):0.f,",
        "doWarp?-sx/focalX:0.f,doWarp?-sy/focalY:0.f,")
    s=one(s,"real?0.f:jfCacheResidualX,real?0.f:jfCacheResidualY,real?0.f:v130CacheAlpha);",
        "captureYaw,capturePitch,0.f,real?latestTime:0,cap);")
    return s
edit("main.cpp",main)

# At actual evaluation, sample the same anchor's frozen calibration again
# after geometry and mask dispatches have been recorded. No CPU/GPU wait.
# First coarse gate remains; new movement after a zero-delta gate may
# only be applied on the next real capture, not a cached/synthetic frame.
def compositor(s):
    s=one(s,'#include "jf_finals_geometry.h"','#include "jf_finals_geometry.h"\n#include "jf_mouse.h"\n#include "jf_warp_bound.h"')
    s=one(s,"float anchorX=0.f,float anchorY=0.f,float alpha=0.f){",
        "float anchorX=0.f,float anchorY=0.f,float alpha=0.f,LONGLONG captureTime=0,float warpCap=0.f){")
    s=one(s,"native_.Evaluate(l,ngxColor,mask,p.dx,p.dy,p.tanX,p.tanY,0.f,0.f);",
'''// Final CPU-side mouse latch immediately before recording native NGX.
            // The previously selected real color and protection stay pinned.
            LARGE_INTEGER finalInput{};QueryPerformanceCounter(&finalInput);
            float lateX=0.f,lateY=0.f;
            if(captureTime>0&&MousePredict(captureTime,finalInput.QuadPart,lateX,lateY)){
                if(jf::BoundWarp(lateX,lateY,float(h_),warpCap)){
                    p.dx=-2.f*lateX*p.tanX/float(w_);
                    p.dy=-2.f*lateY*p.tanY/float(h_);
                }else p.dx=p.dy=0.f;
            }
            native_.Evaluate(l,ngxColor,mask,p.dx,p.dy,p.tanX,p.tanY,anchorX,anchorY);''')
    return s
edit("v130_protected_warp.h",compositor)
def native(s):
    s=one(s,"#include \"jf_finals_pose.h\"","#include \"jf_finals_pose.h\"\n#include \"jf_camera_history.h\"")
    s=one(s,"jf::FinalsPose(source_,target_,anchorYaw,anchorPitch,yaw,pitch);",
        "jf::FinalsView(source_,anchorYaw,anchorPitch);jf::FinalsView(target_,anchorYaw+yaw,std::clamp(anchorPitch+pitch,float(-89.*jf::Pi/180.),float(89.*jf::Pi/180.)));")
    return s
edit("justflow-native-latewarp.h",native)
p=Path("fg/FrameWarp.ini")
s=p.read_text(encoding="utf-8")
p.write_text(one(s,"max_warp_pixels_at_1080=0","""max_warp_pixels_at_1080=0
; Default unscoped CS2 4:3 projection. Set actual camera aspect, not stretched display aspect.
; Vertical FOV in hundredths of a degree. Scoped views need a different value.
camera_vertical_fov_x100=7374
camera_aspect_x=4
camera_aspect_y=3"""),encoding="utf-8")
Path("fg/tests/jf_camera_history.cpp").write_text(r'''#include "../source/jf_camera_history.h"
#include <cassert>
#include <cmath>
int main(){
 const auto p=jf::CameraProjection(73.7397953,4./3.);
 assert(std::abs(p.tx-1.f)<1e-5f);
 assert(std::abs(p.ty-.75f)<1e-5f);
 assert(std::abs(p.FX(1920)-960)<.01f);
 assert(std::abs(p.FY(1080)-720)<.01f);
 jf::CameraHistory a,b;
 a.Advance(96,72,p,1920,1080);
 for(int i=0;i<10;++i)b.Advance(9.6,7.2,p,1920,1080);
 assert(std::abs(a.yaw-b.yaw)<1e-7);
 assert(std::abs(a.pitch-b.pitch)<1e-7);
 a.Advance(-96,-72,p,1920,1080);
 assert(std::abs(a.yaw)<1e-7&&std::abs(a.pitch)<1e-7);
 a.Advance(1e9,1e9,p,1920,1080);
 assert(std::abs(a.yaw)<=jf::Pi&&std::abs(a.pitch)<=89.*jf::Pi/180.);
 a.Reset();assert(a.yaw==0&&a.pitch==0);
}
''',encoding="utf-8")
print("V2 configurable camera projection, continuous calibrated raw capture orientation, late NGX input latch. Real-only warp, native protection and original FG retained.")
