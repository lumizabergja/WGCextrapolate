#pragma once
#include <array>
#include <algorithm>
#include <cmath>
#include <atomic>

// Fixed storage for exact nearest-rank timing statistics in microseconds.
// Only the presenter writes the samples. Publish small integer snapshots.
struct Distribution {
    std::array<int,512> us{};
    unsigned count{},cursor{};
    void add(double seconds){
        if(seconds<0||!std::isfinite(seconds))return;
        us[cursor]=int(std::min(1000.,seconds)*1.e6+.5);
        cursor=(cursor+1)%us.size();
        if(count<us.size())++count;
    }
    int quantile(unsigned percent)const{
        if(!count||percent==0||percent>100)return -1;
        auto copy=us;
        unsigned index=std::min(count-1,(count*percent+99)/100-1);
        std::nth_element(copy.begin(),copy.begin()+index,copy.begin()+count);
        return copy[index];
    }
};
struct Published {
    std::atomic<int> submit50{-1},submit95{-1},returned95{-1},analyze95{-1},prediction95{-1};
    std::atomic<int> real{},gen{},avoided{},cancelled{},unprepared{},samples{},reference{},dropped95{-1};
    std::atomic<int> rejected{},stationary{},wide{},dxgiMiss{};
    void clear(){
        submit50=submit95=returned95=analyze95=prediction95=-1;
        real=gen=avoided=cancelled=unprepared=samples=reference=0;
        dropped95=-1;
        rejected=stationary=wide=dxgiMiss=0;
    }
};
struct Measurements {
    Distribution submitted,returned,analysis,warp,dropped;
    int real{},gen{},avoided{},cancelled{},unprepared{},reference{};
    int rejected{},stationary{},wide{},dxgiMiss{};
    double epoch{};
    void publish(Published& pub,double now,bool final=false){
        double dt=now-epoch;
        if(!final&&dt<1)return;
        if(dt>=.25){
            pub.real=int(real/dt+.5);
            pub.gen=int(gen/dt+.5);
        }
        pub.avoided=avoided;pub.cancelled=cancelled;pub.unprepared=unprepared;
        pub.dropped95=dropped.quantile(95);
        pub.reference=reference;
        pub.rejected=rejected;pub.stationary=stationary;pub.wide=wide;pub.dxgiMiss=dxgiMiss;
        pub.submit50=submitted.quantile(50);pub.submit95=submitted.quantile(95);
        pub.returned95=returned.quantile(95);
        pub.analyze95=analysis.quantile(95);pub.prediction95=warp.quantile(95);
        pub.samples=int(submitted.count);
        epoch=now;real=gen=0;
    }
};
