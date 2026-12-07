"""Integrate the trained 800-parameter all-head model into FG's existing
native luma/flow cache and real-pair regional motion predictor.
Experimental CPU motion + HLSL GPU mask inference (not TensorRT).
"""
from pathlib import Path
import json, numpy as np, torch, re
root=Path("fg/source");assets=Path("fg/justflow-original")
ckpt=torch.load("student/best.pt",map_location="cpu",weights_only=True)
sd=ckpt["state_dict"];ths=ckpt["thresholds"]
assert len(ths)==5
w0=sd["net.0.weight"].numpy();b0=sd["net.0.bias"].numpy();w1=sd["net.2.weight"].numpy();b1=sd["net.2.bias"].numpy()
assert w0.shape==(16,32) and w1.shape==(16,16) and b0.shape==b1.shape==(16,)
def sub(s,a,b):
    assert s.count(a)==1,"all-head anchor mismatch: "+a[:150]+f" ({s.count(a)})"
    return s.replace(a,b,1)
def fmt(x):
    x=float(x);assert np.isfinite(x)
    s=format(x,".9g")
    return s+(".0" if "." not in s and "e" not in s else "")+"f"
def arr(n,a):
    return "inline constexpr float "+n+"[]={"+",".join(fmt(x) for x in np.asarray(a).ravel())+"};\n"
