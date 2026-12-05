from pathlib import Path
root=Path("fg/source")
def sub(s,a,b):
    assert s.count(a)==1, "anchor mismatch: "+a[:100]
    return s.replace(a,b,1)
def edit(name,f):
    p=root/name
    p.write_text(f(p.read_text(encoding="utf-8")),encoding="utf-8")
prediction=r'''#pragma once
#include <algorithm>
#include <cmath>
namespace jf {
struct MotionSample{double t,x,y;bool held;};
struct Lead{double x=0,y=0,ms=0;};
inline Lead AdaptiveLead(const MotionSample (&s)[4],double now,double cap){
    cap=std::clamp(cap,0.,3.);
    if(cap<=0)return {};
    for(int i=1;i<4;++i)if(s[i].held!=s[0].held)return {};
    const double a=s[3].t-s[2].t,b=s[2].t-s[1].t,c=s[1].t-s[0].t;
    if(a<.25||b<.25||c<.25||a>2.5||b>2.5||c>2.5)return {};
    const double age=now-s[3].t;
    if(age<0||age>=1.5)return {};
    const double x=s[3].x/a,y=s[3].y/a;
    const double u=(s[1].x+s[2].x)/(b+c),v=(s[1].y+s[2].y)/(b+c);
    const double speed=std::hypot(x,y),old=std::hypot(u,v);
    if(speed<.5||old<.5)return {};
    const double cosine=(x*u+y*v)/(speed*old);
    // Immediate reversal guard, including a reversal hidden by the older average.
    if(cosine<=.8 || x*s[2].x+y*s[2].y<=0 || x*s[1].x+y*s[1].y<=0)return {};
    const double ratio=std::min(speed,old)/std::max(speed,old);
    if(ratio<=.5)return {};
    const double stability=std::clamp((cosine-.8)/.2,0.,1.)*std::clamp((ratio-.5)/.5,0.,1.);
    // No extrapolation from a stale report. Do not invent acceleration.
    const double ms=std::max(0.,cap*stability-age);
    const double scale=std::min(1.,old/speed);
    return {x*scale*ms,y*scale*ms,ms};
}
}
'''
(root/"jf_prediction.h").write_text(prediction,encoding="utf-8")
def mouse(s):
    s=sub(s,'#include "jf_mouse.h"','#include "jf_mouse.h"\n#include "jf_prediction.h"\n#include <condition_variable>')
    s=sub(s,"double delay_ms = 0;","double delay_ms = 0;\ndouble predictionCap=3.;std::condition_variable fitCv;std::thread fitThread;bool fitRequested=false;unsigned long long fitEpoch=0;")
    s=sub(s,"void Refit()\n{","struct FitResult{Fit f[2];double delay=0;};\nFitResult CalculateFit(const std::vector<Obs>& observations,const std::vector<Sample>& samples)\n{\n    auto sum=[&](LONGLONG a,LONGLONG b,double (&c)[2][2]){\n        auto it=std::upper_bound(samples.begin(),samples.end(),a,[](LONGLONG t,const Sample& z){return t<z.t;});\n        for(;it!=samples.end()&&it->t<=b;++it){c[it->held][0]+=it->dx;c[it->held][1]+=it->dy;}\n    };")
    s=sub(s,"for (const Obs& o : obs)","for (const Obs& o : observations)")
    s=sub(s,"double c[2][2]; Sum(o.t0 - dq, o.t1 - dq, c);","double c[2][2]{}; sum(o.t0 - dq, o.t1 - dq, c);")
    a=s.index("    const bool changed = best[0].ok")
    b=s.index("\n}   // namespace",a)
    s=s[:a]+'''    FitResult result;result.f[0]=best[0];result.f[1]=best[1];result.delay=best_d;return result;
}
std::vector<Sample> Snapshot(){
    std::vector<Sample> result;result.reserve(used);
    for(size_t i=0;i<used;++i)result.push_back(ring[(head+kRing-used+i)%kRing]);
    return result;
}
void Publish(const FitResult& r){fit[0]=r.f[0];fit[1]=r.f[1];delay_ms=r.delay;}
void Refit(){Publish(CalculateFit(obs,Snapshot()));} // synchronous self-test only
void FitWorker(){
    for(;;){
        std::vector<Obs> observations;std::vector<Sample> samples;unsigned long long epoch=0;
        {
            std::unique_lock<std::mutex> lk(mu);
            fitCv.wait(lk,[]{return !running.load()||fitRequested;});
            if(!running.load())return;
            fitRequested=false;epoch=fitEpoch;observations=obs;samples=Snapshot();
        }
        auto result=CalculateFit(observations,samples);
        {
            std::lock_guard<std::mutex> lk(mu);
            if(running.load()&&epoch==fitEpoch)Publish(result);
        }
    }
}
'''+s[b:]
    s=sub(s,"void MouseReset(){std::lock_guard<std::mutex> lk(mu);Clear();since_fit=0;}","void MouseReset(){std::lock_guard<std::mutex> lk(mu);Clear();since_fit=0;fitRequested=false;++fitEpoch;}\nvoid MouseSetPredictionCap(double ms){std::lock_guard<std::mutex> lk(mu);predictionCap=std::clamp(ms,0.,3.);}")
    s=sub(s,"MouseReset();th = std::thread(Thread);","MouseReset();fitThread=std::thread(FitWorker);th = std::thread(Thread);")
    s=sub(s,"    th.join(); tid = 0;","    th.join(); tid = 0;\n    fitCv.notify_all();if(fitThread.joinable())fitThread.join();")
    s=sub(s,"if (++since_fit >= 30) { since_fit = 0; Refit(); }","if (++since_fit >= 30) { since_fit = 0; fitRequested=true;fitCv.notify_one(); }")
    s=sub(s,"    tid = GetCurrentThreadId();","    tid = GetCurrentThreadId();\n    SetThreadPriority(GetCurrentThread(),THREAD_PRIORITY_ABOVE_NORMAL);")
    s=sub(s,"    for (int k = 0; k < 2; ++k) if (fit[k].ok) { sx += (float)(fit[k].gx * c[k][0]); sy += (float)(fit[k].gy * c[k][1]); }\n    return true;",'''    for (int k = 0; k < 2; ++k) if (fit[k].ok) { sx += (float)(fit[k].gx * c[k][0]); sy += (float)(fit[k].gy * c[k][1]); }
    if(predictionCap>0&&used>=4){
        jf::MotionSample last[4]{};
        const double ticksPerMs=QpcFreq()/1000.;
        for(int i=0;i<4;++i){
            const auto& q=ring[(head+kRing-4+i)%kRing];
            last[i]={double(q.t-t_now)/ticksPerMs,double(q.dx),double(q.dy),q.held};
        }
        const auto& gain=fit[last[3].held];
        if(gain.ok){
            const auto lead=jf::AdaptiveLead(last,0.,predictionCap);
            sx+=float(lead.x*gain.gx);sy+=float(lead.y*gain.gy);
        }
    }
    return true;''')
    return s
