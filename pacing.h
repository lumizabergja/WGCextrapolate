#pragma once
#include <algorithm>
#include <cmath>
struct Pacing {
    double step,deadline{},anchor{},interval{};
    explicit Pacing(int target):step(1.0/target){}
    bool accept(double now){
        interval=now-anchor;
        bool valid=anchor>0 && interval>0.0005 && interval<=0.100;
        anchor=now;
        if(!valid) interval=0;
        return valid;
    }
    float fraction(double now) const {
        double age=now-anchor;
        if(interval<=0||age<=0||age>std::min(0.050,interval*1.5)) return 0;
        return float(std::min(1.5,age/interval));
    }
    // Preserve the long-term slot budget while smoothing the gap after an early real.
    double nextPrediction{}, spacing{};
    int remaining{};
    double wakeTime(bool fresh) const {
        if(fresh) return 0;
        return nextPrediction>0 ? nextPrediction : deadline;
    }
    bool due(double now,bool fresh) const {
        return now>=wakeTime(fresh);
    }
    void advance(double now,bool real=false){
        if(real && interval>=step*1.5 && interval<=0.050 && now-anchor<step &&
           deadline>=now-step && deadline<=now+step+1e-8){
            int slots=std::max(1,int(std::floor((anchor+interval-deadline)/step+.5)));
            remaining=slots-1;
            spacing=(anchor+interval-now)/slots;
            nextPrediction=now+spacing;
            if(!remaining) nextPrediction+=step*.15;
        }else if(!real && remaining>0){
            nextPrediction+=spacing;
            if(!--remaining) nextPrediction+=step*.15;
        }else{
            remaining=0;
            nextPrediction=0;
        }
        // Bound slot debt when real captures arrive faster than the target.
        deadline=std::min(deadline+step,now+2*step);
        if(deadline<=now){
            deadline=now+step;
            remaining=0;
            nextPrediction=0;
        }
        if(nextPrediction>0)
            nextPrediction=std::max({nextPrediction,deadline-step,now+step*.5});
    }
};