weights="#pragma once\nnamespace jf::student {\n"+arr("W0",w0)+arr("B0",b0)+arr("W1",w1)+arr("B1",b1)+arr("Threshold",ths)+"}\n"
(root/"jf_student_weights.h").write_text(weights,encoding="utf-8")
(root/"jf_student.h").write_text(r'''#pragma once
#include "jf_student_weights.h"
#include "jf_online_learning.h"
#include <array>
#include <algorithm>
#include <cmath>
namespace jf {
inline int studentProfile=1; // 0 universal, 1 CS2, 2 LoL, -1 disabled
namespace student {
inline float Silu(float x){return x/(1.f+std::exp(-std::clamp(x,-80.f,80.f)));}
inline std::array<float,16> Infer(const std::array<float,32>& f){
    float h[16]{};
    for(unsigned j=0;j<16;++j){float v=B0[j];for(unsigned k=0;k<32;++k)v+=W0[j*32+k]*f[k];h[j]=Silu(v);}
    std::array<float,16> y{};
    for(unsigned j=0;j<16;++j){float v=B1[j];for(unsigned k=0;k<16;++k)v+=W1[j*16+k]*h[k];y[j]=v;}
    return y;
}
}
class StudentMotion {
    struct Pair {std::array<std::array<float,2>,12> local{};std::array<float,2> global{};std::array<float,12> confidence{};};
    std::array<Pair,4> history_{};
    std::array<std::array<float,6>,12> residual_{};
    unsigned count_=0;
    long long last_=0;
    double ms_=0;
    float sx_=1,sy_=1,gain_=1;
    bool ready_=false;
public:
    bool Ready()const{return ready_;}
    void Observe(long long a,long long b,long long freq,const float* grid,float gx,float gy,float scaleX,float scaleY,unsigned sw,unsigned sh,OnlineReadout* learner){
        const bool wasReady=ready_;
        ready_=false;
        if(studentProfile<0||studentProfile>2||!grid||freq<=0||b<=a||!sw||!sh||!std::isfinite(gx)||!std::isfinite(gy)){count_=0;last_=0;return;}
        const double dt=1000.*double(b-a)/freq;
        if(dt<.5||dt>65.){count_=0;last_=0;return;}
        const bool contiguous=last_==a;
        if(!contiguous)count_=0;
        const float nx=1920.f/sw,ny=1080.f/sh,norm=float(3.125/dt);
        sx_=scaleX/nx;sy_=scaleY/ny;
        Pair p;p.global={gx*nx*norm,gy*ny*norm};
        for(unsigned ty=0;ty<3;++ty)for(unsigned tx=0;tx<4;++tx){
            unsigned i=ty*4+tx,n=0;float xs[48],ys[48],ox[48],oy[48];
            for(unsigned y=ty*6;y<(ty+1)*6;++y)for(unsigned x=tx*8;x<(tx+1)*8;++x){
                float vx=grid[2*(y*32+x)],vy=grid[2*(y*32+x)+1];
                if(std::isfinite(vx)&&std::isfinite(vy)){xs[n]=ox[n]=vx;ys[n]=oy[n]=vy;++n;}
            }
            if(n<24){count_=0;last_=0;return;}
            std::nth_element(xs,xs+n/2,xs+n);std::nth_element(ys,ys+n/2,ys+n);
            float mx=xs[n/2],my=ys[n/2];unsigned good=0;
            for(unsigned k=0;k<n;++k){float x=(ox[k]-mx)*nx,y=(oy[k]-my)*ny;if(x*x+y*y<16.f)++good;}
            p.confidence[i]=float(good)/n;p.local[i]={(mx-gx)*nx*norm,(my-gy)*ny*norm};
        }
        // The model's first-horizon residual is fit against the next completed
        // real-pair local velocity; the bounded gain is validated on later pairs.
        if(learner&&wasReady&&contiguous&&ms_>0&&dt/ms_>=.67&&dt/ms_<=1.5){
            for(unsigned i=0;i<12;++i)if(p.confidence[i]>.8f&&history_[3].confidence[i]>.8f)
                for(unsigned k=0;k<2;++k)learner->Sample(history_[3].local[i][k]/8.f,residual_[i][k]/8.f,p.local[i][k]/8.f);
            learner->EndPair();gain_=learner->Gain();
        }
        for(unsigned j=0;j<3;++j)history_[j]=history_[j+1];history_[3]=p;count_=std::min(4u,count_+1);
        last_=b;ms_=dt;if(count_<4)return;
        for(unsigned i=0;i<12;++i){
            std::array<float,32> f{};
            for(unsigned j=0;j<4;++j){
                f[2*j]=history_[j].local[i][0]/16.f;f[2*j+1]=history_[j].local[i][1]/16.f;
                f[8+2*j]=history_[j].global[0]/16.f;f[9+2*j]=history_[j].global[1]/16.f;f[16+j]=history_[j].confidence[i];
            }
            f[20]=float(i%4)/3.f;f[21]=float(i/4)/2.f;f[22]=1.f;f[24+studentProfile]=1.f;f[27]=float(sw)/sh<1.5f?1.f:0.f;
            const auto z=student::Infer(f);for(unsigned k=0;k<6;++k)residual_[i][k]=std::isfinite(z[k])?z[k]*16.f:0.f;
        }
        ready_=true;
    }
    float Correction(unsigned i,unsigned k,double elapsed)const{
        if(!ready_||i>=12||k>=2||!std::isfinite(elapsed)||ms_<=0)return 0;
        const float h=float(std::clamp(elapsed/ms_,0.,3.));
        const unsigned j=std::min(2u,unsigned(h));const float f=h-j;
        const float lo=j?residual_[i][2*(j-1)+k]:0,hi=residual_[i][2*j+k];
        const float v=(lo+(hi-lo)*f)*float(ms_/3.125)*(k?sy_:sx_)*gain_;
        return std::isfinite(v)?std::clamp(v,-10.f,10.f):0;
    }
};
}
''',encoding="utf-8")
# Use the exact student weights in the existing GPU motion/protection pass.
# Read two already-existing native R8 textures; no RGB history or new resources.
def hlslarray(name,a):
    a=np.asarray(a).ravel();return "static const float "+name+"["+str(len(a))+"]={"+",".join(fmt(v) for v in a)+"};\n"
