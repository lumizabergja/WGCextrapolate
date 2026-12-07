from pathlib import Path
import re
root=Path("fg/source")
assets=Path("fg/justflow-original")
def sub(s,a,b):
    assert s.count(a)==1,"quality learning anchor mismatch: "+a[:160]
    return s.replace(a,b,1)
def edit(n,f):
    p=root/n;p.write_text(f(p.read_text(encoding="utf-8")),encoding="utf-8")

(root/"jf_online_learning.h").write_text(r'''#pragma once
#include <algorithm>
#include <cmath>
namespace jf {
inline bool onlineLearning=true;
class OnlineReadout {
    float active_=1.f,candidate_=1.f;
    double cross_=0.,energy_=0.,oldError_=0.,newError_=0.;
    unsigned train_=0,validate_=0,accepted_=0;
    bool evaluating_=false;
public:
    float Gain()const{return active_;}
    unsigned Accepted()const{return accepted_;}
    void Load(float g){if(std::isfinite(g))active_=std::clamp(g,.65f,1.15f);}
    void Sample(float current,float basis,float observed){
        if(!std::isfinite(current)||!std::isfinite(basis)||!std::isfinite(observed)||
           std::abs(basis)<.006f||std::abs(observed-current)>.8f)return;
        const double y=observed-current,x=basis;
        if(!evaluating_){
            cross_+=x*y;energy_+=x*x;++train_;
        }else{
            const double a=y-active_*x,b=y-candidate_*x;
            oldError_+=a*a;newError_+=b*b;++validate_;
        }
    }
    // A pair cannot contribute to both fitting and validation.
    void EndPair(){
        if(!evaluating_&&train_>=96){
            if(energy_>.002){
                const float fit=float((cross_+.04*active_)/(energy_+.04));
                candidate_=std::clamp(active_+std::clamp((fit-active_)*.25f,-.06f,.06f),.65f,1.15f);
                evaluating_=std::abs(candidate_-active_)>.0001f;
            }
            train_=0;cross_=energy_=0.;
        }else if(evaluating_&&validate_>=96){
            if(oldError_>1e-6&&newError_<oldError_*.995){active_=candidate_;++accepted_;}
            evaluating_=false;validate_=0;oldError_=newError_=0.;
        }
    }
};
}
''',encoding="utf-8")
(root/"jf_online_learning_io.h").write_text(r'''#pragma once
#include "jf_online_learning.h"
#include <windows.h>
#include <filesystem>
#include <fstream>
#include <iomanip>
namespace jf {
struct OnlineReadoutSession {
    OnlineReadout model;
    std::filesystem::path path;
    OnlineReadoutSession(){
        if(!onlineLearning)return;
        try{
            wchar_t buf[32768]{};
            const DWORD n=GetModuleFileNameW(nullptr,buf,32768);
            if(!n||n>=32768)return;
            path=std::filesystem::path(buf).parent_path()/L"FG-LearnedMotion-v1.txt";
            std::ifstream in(path);float g=1.f;
            if(in>>g)model.Load(g);
        }catch(...){path.clear();}
    }
    ~OnlineReadoutSession(){
        if(path.empty()||!model.Accepted())return;
        try{
            auto temp=path;temp+=L".tmp";
            {std::ofstream out(temp,std::ios::trunc);out<<std::setprecision(9)<<model.Gain()<<'\n';if(!out)return;}
            MoveFileExW(temp.c_str(),path.c_str(),MOVEFILE_REPLACE_EXISTING|MOVEFILE_WRITE_THROUGH);
        }catch(...){}
    }
};
}
''',encoding="utf-8")
def recurrent(s):
    s='#include "jf_online_learning.h"\n'+s
    s=sub(s,"    void Step(float action,float fraction){","    void Step(float action,float fraction,float readoutGain=1.f){")
    s=sub(s,"        prediction=std::clamp(prediction,-1.5f,1.5f);",
      "        prediction=std::clamp(v+(prediction-v)*readoutGain,-1.5f,1.5f);")
    s=sub(s,"struct Tile {AxisState x,y;float bx{},by{},gain{};};",
      "struct Tile {AxisState x,y;float bx{},by{},gain{},confidence{},ax{},ay{};};")
    s=sub(s,"    bool mouseKnown_{};","    bool mouseKnown_{};\n    float readoutGain_=1.f;\n    unsigned observationCount_=0;")
    s=sub(s,"float medianX,float medianY,float scaleX,float scaleY){",
      "float medianX,float medianY,float scaleX,float scaleY,OnlineReadout* learner=nullptr){")
    s=sub(s,"        const auto old=tiles_;","        const auto old=tiles_;\n        const bool train=learner&&contiguous&&pairMs_>=2.&&pairMs_<=25.&&ms>=2.&&ms<=25.&&((++observationCount_&3u)==0);")
    s=sub(s,"                const float localX=xs[n/2],localY=ys[n/2];",
      """                const float localX=xs[n/2],localY=ys[n/2];
                unsigned cx=0,cy=0;
                for(unsigned k=0;k<n;++k){
                    if(std::abs(xs[k]-localX)<=2.5f)++cx;
                    if(std::abs(ys[k]-localY)<=2.5f)++cy;
                }
                t.confidence=std::clamp((float(std::min(cx,cy))/n-.55f)/.4f,0.f,1.f);""")
    s=sub(s,"                const float gg=medianX*medianX+medianY*medianY;",
      """                t.ax=t.x.acceleration;t.ay=t.y.acceleration;
                // Fit the zero-action velocity residual against a later
                // real pair. This is a motion proxy, not gameplay training.
                if(train&&i%4==(observationCount_/4)%4&&old[i].confidence>.8f&&t.confidence>.8f&&
                   ms/pairMs_>=.67&&ms/pairMs_<=1.5){
                    const float normOld=float(3.125/(8.*pairMs_));
                    const float vx=std::clamp(old[i].bx*normOld,-1.f,1.f);
                    const float vy=std::clamp(old[i].by*normOld,-1.f,1.f);
                    auto sample=[&](float v,float a,float observed){
                        const float basis=std::clamp(1.07845172f*v+.29677422f*a-.20118598f*std::tanh(v)
                            -.00931701f*std::tanh(a),-1.5f,1.5f)-v;
                        learner->Sample(v,basis,observed);
                    };
                    sample(vx,old[i].ax,t.x.velocity);sample(vy,old[i].ay,t.y.velocity);
                }
                const float gg=medianX*medianX+medianY*medianY;""")
    s=sub(s,"        start_=a;anchor_=b;pairMs_=ms;ageMs_=0;mouseKnown_=false;lastMouseX_=lastMouseY_=0;",
      """        if(learner){if(train)learner->EndPair();readoutGain_=learner->Gain();}
        start_=a;anchor_=b;pairMs_=ms;ageMs_=0;mouseKnown_=false;lastMouseX_=lastMouseY_=0;""")
    s=sub(s,"t.x.Step(-dx*t.gain/(8.f*steps),fraction);","t.x.Step(-dx*t.gain/(8.f*steps),fraction,readoutGain_);")
    s=sub(s,"t.y.Step(-dy*t.gain/(8.f*steps),fraction);","t.y.Step(-dy*t.gain/(8.f*steps),fraction,readoutGain_);")
    s=sub(s,"out[2*i]=std::clamp(t.x.displacement-alpha*t.bx,-24.f,24.f);",
      "out[2*i]=.65f*t.confidence*std::clamp(t.x.displacement-alpha*t.bx,-10.f,10.f);")
    s=sub(s,"out[2*i+1]=std::clamp(t.y.displacement-alpha*t.by,-24.f,24.f);",
      "out[2*i+1]=.65f*t.confidence*std::clamp(t.y.displacement-alpha*t.by,-10.f,10.f);")
    return s
