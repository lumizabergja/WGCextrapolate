#include "pacing.h"
#include <cassert>
#include <cstdio>
#include <vector>
#include <random>
struct Result{int real{},predictions{},near{},cancelled{};};
template<class Clock>
Result simulate(const std::vector<double>& times,bool guarded,double cost,int target=320){
    Clock p(target);
    double now=times.front();
    p.deadline=now;
    Result r;
    for(double arrival:times){
        for(int n=0;now<arrival && p.interval>0;++n){
            assert(n<128);
            double issue=p.wakeTime(false),show=issue;
            if constexpr(requires{p.plan(now);}){
                if(guarded){
                    auto window=p.plan(now);
                    issue=window.issue;show=window.show;
                }
            }
            if(issue>=arrival)break;
            now=std::max(now,issue);
            if(p.fraction(show)==0)break;
            double done=std::max(show,now+cost);
            if(guarded && done>=arrival){r.cancelled++;break;}
            if(!guarded)done=now;
            if constexpr(requires{p.observe(cost,cost);}){
                if(guarded){
                    if(p.reserved(done)){
                        now=p.resume();continue;
                    }
                    p.observe(cost,cost);
                }
            }
            now=done;
            if(arrival-now<.0004-1e-9)r.near++;
            p.advance(now,false);r.predictions++;
        }
        now=arrival;
        assert(p.due(now,true));
        p.accept(arrival);
        p.advance(now,true);r.real++;
    }
    return r;
}
#ifndef TIMING_HARNESS
int main(){
    for(int hz:{40,60,64,80,100,120,144,160,165,200,240,300,320,400}){
        std::vector<double> times;
        for(int i=0;i<=10*hz;i++) times.push_back(1+i/double(hz));
        auto r=simulate<Pacing>(times,true,.0002);
        int count=r.real-1+r.predictions;
        printf("%3d Hz: %4d submissions in 10 s, %d close\n",hz,count,r.near);
        assert(r.real==10*hz+1);
        if(hz<=320)assert(count>=3190&&count<=3206);
        else assert(count==hz*10);
        assert(!r.near);
    }
    std::vector<double> single;
    for(int i=0;i<8;i++)single.push_back(1+.00625*i);
    single.push_back(single.back()+.007);
    auto before=simulate<Pacing>(single,false,.0002);
    auto after=simulate<Pacing>(single,true,.0002);
    assert(before.near==1 && !after.near && before.predictions==after.predictions+1);
    Pacing p(320);
    for(double t:single)p.accept(t);
    assert(std::abs(p.period-.00625)<1e-10);
    double guard=p.safety(),lead=p.lead();
    p.observe(.00078,.00080);
    assert(p.safety()>guard && p.lead()>lead);
    p.observe(.2,.4);
    assert(p.lead()<=p.step*.32 && p.safety()<=p.step*.44);
    assert(!p.accept(3.0)&&!p.count&&!p.reserved(3.0005));
    // Include frame time spikes, a pause, a rate change and a slow GPU.
    std::vector<double> trace{1.0};
    std::mt19937 rnd(19);
    for(int j=0;j<8000;j++)
        trace.push_back(trace.back()+(j%401==0?.150:(j<4000?.00625:.01250))+(int(rnd()%1101)-550)*1e-6);
    auto result=simulate<Pacing>(trace,true,.00031);
    assert(result.real==8001&&result.predictions>8000);
    auto slow=simulate<Pacing>(trace,true,.004);
    assert(slow.real==8001&&slow.cancelled>0);
}
#endif