network=hlslarray("StudentW0",w0)+hlslarray("StudentB0",b0)+hlslarray("StudentW1",w1)+hlslarray("StudentB1",b1)+hlslarray("StudentT",ths)
gpu=r'''
float2 StudentFlow(int2 pos){
    const int2 lim=int2(fw-1,fh-1);
    const float2 q=(float2(pos)+.5)*float2(gw,gh)/float2(w,h)/2-.5;
    const int2 a=int2(floor(q));const float2 f=frac(q);
    float2 v=lerp(lerp(ReadFlow(clamp(a,0,lim)),ReadFlow(clamp(a+int2(1,0),0,lim)),f.x),
                  lerp(ReadFlow(clamp(a+int2(0,1),0,lim)),ReadFlow(clamp(a+int2(1,1),0,lim)),f.x),f.y);
    v=v/32.*float2(w,h)/float2(gw,gh);
    if(length(v)<.5)v=0;
    return float2(f16tof32(f32tof16(v.x)),f16tof32(f32tof16(v.y)));
}
float StudentAlignedError(int2 pos,float2 v,float cur){
    return abs(gprev.SampleLevel(samp,(float2(pos)+.5+v)/float2(w,h),0)-cur);
}
float StudentSigmoid(float x){return 1./(1.+exp(-clamp(x,-40.,40.)));}
float StudentOutput(float h0[16],uint j){
    float v=StudentB1[j];[unroll]for(uint k=0;k<16;++k)v+=StudentW1[j*16+k]*h0[k];return v;
}
bool StudentProtect(int2 pos,float2 v){
    if(aiProfile<0||aiProfile>2)return false;
    int2 lim=int2(w-1,h-1);
    float cur=gcur.Load(int3(pos,0)),old=gprev.Load(int3(pos,0));
    float dif=abs(cur-old);
    float q[32];[unroll]for(uint i=0;i<32;++i)q[i]=0;
    q[0]=cur;q[1]=old;q[2]=dif;
    float e0=dif,ef=StudentAlignedError(pos,v,cur);
    float nearContrast=0,farContrast=0,farMotion=0;
    const int2 offsets[4]={int2(-1,0),int2(1,0),int2(0,-1),int2(0,1)};
    [unroll]for(uint i=0;i<4;++i){
        int2 p=clamp(pos+offsets[i],0,lim);
        float c=gcur.Load(int3(p,0)),a=gprev.Load(int3(p,0)),d=abs(c-a);
        q[14+i]=abs(c-cur);q[18+i]=d;
        nearContrast=max(nearContrast,q[14+i]);e0+=d;
        ef+=StudentAlignedError(p,StudentFlow(p),c);
        int2 p5=clamp(pos+offsets[i]*5,0,lim);
        float c5=gcur.Load(int3(p5,0)),a5=gprev.Load(int3(p5,0));
        farContrast=max(farContrast,abs(c5-cur));farMotion=max(farMotion,abs(c5-a5));
    }
    q[3]=e0/5;q[4]=ef/5;q[5]=nearContrast;q[6]=farContrast;q[7]=farMotion;
    q[8]=clamp(v.x/16.,-4.,4.);q[9]=clamp(v.y/16.,-4.,4.);
    q[10]=priorHudValid!=0?previousHud.Load(int3(pos,0)):0;
    q[11]=saturate((.6*q[4]-q[3])/(.4*q[4]+.0002));
    q[12]=(pos.x+.5)/w;q[13]=(pos.y+.5)/h;q[23]=1;q[24+aiProfile]=1;
    q[27]=float(w)/h<1.5?1:0;
    float h0[16];
    [unroll]for(uint j=0;j<16;++j){
        float z=StudentB0[j];[unroll]for(uint k=0;k<32;++k)z+=StudentW0[j*32+k]*q[k];
        h0[j]=z*StudentSigmoid(z);
    }
    float3 logits=float3(StudentOutput(h0,6),StudentOutput(h0,7),StudentOutput(h0,8));
    float3 prob=exp(logits-max(logits.x,max(logits.y,logits.z)));prob/=prob.x+prob.y+prob.z;
    if(max(prob.y,prob.z)>=StudentT[aiProfile])return true;
    // Viewmodel labels exist only for CS2. Restrict to that profile and
    // lower screen; guard against known excessive scenery false positives.
    if(aiProfile==1 && q[13]>=.45){
        if(StudentSigmoid(StudentOutput(h0,9))>=StudentT[3] || StudentSigmoid(StudentOutput(h0,10))>=StudentT[4])return true;
    }
    return false;
}
'''
def patch_fused(s):
    s=sub(s,"uint fw,fh,gw,gh,w,h,priorHudValid;","uint fw,fh,gw,gh,w,h,priorHudValid;int aiProfile;")
    s=sub(s,"[numthreads(16,8,1)]",network+gpu+"\n[numthreads(16,8,1)]")
    s=sub(s," weightOut[id.xy]=max(StaticWeight(uv,v/float2(w,h)),smoothstep(.65,.95,confidence));",
       " weightOut[id.xy]=StudentProtect(int2(id.xy),v)?1.:max(StaticWeight(uv,v/float2(w,h)),smoothstep(.65,.95,confidence));")
    return s
