#pragma once
#include <algorithm>
#include <cmath>
#include <array>
struct Pacing {
    double step,deadline{},anchor{},interval{};
    // Seconds throughout. Use the last actual interval for image extrapolation
    // and a short median for output scheduling, so a late grab won't pull
    // subsequent targets off cadence.
    std::array<double,7> gaps{};
    int count{},head{};
    double period{},jitter{},compute{},tail{};
    explicit Pacing(int target):step(1.0/target),compute(std::min(.00020,step*.2)),tail(compute){}
    static double median(std::array<double,7> values,int n){
        for(int i=1;i<n;i++){
            double a=values[i];int j=i;
            while(j&&values[j-1]>a){values[j]=values[j-1];--j;}
            values[j]=a;
        }
        return .5*(values[(n-1)/2]+values[n/2]);
    }
    void observe(double gpu,double host){
        if(!std::isfinite(gpu)||!std::isfinite(host)||gpu<=0||host<=0)return;
        // A timing outlier must not reserve an entire display interval.
        double sample=std::clamp(std::max(gpu,host),.00002,step*.45);
        compute+=(sample-compute)*.18;
        tail=std::max(sample,tail*.94);
    }
    double lead()const{return std::min(.32*step,compute);}
    bool saturated()const{return count>=4&&period<step*.98&&interval<step;}
    double safety()const{
        return std::min(step*.44,std::max(.00014,tail+.00009+std::min(jitter,step*.18)));
    }
    double resume()const{
        return anchor+period+std::min(step*.58,step*.30+1.5*jitter);
    }
    bool reserved(double targetTime)const{
        return interval>0 && targetTime>=anchor+period-safety() && targetTime<resume();
    }
    struct Plan {double issue,show;bool held;};
    Plan plan(double now)const{
        double nominal=wakeTime(false);
        double show=std::max(nominal,now);
        if(reserved(show))return {resume(),resume(),true};
        return {nominal-lead(),show,false};
    }
    bool accept(double now){
        interval=now-anchor;
        bool valid=anchor>0 && interval>0.0005 && interval<=0.100;
        anchor=now;
        if(!valid){
            interval=period=jitter=0;
            count=head=remaining=0;
            nextPrediction=0;
        }else{
            gaps[head]=interval;
            head=(head+1)%7;
            count=std::min(count+1,7);
            period=median(gaps,count);
            std::array<double,7> deviations{};
            for(int i=0;i<count;i++) deviations[i]=std::abs(gaps[i]-period);
            jitter=median(deviations,count);
        }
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
        if(real && period>=step-1e-9 && period<=0.050 && now-anchor<step &&
           deadline>=now-step && deadline<=now+step+1e-8){
            int slots=std::max(1,int(std::floor((anchor+period-deadline)/step+.5)));
            remaining=slots-1;
            spacing=(anchor+period-now)/slots;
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
