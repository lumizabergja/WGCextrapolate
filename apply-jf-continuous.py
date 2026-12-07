from pathlib import Path
root=Path("fg/source")
assets=Path("fg/justflow-original")
def sub(s,a,b):
    assert s.count(a)==1,"continuous prediction anchor mismatch: "+a[:160]
    return s.replace(a,b,1)
def edit(n,f):
    p=root/n;p.write_text(f(p.read_text(encoding="utf-8")),encoding="utf-8")

# Synthetic-trained nonlinear recurrent velocity readout, 4x3 regions.
# No actual CS2 gameplay/action training; no imagined game-state changes.
# A 100 ms bounded local-motion horizon prevents uncontrolled long-term
# drift. The last real RGB image is always the reconstruction source.
(root/"jf_continuous.h").write_text(r'''#pragma once
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
namespace jf {
inline bool continuousFrames=true;
inline constexpr unsigned ContinuousLimit=0x7fffffffu;
inline constexpr float LocalHorizonMs=100.f;
inline float ContinuousAlpha(double elapsedMs,double pairMs){
    if(!std::isfinite(elapsedMs)||!std::isfinite(pairMs)||pairMs<=0)return 0;
    return float(std::clamp(elapsedMs,0.,50.)/pairMs);
}
struct AxisState {
    float velocity{},acceleration{},hidden{},displacement{};
    void Step(float action,float fraction){
        const float v=velocity,a=acceleration,h=hidden;
        const float u=std::clamp(action,-.6f,.6f);
        // Ridge-fitted nonlinear readout, trained on 38,400 synthetic
        // velocity/action transitions; recurrent hidden and acceleration.
        float prediction=1.07845172f*v+.29677422f*a+.26038063f*u+.03728278f*h
                         -.20118598f*std::tanh(v)-.00931701f*std::tanh(a+u);
        prediction=std::clamp(prediction,-1.5f,1.5f);
        const float next=v+(prediction-v)*fraction;
        displacement=std::clamp(displacement+8.f*.5f*(v+next)*fraction,-48.f,48.f);
        acceleration=std::clamp(a+(.3f*(next-v)-.3f*a)*fraction,-.75f,.75f);
        hidden+=.35f*(next-hidden)*fraction;velocity=next;
    }
};
class RegionalMotion {
    struct Tile {AxisState x,y;float bx{},by{},gain{};};
    std::array<Tile,12> tiles_{};
    long long anchor_{},start_{};
    double pairMs_{},ageMs_{};
    float lastMouseX_{},lastMouseY_{};
    bool mouseKnown_{};
public:
    void Clear(){*this=RegionalMotion{};}
    bool Matches(long long a,long long b)const{return anchor_==b&&start_==a&&b>a;}
    void Observe(long long a,long long b,long long frequency,const float* grid,
                 float medianX,float medianY,float scaleX,float scaleY){
        if(!grid||frequency<=0||b<=a||b<=anchor_)return;
        const double ms=1000.*double(b-a)/double(frequency);
        if(ms<.5||ms>100.){Clear();return;}
        const bool contiguous=anchor_==a;
        const auto old=tiles_;
        for(unsigned ty=0;ty<3;++ty)for(unsigned tx=0;tx<4;++tx){
            const unsigned i=ty*4+tx;
            float xs[48]{},ys[48]{};
            unsigned n=0;
            for(unsigned y=ty*6;y<(ty+1)*6;++y)for(unsigned x=tx*8;x<(tx+1)*8;++x){
                const float vx=grid[2*(y*32+x)],vy=grid[2*(y*32+x)+1];
                if(std::isfinite(vx)&&std::isfinite(vy)){xs[n]=vx;ys[n]=vy;++n;}
            }
            Tile t{};
            if(n>=24){
                std::nth_element(xs,xs+n/2,xs+n);std::nth_element(ys,ys+n/2,ys+n);
                const float localX=xs[n/2],localY=ys[n/2];
                t.bx=std::clamp((localX-medianX)*scaleX,-48.f,48.f);
                t.by=std::clamp((localY-medianY)*scaleY,-48.f,48.f);
                const float norm=float(3.125/(8.*ms));
                t.x.velocity=std::clamp(t.bx*norm,-1.f,1.f);
                t.y.velocity=std::clamp(t.by*norm,-1.f,1.f);
                // Use adjacent observed pair velocities, not a hallucinated
                // previous image. Keep the old actual pair's initial speed.
                if(contiguous&&pairMs_>0){
                    const float oldNorm=float(3.125/(8.*pairMs_));
                    t.x.acceleration=std::clamp((t.x.velocity-old[i].bx*oldNorm)*.5f,-.3f,.3f);
                    t.y.acceleration=std::clamp((t.y.velocity-old[i].by*oldNorm)*.5f,-.3f,.3f);
                }
                const float gg=medianX*medianX+medianY*medianY;
                // Estimate relative local response only when observed
                // camera motion is substantial. Foreground deviations
                // contribute at most +/- 20% of the global mouse action.
                if(gg>4.f)t.gain=std::clamp((localX*medianX+localY*medianY)/gg-1.f,-.20f,.20f);
            }
            tiles_[i]=t;
        }
        start_=a;anchor_=b;pairMs_=ms;ageMs_=0;mouseKnown_=false;lastMouseX_=lastMouseY_=0;
    }
    std::array<float,24> Predict(double elapsedMs,float alpha,bool known,float mx,float my){
        std::array<float,24> out{};
        if(anchor_<=0||!std::isfinite(elapsedMs)||!std::isfinite(alpha))return out;
        const double end=std::clamp(elapsedMs,ageMs_,double(LocalHorizonMs));
        const double span=end-ageMs_;
        const float dx=known&&mouseKnown_?mx-lastMouseX_:0.f;
        const float dy=known&&mouseKnown_?my-lastMouseY_:0.f;
        if(known){lastMouseX_=mx;lastMouseY_=my;mouseKnown_=true;}
        else mouseKnown_=false;
        // Recurrent state advances in <=3.125 ms substeps; bounded
        // catch-up after missed refreshes, no per-frame allocations.
        if(span>0){
            const unsigned steps=std::max(1u,unsigned(std::ceil(span/3.125)));
            const float fraction=float(span/(steps*3.125));
            for(unsigned j=0;j<steps;++j)for(auto& t:tiles_){
                t.x.Step(-dx*t.gain/(8.f*steps),fraction);
                t.y.Step(-dy*t.gain/(8.f*steps),fraction);
            }
            ageMs_=end;
        }
        for(unsigned i=0;i<12;++i){
            const auto& t=tiles_[i];
            // Replace the coarse local component of existing dense flow,
            // retaining fine per-pixel optical flow and HUD protection.
            out[2*i]=std::clamp(t.x.displacement-alpha*t.bx,-24.f,24.f);
            out[2*i+1]=std::clamp(t.y.displacement-alpha*t.by,-24.f,24.f);
        }
        return out;
    }
};
}
''',encoding="utf-8")