edit("jf_mouse.cpp",mouse)
edit("jf_mouse.h",lambda s:s+"\nvoid MouseSetPredictionCap(double ms);\n")

# Preserve the registered image across spare-slot reprojections, using the
# same register-once behavior as upstream JustFlow. Any fresh anchor invalidates it.
def native(s):
    s=sub(s,"unsigned long long frameId_{};","unsigned long long frameId_{};bool registered_{};ID3D12Resource* registeredColor_{};ID3D12Resource* registeredMask_{};")
    s=sub(s,"    ID3D12Resource* Output()const{return output_.Get();}","    ID3D12Resource* Output()const{return output_.Get();}\n    void Invalidate(){registered_=false;registeredColor_=registeredMask_=nullptr;}")
    s=sub(s,"        eval(1);Uav(l,output_.Get());eval(0);Uav(l,output_.Get());","        if(!registered_||registeredColor_!=color||registeredMask_!=mask){eval(1);Uav(l,output_.Get());registered_=true;registeredColor_=color;registeredMask_=mask;}\n        eval(0);Uav(l,output_.Get());")
    return s
edit("justflow-native-latewarp.h",native)
def compositor(s):
    s=sub(s,"bool HasCache() const {return false;} // no repeated presentation; warp only admitted images","bool HasCache() const {return haveCache_;}")
    s=sub(s,"void ResetHistory(){haveCache_=haveReal_=cacheIsReal_=false;}","void ResetHistory(){haveCache_=haveReal_=cacheIsReal_=false;worldReady_=false;native_.Invalidate();}")
    s=sub(s,"ComPtr<ID3D12Resource> worldOnly_;","ComPtr<ID3D12Resource> worldOnly_;bool worldReady_{};")
    s=sub(s,"        if(fresh){","        if(fresh){\n            native_.Invalidate();worldReady_=false;")
    s=sub(s,"            if(worldOnly_ && p.keyG>0.f){\n                Barrier",'''            if(worldOnly_ && p.keyG>0.f){
                if(!worldReady_){
                Barrier''')
    s=sub(s,"                ngxColor=worldOnly_.Get();","                worldReady_=true;\n                }\n                ngxColor=worldOnly_.Get();")
    return s
