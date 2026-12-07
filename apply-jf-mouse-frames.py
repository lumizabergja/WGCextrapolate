from pathlib import Path
root=Path("fg/source")
assets=Path("fg/justflow-original")
def sub(s,a,b):
    assert s.count(a)==1,"mouse-responsive anchor mismatch: "+a[:160]
    return s.replace(a,b,1)
def edit(n,f):
    p=root/n;p.write_text(f(p.read_text(encoding="utf-8")),encoding="utf-8")

# The optical flow is backward (source minus destination) and MousePredict
# reports forward screen displacement. Replace only the global camera
# component, preserving local optical flow and existing static protection.
(root/"jf_mouse_frames.h").write_text(r'''#pragma once
#include <algorithm>
#include <cmath>
namespace jf {
inline bool mouseFrames=true;
struct MouseCorrection {float x=0,y=0;};
// All parameters are OUTPUT pixels. The correction is forward displacement
// to subtract from the original backward-flow sampling coordinates.
inline MouseCorrection CameraCorrection(float sx,float sy,float backwardX,float backwardY,float alpha,float cap){
    if(!std::isfinite(sx)||!std::isfinite(sy)||!std::isfinite(backwardX)||
       !std::isfinite(backwardY)||!std::isfinite(alpha)||!std::isfinite(cap)||alpha<0||cap<0)return {};
    MouseCorrection c{sx+alpha*backwardX,sy+alpha*backwardY};
    const float n=std::hypot(c.x,c.y);
    if(!std::isfinite(n)||n<.0001f)return {};
    if(cap>0&&n>cap){c.x*=cap/n;c.y*=cap/n;}
    return c;
}
inline MouseCorrection RemainingCamera(float backwardX,float backwardY,float alpha,MouseCorrection embedded){
    return {alpha*backwardX-embedded.x,alpha*backwardY-embedded.y};
}
}
''',encoding="utf-8")

# Existing mouse model, no injected input. Direct FG uses only actual
# observed counts. The existing LateWarp can still add its bounded lead.
edit("jf_mouse.h",lambda s:sub(s,"bool MousePredict(LONGLONG t_frame, LONGLONG t_now, float& sx, float& sy);",
  "bool MousePredict(LONGLONG t_frame, LONGLONG t_now, float& sx, float& sy,bool allowLead=true);"))
def mouse(s):
    s=sub(s,"bool MousePredict(LONGLONG t_frame, LONGLONG t_now, float& sx, float& sy)",
      "bool MousePredict(LONGLONG t_frame, LONGLONG t_now, float& sx, float& sy,bool allowLead)")
    s=sub(s,"    for (int k = 0; k < 2; ++k) if (anchorFit[k].ok) {",
      """    if(!allowLead){
        // An uncalibrated button state cannot safely drive the camera.
        for(int k=0;k<2;++k)if(!anchorFit[k].ok&&(c[k][0]!=0||c[k][1]!=0))return false;
    }
    for (int k = 0; k < 2; ++k) if (anchorFit[k].ok) {""")
    s=sub(s,"if(predictionCap>0&&view.end-view.begin>=4){",
      "if(allowLead&&predictionCap>0&&view.end-view.begin>=4){")
    return s
edit("jf_mouse.cpp",mouse)

# Add two root constants only; no new image, dispatch or descriptor.
# Cached weights still refer to the original real-pair evidence.
# With zero correction the original shader is unchanged.
def shader(s):
    s=sub(s,"uint priorHudValid; };","uint priorHudValid; float2 mouseDelta; };")
    if "Texture2D<float> previousHud : register(t6);" not in s:
        s=sub(s,"Texture2D<float> cachedWeight : register(t5);","Texture2D<float> cachedWeight : register(t5);\nTexture2D<float> previousHud : register(t6);")
    s=sub(s,"    const float2 suv = uv + duv * t;",
      """    float2 suv = uv + duv * t;
    [branch] if(any(mouseDelta!=0)){
        const float2 candidate=suv-mouseDelta/outputSize;
        // Missing border content is not invented. Keep the old FG sample
        // when the new camera position would leave the available image.
        const float2 low=.5/float2(w,h);
        if(all(candidate>=low)&&all(candidate<=1-low)){
            bool safe=true;
            if(reuseWeights!=0){
                const int2 limit=int2(w-1,h-1);
                const int2 a=int2(floor(candidate*float2(w,h)-.5));
                float hold=0;
                [unroll] for(int y=0;y<2;++y)
                    [unroll] for(int x=0;x<2;++x)
                        hold=max(hold,previousHud.Load(int3(clamp(a+int2(x,y),int2(0,0),limit),0)));
                safe=hold<.65;
            }
            if(safe)suv=candidate;
        }
    }""")
    return s