# Keep one final reconstruction from the latest real RGB anchor.
# Regional motion modifies sampling before reconstruction, not the
# already generated image. No additional GPU texture, dispatch or copy.
def shader(s):
    s=sub(s,"float2 mouseDelta; };",
      "float2 mouseDelta; float regionEnabled; float3 regionPadding; float4 regionField[6]; };")
    a=s.index("    float2 suv = uv + duv * t;")
    s=s[:a]+r'''    float2 regional=0;
    [branch] if(regionEnabled>.5){
        const float2 q=clamp(uv*float2(4,3)-.5,float2(0,0),float2(3,2));
        const int2 lo=int2(floor(q)),hi=min(lo+1,int2(3,2));
        const float2 f=frac(q);
        const float4 row0a=regionField[lo.y*2+lo.x/2],row0b=regionField[lo.y*2+hi.x/2];
        const float4 row1a=regionField[hi.y*2+lo.x/2],row1b=regionField[hi.y*2+hi.x/2];
        const float2 a0=(lo.x&1)?row0a.zw:row0a.xy,b0=(hi.x&1)?row0b.zw:row0b.xy;
        const float2 a1=(lo.x&1)?row1a.zw:row1a.xy,b1=(hi.x&1)?row1b.zw:row1b.xy;
        regional=lerp(lerp(a0,b0,f.x),lerp(a1,b1,f.x),f.y);
    }
'''+s[a:]
    s=sub(s,"if(any(mouseDelta!=0)){","if(any(mouseDelta!=0)||regionEnabled>.5){")
    s=sub(s,"const float2 candidate=suv-mouseDelta/outputSize;",
      "const float2 candidate=suv+(regional-mouseDelta)/outputSize;")
    return s
for n in ["warp-native-center.hlsl","warp-direct-cached.hlsl"]:
    p=assets/n;p.write_text(shader(p.read_text(encoding="utf-8")),encoding="utf-8")
