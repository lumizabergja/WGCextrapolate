#include "autonomous.h"
#include <cstdio>
#include "camera.h"
#include "pacing.h"
#include <cassert>
int main(){
    Pacing p(320);
    p.deadline=1+p.step;
    assert(!p.due(1.001,false) && p.due(1.001,true));
    p.advance(1.001);
    assert(!p.due(1.002,true));
    assert(p.due(1.004,true) && !p.due(1.004,false));
    assert(p.due(1.007,false));
    int real=0,generated=0;
    p.deadline=1;
    for(int i=0;i<320;i++){
        double now=1+i/320.;
        if(now+1e-9>=1+real/60.){
            p.accept(1+real/60.);
            ++real;
        }else if(p.fraction(now)>0) ++generated;
        p.advance(now);
    }
    assert(real==60 && generated==255); // first pair needs one warm-up interval
    assert(p.fraction(2.1)==0);
    assert(!p.accept(2.5));
    assert(p.accept(2.51));
    assert(p.fraction(2.515)>.49 && p.fraction(2.515)<.51);
    p.advance(3);
    assert(p.deadline>3 && p.deadline<3.004);

    for(int hz:{60,64,80,100,120,160,240,320,400}){
        Pacing q(320);
        q.deadline=1+q.step;
        q.accept(1);
        int n=0,count=0;
        double last=1;
        for(int i=1;i<=1000000;i++){
            double t=1+i*.00001;
            int frame=int((t-1)*hz+1e-8);
            bool fresh=frame>n;
            if(!q.due(t,fresh)) continue;
            if(fresh){
                n=frame;
                q.accept(1+n/double(hz));
                if(hz<=160) assert(t-q.anchor<.00002);
            }else if(!q.fraction(t)) continue;
            if(t>2 && hz==60) assert(t-last<.0034);
            q.advance(t,fresh);
            last=t;
            ++count;
        }
        assert(count>=3194 && count<=3201);
    }

    Pacing single(320);
    single.deadline=1+single.step;
    MouseClock m;
    assert(!m.pending({}));
    assert(m.pending({1,0}) && m.due(single.deadline,single.step)<=1.001);
    int draws=0;
    for(int i=1;i<=1000;++i){
        double now=1+i*.001;
        Counts live{unsigned(i),0};
        assert(single.fraction(now)==0);
        if(m.pending(live) && now>=std::min(single.wakeTime(false),m.due(single.deadline,single.step))){
            m.sent(live,now,false);
            assert(!m.pending(live));
            single.advance(now);
            ++draws;
        }
    }
    assert(draws>=319 && draws<=321);
    assert(m.pending({0,0}));
    m.sent({},2.1,true);
    assert(m.pending({}));
    m.sent({},2.11,false);
    assert(!m.pending({}));
    // Continuous 1000 Hz input with real frames and with a frozen capture.

for(int hz:{60,64,100,120,160,0}){
 Pacing p(320);p.deadline=1+p.step;MouseClock m;
 int last=0,real=0,draws=0,noFlow=0;
 double first=0;
 for(int i=1;i<=100000;i++){
   double t=1+i*.00001;
   int frame=i*hz/100000;
   bool fresh=frame>last;
   Counts live{unsigned(i/100),0};
   bool input=m.pending(live);
   double wake=p.wakeTime(fresh);
   if(input&&!fresh)wake=std::min(wake,m.due(p.deadline,p.step));
   if(t<wake)continue;
   if(fresh){
     p.accept(t);last=frame;m.shown=live;m.settle=false;real++;
   }else{
     if(!input&&!p.fraction(t))continue;
     if(!p.fraction(t))++noFlow;
     if(!first)first=t;
     if(input && m.lastDraw<0 && t<p.deadline)p.deadline=t;
     m.sent(live,t,false);draws++;
   }
   p.advance(t,fresh);
 }
 printf("%d Hz source, %d real, %d generated (%d without flow), first %.3f ms\n",hz,real,draws,noFlow,(first-1)*1000);
 assert(first<1.002 && draws+real>=318 && draws+real<=322);
}
    for(int rate:{60,240,320,500}){
        OutputClock clock(rate,0);
        SceneTime age;
        int outputs=0;
        double source=0,displacement=0;
        for(int i=0;i<200000;i++){
            double t=i*.00001;
            if(t<clock.deadline) continue;
            bool reset=t>=1 && source==0;
            if(reset)source=t;
            displacement+=age.advance(t-source,source?1./60:0,reset);
            ++outputs;
            clock.advance(t);
        }
        assert(outputs==rate*2);
        assert(std::abs(displacement-1.5)<.0001);
        clock.advance(9);
        assert(clock.deadline>9 && clock.deadline<9.02);
    }
}