p=assets/"expand-protect-fused.hlsl";fused=patch_fused(p.read_text(encoding="utf-8"));p.write_text(fused,encoding="utf-8")
p=root/"v117_extrapolation.h";s=p.read_text(encoding="utf-8")
s='#include "jf_student.h"\n'+s
a=s.index('R"CONVERT(')+len('R"CONVERT(');b=s.index(')CONVERT";',a);# MSVC limits individual string literal tokens; concatenate smaller raw tokens.
chunks=[];chunk=""
for line in fused.splitlines(keepends=True):
    if len(chunk)+len(line)>8000 and chunk:
        chunks.append(chunk);chunk=""
    while len(line)>8000:
        chunks.append(line[:8000]);line=line[8000:]
    chunk+=line
if chunk:chunks.append(chunk)
s=s[:a]+')CONVERT" R"CONVERT('.join(chunks)+s[b:]
s=sub(s,"cp[1].Constants.Num32BitValues=7;","cp[1].Constants.Num32BitValues=8;")
s=sub(s,"const UINT extent[]={flowW_,flowH_,jf::GrayW(w_),jf::GrayH(h_),w_,h_,priorHudValid?1u:0u};",
    "const UINT extent[]={flowW_,flowH_,jf::GrayW(w_),jf::GrayH(h_),w_,h_,priorHudValid?1u:0u,UINT(jf::studentProfile)};")
s=sub(s,"list->SetComputeRoot32BitConstants(1,7,extent,0);","list->SetComputeRoot32BitConstants(1,8,extent,0);")
def exact_shader(s,direct):
    anchor="    [branch] if (ws > 0.001)"
    # Source texel load, not sampling or mixing. This includes original
    # full confidence protection; alpha is set to opaque in FG output.
    ret="return float4(src[id.xy].rgb,1);" if direct else "dst[id.xy]=float4(src[id.xy].rgb,1);return;"
    return sub(s,anchor,"    [branch] if(ws>=1.0){"+ret+"}\n"+anchor)
for delim,direct in (("JFCOMPUTE",False),("JFDIRECT",True)):
    a=s.index('R"'+delim+'(')+len('R"'+delim+'(');b=s.index(')'+delim+'";',a)
    s=s[:a]+exact_shader(s[a:b],direct)+s[b:]
p.write_text(s,encoding="utf-8")
for name,direct in (("warp-native-center.hlsl",False),("warp-direct-cached.hlsl",True)):
    p=assets/name;p.write_text(exact_shader(p.read_text(encoding="utf-8"),direct),encoding="utf-8")
p=root/"jf_continuous.h";s=p.read_text(encoding="utf-8")
s='#include "jf_student.h"\n'+s
s=sub(s,"    unsigned observationCount_=0;","    unsigned observationCount_=0;\n    StudentMotion student_;")
s=sub(s,"float medianX,float medianY,float scaleX,float scaleY,OnlineReadout* learner=nullptr){",
    "float medianX,float medianY,float scaleX,float scaleY,OnlineReadout* learner=nullptr,unsigned sw=1920,unsigned sh=1080){")
s=sub(s,"        const auto old=tiles_;","        student_.Observe(a,b,frequency,grid,medianX,medianY,scaleX,scaleY,sw,sh,learner);\n        const auto old=tiles_;")
s=sub(s,"const bool train=learner&&contiguous","const bool train=studentProfile<0&&learner&&contiguous")
s=sub(s,"out[2*i]=.65f*t.confidence*std::clamp(t.x.displacement-alpha*t.bx,-10.f,10.f);",
    "out[2*i]=.65f*t.confidence*(student_.Ready()?student_.Correction(i,0,end):std::clamp(t.x.displacement-alpha*t.bx,-10.f,10.f));")
