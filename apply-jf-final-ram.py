from pathlib import Path
root=Path("fg/source")
def sub(s,a,b):
    assert s.count(a)==1,"final anchor mismatch: "+a[:160]
    return s.replace(a,b,1)
def edit(n,f):
    p=root/n;p.write_text(f(p.read_text(encoding="utf-8")),encoding="utf-8")

# Fixed, single-writer atomic ring. The release of a completed sequence
# is the publication point. All slot fields are atomic so a wrap race
# cannot create a C++ data race; rechecking the sequence rejects torn data.
(root/"jf_atomic_mouse_ring.h").write_text(r'''#pragma once
#include <array>
#include <atomic>
#include <cstdint>
#include <algorithm>
namespace jf {
struct RawSample{long long t;int dx,dy;bool held;};
template<std::size_t Capacity> class RawRing {
    static_assert(Capacity>0);
    struct Slot {
        std::atomic<std::uint64_t> seq{0};
        std::atomic<long long> t{0};
        std::atomic<int> dx{0},dy{0};
        std::atomic<bool> held{false};
    };
    std::array<Slot,Capacity> slots_{};
    std::atomic<std::uint64_t> end_{0},floor_{0};
public:
    static_assert(std::atomic<std::uint64_t>::is_always_lock_free);
    static_assert(std::atomic<int>::is_always_lock_free);
    static_assert(std::atomic<long long>::is_always_lock_free);
    static_assert(std::atomic<bool>::is_always_lock_free);
    struct View{std::uint64_t begin,end;};
    void Push(RawSample s) noexcept {
        const auto n=end_.load(std::memory_order_relaxed);
        auto& p=slots_[n%Capacity];
        // Sequentially consistent slot publication and readback prevent
        // observing new payload while seeing the previous sequence twice.
        p.seq.store(0);p.t.store(s.t);p.dx.store(s.dx);p.dy.store(s.dy);p.held.store(s.held);
        p.seq.store(n+1);end_.store(n+1,std::memory_order_release);
    }
    View Snapshot()const noexcept{
        const auto e=end_.load(std::memory_order_acquire);
        return {std::min(e,std::max(floor_.load(std::memory_order_acquire),e>Capacity?e-Capacity:0)),e};
    }
    void Clear() noexcept{floor_.store(end_.load(std::memory_order_acquire),std::memory_order_release);}
    bool Read(std::uint64_t n,RawSample& s)const noexcept{
        const auto& p=slots_[n%Capacity];
        if(p.seq.load()!=n+1)return false;
        s={p.t.load(),p.dx.load(),p.dy.load(),p.held.load()};
        return p.seq.load()==n+1;
    }
};
}
''',encoding="utf-8")
def mouse(s):
    s=sub(s,'#include "jf_prediction.h"','#include "jf_prediction.h"\n#include "jf_atomic_mouse_ring.h"')
    s=sub(s,"struct Sample { LONGLONG t; int dx, dy; bool held; };","using Sample=jf::RawSample;")
    s=sub(s,"std::vector<Sample> ring(kRing); size_t head = 0, used = 0;","jf::RawRing<kRing> ring;")
    s=sub(s,"std::mutex mu;                              // guards everything below","std::mutex mu; // calibration only; raw input publication never acquires this lock")
    s=sub(s,"void Push(const Sample& s) { ring[head] = s; head = (head + 1) % kRing; used = std::min(used + 1, kRing); }","void Push(const Sample& s) { ring.Push(s); }")
    s=sub(s,"void Clear() { head = used = 0; obs.clear();","void Clear() { ring.Clear(); obs.clear();")
    s=sub(s,"                std::lock_guard<std::mutex> lk(mu);\n                Push({ Qpc(),","                Push({ Qpc(),")
    a=s.index("void Sum(LONGLONG a, LONGLONG b, double c[2][2])")
    b=s.index("\n// Least squares",a)
    s=s[:a]+'''bool Sum(LONGLONG a,LONGLONG b,double c[2][2],jf::RawRing<kRing>::View view){
    c[0][0]=c[0][1]=c[1][0]=c[1][1]=0;
    auto lo=view.begin,hi=view.end;
    Sample sample{};
    while(lo<hi){
        const auto mid=lo+(hi-lo)/2;
        if(!ring.Read(mid,sample))return false;
        if(sample.t<=a)lo=mid+1;else hi=mid;
    }
    for(auto i=lo;i<view.end;++i){
        if(!ring.Read(i,sample))return false;
        if(sample.t>b)break;
        c[sample.held][0]+=sample.dx;c[sample.held][1]+=sample.dy;
    }
    return true;
}
bool Sum(LONGLONG a,LONGLONG b,double c[2][2]){return Sum(a,b,c,ring.Snapshot());}
'''+s[b:]
    a=s.index("std::vector<Sample> Snapshot(){")
    b=s.index("\nvoid Publish",a)
    s=s[:a]+'''bool Snapshot(std::vector<Sample>& result){
    result.clear();
    const auto view=ring.Snapshot();
    for(auto i=view.begin;i<view.end;++i){
        Sample q{};
        if(!ring.Read(i,q)){result.clear();return false;}
        result.push_back(q);
    }
    return true;
}
std::vector<Sample> Snapshot(){
    std::vector<Sample> result;result.reserve(kRing);Snapshot(result);return result;
}
'''+s[b:]
    s=sub(s,"void FitWorker(){\n    for(;;){\n        std::vector<Obs> observations;std::vector<Sample> samples;unsigned long long epoch=0;",
      """void FitWorker(){
    std::vector<Obs> observations;observations.reserve(kObs+1);
    std::vector<Sample> samples;samples.reserve(kRing);
    for(;;){
        unsigned long long epoch=0;""")
    s=sub(s,"fitRequested=false;epoch=fitEpoch;observations=obs;samples=Snapshot();\n        }\n        auto result=CalculateFit(observations,samples);",
      """fitRequested=false;epoch=fitEpoch;observations=obs;
        }
        if(!Snapshot(samples))continue;
        auto result=CalculateFit(observations,samples);""")
    s=sub(s,"    MouseReset();fitThread=std::thread(FitWorker);th = std::thread(Thread);",
      """    MouseReset();
    {std::lock_guard<std::mutex> lk(mu);obs.reserve(kObs+1);}
    fitThread=std::thread(FitWorker);th = std::thread(Thread);""")
    s=sub(s,"    double c[2][2]; Sum(t_frame - (LONGLONG)(anchorDelay * QpcFreq() / 1000.0), t_now, c);",
      """    const auto view=ring.Snapshot();
    double c[2][2];
    if(!Sum(t_frame - (LONGLONG)(anchorDelay * QpcFreq() / 1000.0),t_now,c,view))return false;""")
    s=sub(s,"if(predictionCap>0&&used>=4){","if(predictionCap>0&&view.end-view.begin>=4){")
    s=sub(s,"            const auto& q=ring[(head+kRing-4+i)%kRing];",
      """            Sample q{};
            if(!ring.Read(view.end-4+i,q))return true; // actual counts still valid""")
    return s
