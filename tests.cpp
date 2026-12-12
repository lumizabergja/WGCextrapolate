#include "pacing.h"
#include "metrics.h"
#include <cassert>
int main(){
    Measurements m;
    Published pub;
    pub.clear();
    assert(m.submitted.quantile(95)==-1);
    for(int n=1;n<=100;n++)m.submitted.add(n*.000001);
    m.real=25;m.gen=295;
    m.dropped.add(.000381);m.reference=42;
    m.publish(pub,1.);
    assert(pub.submit50==50&&pub.submit95==95&&pub.samples==100);
    assert(pub.real==25&&pub.gen==295&&pub.prediction95==-1);
    assert(pub.dropped95==381&&pub.reference==42);
    pub.clear();
    assert(pub.dropped95==-1&&pub.reference==0);
    for(int n=0;n<512;n++)m.submitted.add(.000800);
    m.publish(pub,2.);
    assert(pub.submit95==800&&pub.samples==512);
    Pacing p(320);
    p.deadline=1+p.step;
    assert(!p.due(1.001,false) && p.due(1.001,true));
    p.advance(1.001);
    assert(p.due(1.002,true));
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

    Pacing stall(320);
    stall.accept(1);
    stall.accept(1.016);
    assert(stall.fraction(1.036)>1.24f);
    assert(stall.fraction(1.041)==0);
    stall.deadline=1.05;
    assert(stall.due(1.042,true) && !stall.due(1.042,false));
    for(int hz:{25,30,48,60,64,80,100,120,160,240,319,320,400}){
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
                assert(t-q.anchor<.00002);
            }else if(!q.fraction(t)) continue;
            if(t>2 && hz==60) assert(t-last<.0034);
            q.advance(t,fresh);
            last=t;
            ++count;
        }
        assert(n==hz*10);
        if(hz>320) assert(count==hz*10);
        else assert(count>=3200-(320+hz-1)/hz && count<=3201);
    }
}