for name in ["warp-native-center.hlsl","warp-direct-cached.hlsl"]:
    p=assets/name;p.write_text(shader(p.read_text(encoding="utf-8")),encoding="utf-8")
def extrap(s):
    s=sub(s,"params[1].Constants.Num32BitValues=14;","params[1].Constants.Num32BitValues=16;")
    s=sub(s,"dev->CreateShaderResourceView(mode?nullptr:hud_[1-c].Get(),&sd,hnd);","dev->CreateShaderResourceView(mode?hud_[c].Get():hud_[1-c].Get(),&sd,hnd);")
    for delim in ["JFCOMPUTE","JFDIRECT"]:
        a=s.index('R"'+delim+'(')+len('R"'+delim+'(');b=s.index(')'+delim+'";',a)
        s=s[:a]+shader(s[a:b])+s[b:]
    s=sub(s,"bool reuseWeights=false,bool priorHudValid=false) {","bool reuseWeights=false,bool priorHudValid=false,float mouseX=0.f,float mouseY=0.f) {")
    s=sub(s,"UINT reuseWeights,priorHudValid;};","UINT reuseWeights,priorHudValid;float mouseX,mouseY;};")
    s=sub(s,"static_assert(sizeof(Constants)==56);","static_assert(sizeof(Constants)==64);")
    s=sub(s,"reuseWeights?1u:0u,priorHudValid?1u:0u};","reuseWeights?1u:0u,priorHudValid?1u:0u,mouseX,mouseY};")
    s=sub(s,"list->SetGraphicsRoot32BitConstants(1,14,&args,0);","list->SetGraphicsRoot32BitConstants(1,16,&args,0);")
    s=sub(s,"list->SetComputeRoot32BitConstants(1,14,&args,0);","list->SetComputeRoot32BitConstants(1,16,&args,0);")
    return s
edit("v117_extrapolation.h",extrap)