edit("jf_mouse.cpp",mouse)

# Store only four completed motion-pair medians, not full images. Predict
# modest coherent acceleration, never amplify a reversal or missing pair.
(root/"jf_ram_history.h").write_text(r'''#pragma once
#include <array>
#include <algorithm>
#include <cmath>
namespace jf {
class MotionHistory {
    struct Pair{long long a{},b{};float x{},y{};};
    std::array<Pair,4> p_{};
    unsigned size_=0;
public:
    void Clear(){size_=0;}
    void Add(long long a,long long b,float x,float y){
        if(a<=0||b<=a||!std::isfinite(x)||!std::isfinite(y)){Clear();return;}
        if(size_&&b<=p_[size_-1].b)return;
        if(size_&&a!=p_[size_-1].b)Clear();
        if(size_==4){for(unsigned i=1;i<4;++i)p_[i-1]=p_[i];--size_;}
        p_[size_++]={a,b,x,y};
    }
    float Scale(long long a,long long b)const{
        if(size_<3||p_[size_-1].a!=a||p_[size_-1].b!=b)return 1.f;
        const double dt=double(b-a);
        double v[4]{},vx[4]{},vy[4]{};
        for(unsigned i=0;i<size_;++i){
            const double span=double(p_[i].b-p_[i].a),norm=dt/span;
            if(norm<.5||norm>2.)return 1.f;
            vx[i]=p_[i].x*norm;vy[i]=p_[i].y*norm;v[i]=std::hypot(vx[i],vy[i]);
            if(v[i]<.75)return 1.f;
            if(i&&(vx[i]*vx[i-1]+vy[i]*vy[i-1])/(v[i]*v[i-1])<.97)return 1.f;
        }
        const auto n=size_-1;
        const double r0=v[n-1]/v[n-2],r1=v[n]/v[n-1];
        if(r0<.8||r0>1.2||r1<.8||r1>1.2||(r0-1.)*(r1-1.)<=0||std::abs(r0-r1)>.08)return 1.f;
        return float(std::clamp(1.+.25*((r0+r1)*.5-1.),.95,1.05));
    }
};
}
''',encoding="utf-8")
def main(s):
    s='#include "jf_ram_history.h"\n'+s
    s=sub(s,"            jf::IntelPredict intelPredict(v130WarpEnabled_);",
      "            jf::IntelPredict intelPredict(v130WarpEnabled_);\n            jf::MotionHistory ramHistory;")
    s=sub(s,"                    if(jfValid[i])intelPredict.Submit(jfT0[i],jfT1[i],vectors);",
      """                    if(jfValid[i]){
                        ramHistory.Add(jfT0[i],jfT1[i],jfMedianX[i],jfMedianY[i]);
                        intelPredict.Submit(jfT0[i],jfT1[i],vectors);
                    }""")
    s=sub(s,"intelScale[color]=intelPredict.Scale(previousTime,latestTime);",
      """intelScale[color]=intelPredict.Scale(previousTime,latestTime);
                                if(intelScale[color]==1.f)intelScale[color]=ramHistory.Scale(previousTime,latestTime);""")
    s=sub(s,"jfValid[0]=jfValid[1]=false;jfT0[0]","ramHistory.Clear();jfValid[0]=jfValid[1]=false;jfT0[0]")
    return s