def extrap(s):
    s=sub(s,"params[1].Constants.Num32BitValues=16;","params[1].Constants.Num32BitValues=44;")
    for delim in ["JFCOMPUTE","JFDIRECT"]:
        a=s.index('R"'+delim+'(')+len('R"'+delim+'(');b=s.index(')'+delim+'";',a)
        s=s[:a]+shader(s[a:b])+s[b:]
    s=sub(s,"float mouseX=0.f,float mouseY=0.f) {",
      "float mouseX=0.f,float mouseY=0.f,const float* regional=nullptr) {")
    s=sub(s,"float mouseX,mouseY;};","float mouseX,mouseY;float regionEnabled,pad[3],regionField[24];};")
    s=sub(s,"static_assert(sizeof(Constants)==64);","static_assert(sizeof(Constants)==176);")
    s=sub(s,"const Constants args{","Constants args{")
    s=sub(s,"priorHudValid?1u:0u,mouseX,mouseY};",
      "priorHudValid?1u:0u,mouseX,mouseY,regional?1.f:0.f,{},{}};\n        if(regional)for(unsigned i=0;i<24;++i)args.regionField[i]=regional[i];")
    s=sub(s,"list->SetGraphicsRoot32BitConstants(1,16,&args,0);",
      "list->SetGraphicsRoot32BitConstants(1,44,&args,0);")
    s=sub(s,"list->SetComputeRoot32BitConstants(1,16,&args,0);",
      "list->SetComputeRoot32BitConstants(1,44,&args,0);")
    return s
edit("v117_extrapolation.h",extrap)

def main(s):
    s='#include "jf_continuous.h"\n'+s
    s=sub(s,'    jf::mouseFrames=GetPrivateProfileIntW(L"MouseFrames",L"enabled",1,mouseIni.c_str())!=0;',
      '''    jf::mouseFrames=GetPrivateProfileIntW(L"MouseFrames",L"enabled",1,mouseIni.c_str())!=0;
    jf::continuousFrames=GetPrivateProfileIntW(L"ContinuousPrediction",L"enabled",1,mouseIni.c_str())!=0;''')
    # Continuous admission only for Dynamic target. Real frames still win
    # every existing admission check. Never wait for the next real frame
    # just because the normal synthetic multiplier has been reached.
    s=sub(s,"generatedLimit=UINT(v133::DynamicGeneratedLimit(realInterval,minStep,freq))",
      "generatedLimit=jf::continuousFrames?jf::ContinuousLimit:UINT(v133::DynamicGeneratedLimit(realInterval,minStep,freq))")
    s=sub(s,"if(!realReady && haveReal && !multiplier_ && v130WarpEnabled_ &&",
      "if(!jf::continuousFrames && !realReady && haveReal && !multiplier_ && v130WarpEnabled_ &&")
    # While the first flow pair is pending, do not spin on infinite
    # generation eligibility. The mailbox and history fences wake us.
    s=sub(s,"const bool due=haveReal && synthetic<generatedLimit &&",
      "const bool due=haveReal && (!jf::continuousFrames||multiplier_||flowResolved) && synthetic<generatedLimit &&")
    s=sub(s,"const bool prepare=haveReal && synthetic<generatedLimit &&",
      "const bool prepare=haveReal && (!jf::continuousFrames||multiplier_||flowResolved) && synthetic<generatedLimit &&")
    s=sub(s,"if(haveReal && (synthetic<generatedLimit || (v130WarpEnabled_&&d.v130Warp.HasCache())))",
      "if(haveReal && ((synthetic<generatedLimit&&(!jf::continuousFrames||multiplier_||flowResolved)) || (v130WarpEnabled_&&d.v130Warp.HasCache())))")
    s=sub(s,"auto realGuardEnd=[&](LONGLONG now)->LONGLONG {",
      "auto realGuardEnd=[&](LONGLONG now)->LONGLONG {\n                if(jf::continuousFrames&&!multiplier_)return 0; // only actual real arrivals preempt continuous mode")
    s=sub(s,"if(!realReady && haveReal && synthetic<generatedLimit && now.QuadPart-nextSynthetic>=step)",
      "if(!realReady && haveReal && (!jf::continuousFrames||multiplier_||flowResolved) && synthetic<generatedLimit && now.QuadPart-nextSynthetic>=step)")
    s=sub(s,"nextSynthetic,lead,synthetic<generatedLimit,warpDeadline,",
      "nextSynthetic,lead,synthetic<generatedLimit&&(!jf::continuousFrames||multiplier_||flowResolved),warpDeadline,")
    s=sub(s,"            jf::MotionHistory ramHistory;",
      "            jf::MotionHistory ramHistory;\n            jf::RegionalMotion regionalMotion;")
    s=sub(s,"ramHistory.Add(jfT0[i],jfT1[i],jfMedianX[i],jfMedianY[i]);",
      """ramHistory.Add(jfT0[i],jfT1[i],jfMedianX[i],jfMedianY[i]);
                        if(jf::continuousFrames&&!multiplier_)regionalMotion.Observe(jfT0[i],jfT1[i],freq,vectors,
                            jfMedianX[i],jfMedianY[i],float(d.width)/d.sourceWidth,float(d.height)/d.sourceHeight);""")
    s=sub(s,"ramHistory.Clear();jfWeightGeneration[0]","ramHistory.Clear();regionalMotion.Clear();jfWeightGeneration[0]")
    # Preserve the model even with native LateWarp and mouse correction
    # disabled; the existing compact motion readback is enabled for it.
    s=sub(s,"if(!v130WarpEnabled_&&!jf::mouseFrames)return;",
      "if(!v130WarpEnabled_&&!jf::mouseFrames&&!jf::continuousFrames)return;")
    s=sub(s,"gDLSS.CompactFlowHeight(),v130WarpEnabled_||jf::mouseFrames);",
      "gDLSS.CompactFlowHeight(),v130WarpEnabled_||jf::mouseFrames||jf::continuousFrames);")
    s=sub(s,"if(v130WarpEnabled_||jf::mouseFrames){if(v130WarpEnabled_)d.v130Warp.ResetHistory();",
      "if(v130WarpEnabled_||jf::mouseFrames||jf::continuousFrames){if(v130WarpEnabled_)d.v130Warp.ResetHistory();")
    s=sub(s,"alpha=std::min(fraction*intelScale[color],float(v133::SafeMotionWindow(delta,freq))/float(delta));",
      """alpha=jf::continuousFrames&&!multiplier_?
                                jf::ContinuousAlpha(1000.*double(elapsed)/freq,1000.*double(delta)/freq):
                                std::min(fraction*intelScale[color],float(v133::SafeMotionWindow(delta,freq))/float(delta));""")
    s=sub(s,"                    bool mouseApplied=false;",
      """                    bool mouseApplied=false;float actualMouseX=0.f,actualMouseY=0.f;""")
    s=sub(s,"                            mouseApplied=true;",
      "                            mouseApplied=true;actualMouseX=mx;actualMouseY=my;")
    s=sub(s,"                    d.extrapolator.Draw(d.v129SpecList.Get()",
      """                    auto nextRegional=regionalMotion;
                    const bool useRegional=jf::continuousFrames&&!multiplier_&&
                        nextRegional.Matches(previousTime,latestTime);
                    std::array<float,24> localField{};
                    if(useRegional)localField=nextRegional.Predict(
                        1000.*double(std::max<LONGLONG>(0,now.QuadPart-latestTime))/freq,
                        alpha,mouseApplied,actualMouseX,actualMouseY);
                    d.extrapolator.Draw(d.v129SpecList.Get()""")
    s=sub(s,"embedded.x,embedded.y);",
      "embedded.x,embedded.y,useRegional?localField.data():nullptr);")
    s=sub(s,"                        specRemaining=remaining;specMouseApplied=mouseApplied;",
      """                        if(useRegional)regionalMotion=nextRegional;
                        specRemaining=remaining;specMouseApplied=mouseApplied;""")
    return s
