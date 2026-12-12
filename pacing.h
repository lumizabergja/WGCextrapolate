#pragma once
#include <algorithm>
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
        if(interval<=0||age<=0||age>std::min(0.050,interval*1.15)) return 0;
        return float(std::min(1.0,age/interval));
    }
    bool due(double now,bool fresh) const {
        return now>=deadline || (fresh && deadline-now<=step);
    }
    void advance(double now){
        deadline+=step;
        if(deadline<=now) deadline=now+step;
    }
};