edit("main.cpp",main)

# Avoid an unbounded wait in the auxiliary GPU worker at stop/device loss.
# Nonblocking map polling stays off the render thread. No stale job is used.
def intel(s):
    s=sub(s,"if(SUCCEEDED(ctx->Map(staging.Get(),0,D3D11_MAP_READ,0,&mapped))){",
      """HRESULT mappedHr=E_FAIL;
                    for(unsigned retry=0;retry<8;++retry){
                        {std::lock_guard<std::mutex> l(mutex_);if(stop_)break;}
                        mappedHr=ctx->Map(staging.Get(),0,D3D11_MAP_READ,D3D11_MAP_FLAG_DO_NOT_WAIT,&mapped);
                        if(mappedHr!=DXGI_ERROR_WAS_STILL_DRAWING)break;
                        Sleep(1);
                    }
                    if(SUCCEEDED(mappedHr)){""")
    # Do not reuse staging until the previous copy completes: the D3D11
    # immediate context queues operations in order; no mapped staging on failure.
    return s
edit("jf_intel_predict.h",intel)

Path("fg/tests/jf_final_ram.cpp").write_text(r'''#include "../source/jf_atomic_mouse_ring.h"
#include "../source/jf_ram_history.h"
#include <cassert>
#include <thread>
#include <atomic>
int main(){
 jf::RawRing<8> r;for(int i=0;i<12;++i)r.Push({i,i,-i,bool(i&1)});
 auto v=r.Snapshot();assert(v.begin==4&&v.end==12);
 jf::RawSample s{};assert(!r.Read(0,s));assert(r.Read(11,s)&&s.t==11&&s.dx==11&&s.dy==-11&&s.held);
 r.Clear();assert(r.Snapshot().begin==r.Snapshot().end);
 jf::RawRing<1024> live;std::atomic<bool> done=false;
 std::thread producer([&]{for(int i=0;i<100000;++i)live.Push({i,i,-i,bool(i&1)});done=true;});
 while(!done){auto view=live.Snapshot();for(auto i=view.begin;i<view.end;++i)if(live.Read(i,s))assert(s.t==s.dx&&s.dy==-s.dx&&s.held==bool(s.dx&1));}
 producer.join();
 jf::MotionHistory h;
 h.Add(1,11,10,0);h.Add(11,21,11,0);assert(h.Scale(11,21)==1.f);
 h.Add(21,31,12.1f,0);assert(h.Scale(21,31)>1.f&&h.Scale(21,31)<=1.05f);
 h.Add(31,41,-13,0);assert(h.Scale(31,41)==1.f);
 h.Add(51,61,13,0);assert(h.Scale(51,61)==1.f);
 h.Clear();assert(h.Scale(51,61)==1.f);
}
''',encoding="utf-8")
print("Final RAM history, lock-free raw input ring, preallocated calibration and bounded auxiliary map polling.")