def main(s):
    s='#include "jf_mouse_frames.h"\n'+s
    s=sub(s,"    jf::LoadRects(mouseIni);",
      """    jf::LoadRects(mouseIni);
    jf::mouseFrames=GetPrivateProfileIntW(L"MouseFrames",L"enabled",1,mouseIni.c_str())!=0;""")
    s=sub(s,"if(v130WarpEnabled_){MouseStart();}","if(v130WarpEnabled_||jf::mouseFrames){MouseStart();}")
    s=sub(s,"gDLSS.CompactFlowResource(0),gDLSS.CompactFlowWidth(),gDLSS.CompactFlowHeight(),v130WarpEnabled_);",
      "gDLSS.CompactFlowResource(0),gDLSS.CompactFlowWidth(),gDLSS.CompactFlowHeight(),v130WarpEnabled_||jf::mouseFrames);")
    s=sub(s,"                if(!v130WarpEnabled_)return;\n                for(UINT i=0;i<2;++i){",
      "                if(!v130WarpEnabled_&&!jf::mouseFrames)return;\n                for(UINT i=0;i<2;++i){")
    s=sub(s,"float jfCacheResidualX=0.f,jfCacheResidualY=0.f;",
      """float jfCacheResidualX=0.f,jfCacheResidualY=0.f;
            jf::MouseCorrection specRemaining{};
            bool specMouseApplied=false;""")
    # Discontinuities reset the mouse-only calibration even when native
    # LateWarp is off. Do not touch uninitialized NGX objects.
    s=sub(s,"if(v130WarpEnabled_){d.v130Warp.ResetHistory();v130Anchor=v130Previous=0;",
      "if(v130WarpEnabled_||jf::mouseFrames){if(v130WarpEnabled_)d.v130Warp.ResetHistory();v130Anchor=v130Previous=0;")
    # Sample immediately before recording the native prediction. Do not
    # use an older flow generation to subtract global camera motion.
    s=sub(s,"                    d.extrapolator.Draw(d.v129SpecList.Get()",
      """                    jf::MouseCorrection embedded{},remaining{};
                    bool mouseApplied=false;
                    if(jf::mouseFrames&&jfValid[color]&&jfObserved[color]==motionReady[color]&&
                       jfT0[color]==previousTime&&jfT1[color]==latestTime&&latestTime>0){
                        LARGE_INTEGER mouseNow{};QueryPerformanceCounter(&mouseNow);
                        float mx=0.f,my=0.f;
                        if(MousePredict(latestTime,mouseNow.QuadPart,mx,my,false)){
                            const float bx=jfMedianX[color]*float(d.width)/d.sourceWidth;
                            const float by=jfMedianY[color]*float(d.height)/d.sourceHeight;
                            embedded=jf::CameraCorrection(mx,my,bx,by,alpha,float(jf::maxWarpPixels)*float(d.height)/1080.f);
                            remaining=jf::RemainingCamera(bx,by,alpha,embedded);
                            mouseApplied=true;
                        }
                    }
                    d.extrapolator.Draw(d.v129SpecList.Get()""")
    s=sub(s,"previousTime>0&&jfHudTime[1-color]==previousTime);",
      "previousTime>0&&jfHudTime[1-color]==previousTime,embedded.x,embedded.y);")
    # Metadata belongs to the actually submitted spec, not a cancelled
    # recording. Real frame admission invalidates specSequence as before.
    s=sub(s,"                        specDone=++d.v129SpecSerial;",
      """                        specRemaining=remaining;specMouseApplied=mouseApplied;
                        specDone=++d.v129SpecSerial;""")
    s=sub(s,"if(jfFlow>=0&&jfT1[jfFlow]==latestTime){\n                            jfCacheResidualX=",
      """if(specMouseApplied){
                            // Subtract precisely the camera correction that
                            // was embedded in this submitted prediction.
                            jfCacheResidualX=specRemaining.x;jfCacheResidualY=specRemaining.y;
                        }else if(jfFlow>=0&&jfT1[jfFlow]==latestTime){
                            jfCacheResidualX=""")
    # No new processing on real frames. Existing LateWarp then sees only
    # the residual for the cached synthetic image, not the whole correction.
    return s
edit("main.cpp",main)

p=Path("fg/FrameWarp.ini")
s=p.read_text(encoding="utf-8")
s+="\n[MouseFrames]\n; Actual read-only mouse counts correct predicted frames, independent of LateWarp.\n; 0 restores the original optical-flow-only predictor.\nenabled=1\n"
p.write_text(s,encoding="utf-8")

Path("fg/tests/jf_mouse_frames.cpp").write_text(r'''#include "../source/jf_mouse_frames.h"
#include <cassert>
#include <limits>
int main(){
 using namespace jf;
 auto c=CameraCorrection(5,0,-10,0,.5f,24);assert(c.x==0&&c.y==0);
 c=CameraCorrection(-5,0,-10,0,.5f,24);assert(c.x==-10);
 auto r=RemainingCamera(-10,0,.5f,c);assert(r.x==5);
 // Same mouse sample at LateWarp: no duplicate global displacement.
 assert(-5+r.x==0);
 c=CameraCorrection(0,0,-10,0,.5f,24);assert(c.x==-5);
 r=RemainingCamera(-10,0,.5f,c);assert(r.x==0);
 c=CameraCorrection(100,0,-10,0,.5f,24);assert(c.x==24);
 r=RemainingCamera(-10,0,.5f,c);assert(r.x==-29);
 c=CameraCorrection(100,0,-10,0,.5f,0);assert(c.x==95);
 c=CameraCorrection(std::numeric_limits<float>::infinity(),0,0,0,.5f,24);assert(c.x==0);
}
''',encoding="utf-8")
print("Mouse-responsive native FG: calibrated real mouse counts replace global camera estimate; cached exact residual for optional LateWarp; no extra render pass.")
