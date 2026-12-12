#pragma once
#include <algorithm>
// Display time advances even when capture and mouse are both idle.
struct OutputClock {
    double step,deadline;
    OutputClock(int target,double now):step(1./target),deadline(now){}
    void advance(double now){
        deadline+=step;
        if(deadline<=now) deadline=now+step;
    }
};
// Accumulate motion in the predicted image. Stop extrapolating object velocity
// after 1.5 intervals (maximum 50 ms) while keeping mouse response live.
struct SceneTime {
    double applied=0;
    float advance(double elapsed,double interval,bool reset){
        if(reset) applied=0;
        double total=interval>0?std::clamp(elapsed/interval,0.,std::min(1.5,.05/interval)):0;
        double delta=std::max(0.,total-applied);
        applied+=delta;
        return float(delta);
    }
};