edit("jf_continuous.h",recurrent)

def shader(s):
    m=re.search(r'mv\.SampleLevel\((\w+),\s*uv,\s*0\)',s)
    assert m,"motion sampler not found"
    sampler=m[1]
    return sub(s,"const float2 candidate=suv+(regional-mouseDelta)/outputSize;",
      r'''float trust=1.;
        [branch] if(any(regional!=0)){
            const float2 p=1./float2(w,h);
            const float2 v=duv*float2(ww,wh);
            const float2 vx=mv.SampleLevel(SAMPLER,uv+float2(p.x,0),0);
            const float2 vy=mv.SampleLevel(SAMPLER,uv+float2(0,p.y),0);
            const float2 sx=mv.SampleLevel(SAMPLER,saturate(suv),0);
            const float e=max(max(length(vx-v),length(vy-v)),length(sx-v));
            trust=1-smoothstep(1.25,4.5,e);
            const float c=gcur.SampleLevel(SAMPLER,uv,0);
            const float ex=abs(gcur.SampleLevel(SAMPLER,uv+float2(p.x,0),0)-c);
            const float ey=abs(gcur.SampleLevel(SAMPLER,uv+float2(0,p.y),0)-c);
            trust*=1-.8*smoothstep(.045,.16,max(ex,ey));
            if(reuseWeights!=0){
                trust*=1-smoothstep(.2,.7,cachedWeight.Load(int3(id.xy,0)));
                trust*=1-smoothstep(.35,.65,previousHud.Load(int3(id.xy,0)));
            }
        }
        const float2 candidate=suv+(regional*trust-mouseDelta)/outputSize;'''.replace("SAMPLER",sampler))
