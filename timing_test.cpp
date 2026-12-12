#include "pacing.h"
#include <cassert>
#include <cstdio>
#include <vector>
#include <random>

// Deterministic CPU simulation. The input is a sequence of available capture
// timestamps. Assume immediate DXGI admission, timely wakes, no capture loss
// and a fixed prediction cost. A real arrival wins even during generation.
struct Result {
    int real{},predictions{},near{},cancelled{},reference{},skipped{};
    double shortest=1.0,longest=0;
};
template<class Clock>
Result simulate(const std::vector<double>& times,double cost,int target=320,int warm=0){
    Clock p(target);
    Result r;
    double busy=0,previous=0;
    int valid=0;
    p.deadline=times.front();
    for(int i=0;i+1<int(times.size());++i){
        double now=times[i],arrival=times[i+1];
        assert(now<arrival && p.due(now,true));
        bool record=i>=warm;
        bool continuous=p.accept(now);
        p.advance(now,true);
        if(record)++r.real;
        auto sample=[&](double t){
            if(previous&&record){
                assert(t>previous);
                r.longest=std::max(r.longest,t-previous);
                r.shortest=std::min(r.shortest,t-previous);
            }
            previous=t;
        };
        sample(now);
        auto collect=[&]{
            if(busy && busy<=now){
                if constexpr(requires{p.observeCancelled(cost);})p.observeCancelled(cost);
                busy=0;
            }
        };
        collect();
        if(p.saturated()){
            if(record)++r.skipped;
            valid=0;
            continue;
        }
        if constexpr(requires{p.atTarget();}){
            if(p.atTarget()){
                if(record)++r.reference;
                valid=1;
                continue;
            }
        }
        valid=continuous?std::min(2,valid+1):1;
        if(valid<2)continue;
        for(int n=0;now<arrival;++n){
            assert(n<128);
            if(busy>now){
                now=busy;
                if(now>=arrival)break;
            }
            collect();
            auto plan=p.plan(now);
            if(plan.issue>=arrival)break;
            now=std::max(now,plan.issue);
            if(plan.held)continue;
            plan=p.plan(now);
            if(plan.held)continue;
            if(!p.fraction(plan.show))break;
            double finish=now+cost;
            double done=std::max(plan.show,finish);
            if(done>=arrival || p.reserved(done) || !p.fraction(done)){
                if(record)++r.cancelled;
                busy=finish;
                if(done>=arrival||!p.fraction(done))break;
                now=done;
                continue;
            }
            now=done;
            assert(!p.reserved(now) && p.fraction(now)>0 && p.fraction(now)<=1.5f);
            sample(now);
            if(record){
                if(arrival-now<.0004-1e-9)++r.near;
                ++r.predictions;
            }
            p.advance(now,false);
            p.observe(cost,cost);
        }
    }
    return r;
}
std::vector<double> steady(int hz,int seconds){
    std::vector<double> times;
    for(int i=0;i<=hz*seconds;i++)times.push_back(1+i/double(hz));
    return times;
}
std::vector<double> varying(int hz,int seconds,unsigned seed){
    std::mt19937 rng(seed);
    std::vector<double> times{1.};
    for(int i=0;i<hz*seconds;i++)
        times.push_back(times.back()+1./hz+(int(rng()%3001)-1500)*1e-6);
    return times;
}
#ifndef TIMING_HARNESS
#include <fstream>
void checkSteady(const Result& r,int hz,int target,int seconds){
    assert(r.real==seconds*hz);
    assert(r.predictions==seconds*std::max(0,target-hz));
    assert(!r.near&&!r.cancelled);
    if(hz<=target){
        // An odd ratio may put an extra submission between only some
        // captures. Never postpone a real submission to even out the gaps.
        assert(r.shortest>=.5/target-1e-8 && r.longest<=2./target+1e-8);
    }
    if(hz==target)assert(r.reference==r.real);
}
void transitions(){
    for(int from=25;from<=320;++from){
        for(int to=25;to<=320;to++){
            Pacing p(320);
            double t=1;
            p.accept(t);
            for(int j=0;j<12;j++)p.accept(t+=1./from);
            p.accept(t+=1./to);
            assert(std::abs(p.period-1./from)<1e-9);
            for(int j=2;j<=7;j++){
                p.accept(t+=1./to);
                if(j==2&&std::abs(1./to-1./from)>.13/from)
                    assert(std::abs(p.period-1./to)<1e-9);
            }
            assert(std::abs(p.period-1./to)<1e-9);
        }
    }
    // Continuous changes, sharp jumps and an interrupted capture session.
    std::vector<double> trace{1.};
    for(int round=0;round<4;round++){
        for(int hz=25;hz<=320;hz++)trace.push_back(trace.back()+1./hz);
        for(int hz=320;hz>=25;hz--)trace.push_back(trace.back()+1./hz);
        for(int hz:{320,25,144,31,271,72,320,60,25,319}){
            for(int j=0;j<20;++j)trace.push_back(trace.back()+1./hz);
        }
        trace.push_back(trace.back()+.150);
    }
    auto fast=simulate<Pacing>(trace,.00020);
    auto slow=simulate<Pacing>(trace,.004);
    assert(fast.real==int(trace.size())-1&&slow.real==fast.real);
    assert(fast.predictions>4000&&slow.predictions<fast.predictions&&slow.cancelled>0);
    printf("Variable rates: %d real, %d generated. 4 ms overload: %d real, %d generated.\n",
           fast.real,fast.predictions,slow.real,slow.predictions);
}
void guards(){
    Pacing p(320);
    for(double t:steady(60,1))p.accept(t);
    double initial=p.safety(),lead=p.lead();
    p.observeCancelled(.00088);
    assert(p.safety()>initial&&p.lead()>lead);
    p.observe(.2,.4);
    assert(p.lead()<=p.step*.32&&p.safety()<=p.step*.44);
    p.deadline=p.anchor+p.period-p.safety()-.0001;
    auto early=p.plan(p.deadline-.002);
    auto late=p.plan(p.deadline);
    assert(!early.held&&late.held&&late.issue>p.deadline);
    assert(!p.accept(3.0)&&!p.count&&!p.reserved(3.0005)&&!p.fraction(3.001));
    assert(p.accept(3.04)&&p.fraction(3.08)>.99f&&!p.fraction(3.091));
    assert(!p.accept(3.04));
    auto over=simulate<Pacing>(steady(400,3),.0002,320,400);
    assert(over.real==800&&over.skipped==800&&!over.predictions);
}
int main(){
    std::ofstream csv("Pacing-Simulation.csv");
    if(!csv)return 1;
    csv<<"game_fps,target_fps,steady_seconds,steady_real,steady_generated,steady_shortest_gap_us,"
          "steady_longest_gap_us,jitter_trace_real,jitter_trace_generated,jitter_within_400us,"
          "jitter_cancelled\n";
    int pairs=0,close=0,drops=0,generated=0;
    for(int hz=25;hz<=320;hz++){
        auto shortTrace=steady(hz,3);
        for(int target=25;target<=320;++target){
            checkSteady(simulate<Pacing>(shortTrace,.0002,target,hz),hz,target,2);
            ++pairs;
        }
        auto fixed=simulate<Pacing>(steady(hz,11),.0002,320,hz);
        checkSteady(fixed,hz,320,10);
        auto noisy=simulate<Pacing>(varying(hz,60,1937),.0002);
        assert(noisy.real==60*hz);
        assert(noisy.real+noisy.predictions>=60*310&&noisy.real+noisy.predictions<=60*330);
        generated+=noisy.predictions;
        close+=noisy.near;
        drops+=noisy.cancelled;
        csv<<hz<<",320,10,"<<fixed.real<<','<<fixed.predictions<<','
           <<std::lround(fixed.shortest*1.e6)<<','<<std::lround(fixed.longest*1.e6)<<','
           <<noisy.real<<','<<noisy.predictions<<','<<noisy.near<<','<<noisy.cancelled<<'\n';
    }
    csv.close();
    if(!csv)return 1;
    assert(pairs==87616);
    printf("CPU pacing simulation passed %d steady pairs, 296 long runs targeting 320.\n",pairs);
    printf("296 jitter traces: %d generated, %d within 400 us, %d cancelled.\n",generated,close,drops);
    guards();
    transitions();
    return 0;
}
#endif