s=sub(s,"out[2*i+1]=.65f*t.confidence*std::clamp(t.y.displacement-alpha*t.by,-10.f,10.f);",
    "out[2*i+1]=.65f*t.confidence*(student_.Ready()?student_.Correction(i,1,end):std::clamp(t.y.displacement-alpha*t.by,-10.f,10.f));")
p.write_text(s,encoding="utf-8")
p=root/"main.cpp";s=p.read_text(encoding="utf-8")
anchor='    jf::onlineLearning=GetPrivateProfileIntW(L"OnlineLearning",L"enabled",1,mouseIni.c_str())!=0;'
s=sub(s,anchor,anchor+'\n    jf::studentProfile=std::clamp(int(GetPrivateProfileIntW(L"NativeAI",L"profile",1,mouseIni.c_str())),-1,2);')
s=sub(s,"jf::onlineLearning?&onlineReadout.model:nullptr);","jf::onlineLearning?&onlineReadout.model:nullptr,d.sourceWidth,d.sourceHeight);")
p.write_text(s,encoding="utf-8")
p=root/"jf_online_learning_io.h";s=p.read_text(encoding="utf-8");p.write_text(sub(s,"FG-LearnedMotion-v2.txt","FG-LearnedMotion-student-v1.txt"),encoding="utf-8")
p=Path("fg/FrameWarp.ini");s=p.read_text(encoding="utf-8")
s+="\n[NativeAI]\n; 1 CS2 (includes hands/gun), 2 League, 0 universal, -1 legacy predictor.\nprofile=1\n"
p.write_text(s,encoding="utf-8")
# Numeric test all task profiles and output heads against actual trained weights.
rng=np.random.default_rng(11);x=rng.normal(0,.5,(12,32)).astype(np.float32)
with torch.no_grad():
    y=torch.nn.functional.linear(torch.nn.functional.silu(torch.nn.functional.linear(torch.from_numpy(x),sd["net.0.weight"],sd["net.0.bias"])),sd["net.2.weight"],sd["net.2.bias"]).numpy()
test='#include "../source/jf_student.h"\n#include <cassert>\n'+arr("Inputs",x)+arr("Outputs",y)
test+=r'''
int main(){
    for(unsigned i=0;i<12;++i){
        std::array<float,32> x{};for(unsigned j=0;j<32;++j)x[j]=Inputs[i*32+j];
        auto y=jf::student::Infer(x);for(unsigned j=0;j<16;++j)assert(std::abs(y[j]-Outputs[i*16+j])<.001f);
    }
    jf::StudentMotion m;float grid[1152]{};
    for(int i=0;i<4;++i)m.Observe(1000+10000*i,11000+10000*i,1000000,grid,0,0,1,1,1280,960,nullptr);
    assert(m.Ready());assert(std::isfinite(m.Correction(0,0,3.125)));
    m.Observe(999999,1009999,1000000,grid,0,0,1,1,1280,960,nullptr);assert(!m.Ready());
}
'''
Path("fg/tests/jf_student.cpp").write_text(test,encoding="utf-8")
print("Trained student embedded in native motion and GPU protection execution; hard native RGB copy. GPU speed and gameplay unverified.")

# The existing shader extractor expects one raw string per shader.
# Give it the exact concatenated HLSL for validation, then restore the
# compilable C++ header even if the extractor fails.
extractor=Path("fg/tests/extract_shaders.py")
original=extractor.with_name("extract_shaders_original.py")
extractor.rename(original)
extractor.write_text(r'''from pathlib import Path
import runpy
source=Path(__file__).resolve().parent.parent/"source/v117_extrapolation.h"
saved=source.read_bytes()
join=b')CONVERT" R"CONVERT('
assert join in saved, "split shader not found"
try:
    source.write_bytes(saved.replace(join,b""))
    runpy.run_path(str(Path(__file__).with_name("extract_shaders_original.py")),run_name="__main__")
finally:
    source.write_bytes(saved)
''',encoding="utf-8")