for n in ["warp-native-center.hlsl","warp-direct-cached.hlsl"]:
    p=assets/n;p.write_text(shader(p.read_text(encoding="utf-8")),encoding="utf-8")
def extrap(s):
    for delim in ["JFCOMPUTE","JFDIRECT"]:
        a=s.index('R"'+delim+'(')+len('R"'+delim+'(');b=s.index(')'+delim+'";',a)
        s=s[:a]+shader(s[a:b])+s[b:]
    return s
edit("v117_extrapolation.h",extrap)
def main(s):
    s='#include "jf_online_learning_io.h"\n'+s
    s=sub(s,'    jf::continuousFrames=GetPrivateProfileIntW(L"ContinuousPrediction",L"enabled",1,mouseIni.c_str())!=0;',
      '''    jf::continuousFrames=GetPrivateProfileIntW(L"ContinuousPrediction",L"enabled",1,mouseIni.c_str())!=0;
    jf::onlineLearning=GetPrivateProfileIntW(L"OnlineLearning",L"enabled",1,mouseIni.c_str())!=0;''')
    s=sub(s,"            jf::RegionalMotion regionalMotion;",
      "            jf::RegionalMotion regionalMotion;\n            jf::OnlineReadoutSession onlineReadout;")
    s=sub(s,"jfMedianX[i],jfMedianY[i],float(d.width)/d.sourceWidth,float(d.height)/d.sourceHeight);",
      "jfMedianX[i],jfMedianY[i],float(d.width)/d.sourceWidth,float(d.height)/d.sourceHeight,jf::onlineLearning?&onlineReadout.model:nullptr);")
    return s
edit("main.cpp",main)
p=Path("fg/FrameWarp.ini")
s=p.read_text(encoding="utf-8")
s+="\n[OnlineLearning]\n; Bounded recurrent velocity gain fitted from consecutive real motion observations.\n; Save accepted gain on stop. No screenshots or input logs.\n; 0 disables learning and loading saved gain.\nenabled=1\n"
p.write_text(s,encoding="utf-8")
Path("fg/tests/jf_online_learning.cpp").write_text(r'''#include "../source/jf_online_learning.h"
#include <cassert>
int main(){
 using namespace jf;
 OnlineReadout m;
 for(int i=0;i<96;++i)m.Sample(.4f,.2f,.5f);
 m.EndPair();assert(m.Gain()==1.f);
 for(int i=0;i<96;++i)m.Sample(.4f,.2f,.5f);
 m.EndPair();assert(m.Accepted()==1&&m.Gain()<1.f&&m.Gain()>=.65f);
 OnlineReadout reject;
 for(int i=0;i<96;++i)reject.Sample(.4f,.2f,.5f);
 reject.EndPair();
 for(int i=0;i<96;++i)reject.Sample(.4f,.2f,.6f);
 reject.EndPair();assert(reject.Accepted()==0&&reject.Gain()==1.f);
 m.Load(10);assert(m.Gain()==1.15f);
}
''',encoding="utf-8")
print("2x2 continuous quality: confidence-gated regional residual, boundary protection, bounded real-motion readout learning.")
