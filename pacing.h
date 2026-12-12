#pragma once
#include <algorithm>
#include <cmath>
#include <array>
struct Pacing {
    double step,deadline{},anchor{},interval{};
    // Seconds throughout. Use the last actual interval for image extrapolation
    // and a trimmed mean for output scheduling, so one late grab cannot pull
    // subsequent targets off cadence.
    std::array<double,7> gaps{};
    int count{},head{};
    double period{},jitter{},compute{},tail{},mean{},filtered{};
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
    // A discarded launch still consumed GPU time. The later time at which
    // we collect its event says nothing about when the kernel finished.
    void observeCancelled(double gpu){
        if(!std::isfinite(gpu)||gpu<=0)return;
        double sample=std::min(gpu,step*.45);
        tail=std::max(sample,tail*.94);
        if(sample>compute)compute+=(sample-compute)*.18;
    }
    double lead()const{return std::min(.32*step,compute);}
    bool saturated()const{return count>=4&&mean<step*.98&&period<step*.98&&interval<step;}
    bool atTarget()const{
        // Keep a fresh reference image when the game supplies every slot.
        // Use the full window to distinguish e.g. 319 FPS from 320 FPS.
        return count==7 && mean<=step+.0000005 && jitter<step*.08 &&
               interval<=step*1.08 && remaining==0;
    }
    double safety()const{
        return std::min(step*.44,std::max(.00040,tail+.00009+std::min(jitter,step*.18)));
    }
    double resume()const{
        return anchor+period+std::min(step*.95,step*.30+2.5*jitter);
    }
    bool reserved(double targetTime)const{
        return interval>0 && targetTime>=anchor+period-safety() && targetTime<resume();
    }
    struct Plan {double issue,show;bool held;};
    Plan plan(double now)const{
        double nominal=wakeTime(false);
        double show=std::max(nominal,now);
        // Late DXGI admission can consume the entire prediction lead.
        if(reserved(show)||reserved(std::max(show,now+compute)))
            return {resume(),resume(),true};
        return {nominal-lead(),show,false};
    }
    bool accept(double now){
        double previous=interval;
        interval=now-anchor;
        bool valid=anchor>0 && interval>0.0005 && interval<=0.100;
        anchor=now;
        if(!valid){
            interval=period=filtered=mean=jitter=0;
            count=head=remaining=0;
            nextPrediction=0;
        }else{
            // An isolated hitch cannot reset the window. Two similar gaps
            // far from the old cadence can start a new window immediately.
            double limit=std::max(.125*period,4.0*jitter+.00008);
            double a=previous-period,b=interval-period;
            if(count>=4 && ((a>limit&&b>limit)||(a<-limit&&b<-limit)) &&
               std::abs(previous-interval)<=.12*std::min(previous,interval)){
                gaps[0]=previous;
                head=count=1;
                deadline=now;
            }
            gaps[head]=interval;
            head=(head+1)%7;
            count=std::min(count+1,7);
            double prior=filtered,spread=jitter;
            period=median(gaps,count);
            std::array<double,7> deviations{};
            double sum=0;
            for(int i=0;i<count;i++){
                sum+=gaps[i];
                deviations[i]=std::abs(gaps[i]-period);
            }
            mean=sum/count;
            jitter=median(deviations,count);
            if(count==7){
                auto [low,high]=std::minmax_element(gaps.begin(),gaps.end());
                double robust=(sum-*low-*high)/5.;
                // Smooth random variation, but let coherent changes through.
                if(std::abs(robust-prior)<std::max(.00008,2.*spread)){
                    period=prior+.10*(robust-prior);
                }else period=robust;
                jitter=std::max(jitter,spread*.92);
            }
            // Keep the base estimate independent of a one-step forecast.
            filtered=period;
            if(count>=4){
                auto past=[&](int n){return gaps[(head+6-n)%7];};
                double c=past(2),d=past(3);
                double delta=interval-previous;
                double span=std::max({interval,previous,c,d})-std::min({interval,previous,c,d});
                if(span<1e-8||std::abs(period-interval)>2*span+.00002){
                    // Recently settled at a new cadence, including small shifts.
                    filtered=period=(interval+previous+c)/3;
                }else if(std::abs(delta)>1e-8){
                    // Extrapolate a coherent ramp for at most one interval.
                    double lo=std::min({delta,previous-c,c-d});
                    double hi=std::max({delta,previous-c,c-d});
                    if(lo*hi>0 && std::max(std::abs(lo),std::abs(hi))<
                                      3.*std::min(std::abs(lo),std::abs(hi))){
                        double trend=std::clamp((interval-c)*.5,-.2*interval,.2*interval);
                        period=interval+trend;
                        if(count>=5&&(d-past(4))*delta>0)filtered=interval;
                    }
                }
            }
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
        // Reset stale slot debt before distributing this interval. Otherwise
        // the first usable pair after a stall inherits a misaligned grid.
        if(real && deadline<=now-step+1e-9)
            deadline=now;
        if(real && period>=step-1e-9 && period<=0.050 && now-anchor<step &&
           deadline>=now-step && deadline<=now+step+1e-8){
            // Break exact half-slot ties consistently despite floating point noise.
            int slots=std::max(1,int(std::floor((anchor+period-deadline+1e-9)/step+.5)));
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
        deadline=std::min(deadline+step,now+2*step+std::min(3*step,6*jitter));
        if(deadline<=now){
            deadline=now+step;
            remaining=0;
            nextPrediction=0;
        }
        if(nextPrediction>0)
            nextPrediction=std::max({nextPrediction,deadline-step,now+step*.5});
    }
};