edit("main.cpp",main)

p=Path("fg/FrameWarp.ini")
s=p.read_text(encoding="utf-8")
s+="\n[ContinuousPrediction]\n; Dynamic mode continues reconstructing after the ordinary multiplier limit.\n; Requires two real frames for observed motion. Local recurrence freezes after 100ms without a real update.\n; 0 restores the original finite prediction cadence.\nenabled=1\n"
p.write_text(s,encoding="utf-8")
Path("fg/tests/jf_continuous.cpp").write_text(r'''#include "../source/jf_continuous.h"
#include <cassert>
#include <cmath>
int main(){
    using namespace jf;
    assert(ContinuousLimit>320);
    assert(ContinuousAlpha(500,10)==5);
    assert(ContinuousAlpha(-1,10)==0);
    assert(ContinuousAlpha(10,0)==0);
    AxisState s{};s.Step(0,1);assert(s.displacement==0);
    float grid[1152]{};
    for(unsigned y=0;y<18;++y)for(unsigned x=0;x<32;++x)grid[2*(y*32+x)]=x<8?12.f:4.f;
    RegionalMotion m;m.Observe(1000,11000,1000000,grid,4,0,1,1);
    assert(m.Matches(1000,11000));
    auto f=m.Predict(3.125,.3125f,true,0,0);
    assert(std::abs(f[0]-f[2])>.00001f);
    auto g=m.Predict(6.25,.625f,true,10,0);
    assert(std::isfinite(g[0]));
    auto h=m.Predict(500,5,true,20,0);
    auto j=m.Predict(600,5,true,20,0);
    assert(h==j);
    for(auto v:j)assert(std::isfinite(v)&&std::abs(v)<=24);
    m.Observe(11000,21000,1000000,grid,4,0,1,1);
    assert(m.Matches(11000,21000)&&!m.Matches(1000,11000));
    m.Clear();assert(!m.Matches(11000,21000));
}
''',encoding="utf-8")
print("Continuous dynamic prediction, synthetic-trained recurrent 4x3 local-motion field, real anchor resynchronization, bounded 100ms local history, native reconstruction.")