edit("v130_protected_warp.h",compositor)

def main(s):
    s=sub(s,"    jf::LoadRects(mouseIni);","    jf::LoadRects(mouseIni);\n    MouseSetPredictionCap(double(std::min<UINT>(3,GetPrivateProfileIntW(L\"LateWarp\",L\"prediction_ms\",3,mouseIni.c_str()))));")
    # Refresh independently only in a spare slot: no competing new image,
    # no outstanding present or speculative GPU work, and outside real guard.
    s=sub(s,"const auto warpDeadline=nextWarp;","const auto warpDeadline=(!v130WarpEnabled_ || !haveReal || !d.v130Warp.HasCache())?nextWarp:\n                    ((!flowResolved || synthetic>=generatedLimit) && d.frameFence->GetCompletedValue()>=lastGpuDone && d.v129SpecFence->GetCompletedValue()>=specDone\n                    ?std::max(nextWarp,realGuardEnd(now.QuadPart)):std::max(nextWarp,now.QuadPart+minStep));")
    s=sub(s,"nextWarp=0; // no repeated-output latewarp cadence","if(v130WarpEnabled_)nextWarp=v133::NextWarp(submitTime,minStep);")
    return s
edit("main.cpp",main)
p=Path("fg/FrameWarp.ini");s=p.read_text(encoding="utf-8")
if "[LateWarp]" not in s:s+="\n[LateWarp]\n"
s=s.replace("[LateWarp]\n","[LateWarp]\n; Adaptive read-only camera lead, 0 disables, maximum 3 ms.\nprediction_ms=3\n",1)
p.write_text(s,encoding="utf-8")

# Portable deterministic tests of the actual prediction function.
Path("fg/tests/jf_prediction.cpp").write_text(r'''#include "../source/jf_prediction.h"
#include <cassert>
#include <cmath>
int main(){
 using jf::MotionSample;using jf::AdaptiveLead;
 MotionSample s[4]={{-3,4,0,false},{-2,4,0,false},{-1,4,0,false},{0,4,0,false}};
 auto p=AdaptiveLead(s,0,3);assert(std::abs(p.ms-3)<1e-6&&std::abs(p.x-12)<1e-6);
 assert(AdaptiveLead(s,2,3).ms==0);assert(AdaptiveLead(s,0,0).ms==0);
 assert(AdaptiveLead(s,0,100).ms<=3);
 s[3].x=-4;assert(AdaptiveLead(s,0,3).ms==0);
 s[3].x=16;assert(AdaptiveLead(s,0,3).ms==0);
 s[3].x=4;s[3].held=true;assert(AdaptiveLead(s,0,3).ms==0);
 s[3].held=false;s[3].x=5;assert(AdaptiveLead(s,0,3).ms>0&&AdaptiveLead(s,0,3).ms<3);
}
''',encoding="utf-8")
print("Adaptive prediction, background fit, and spare-slot LateWarp enabled.")
