#pragma once
#include <algorithm>
#include <cmath>
#include <cstdint>
namespace fg {
struct V2 { double x=0,y=0; V2 operator+(V2 b)const{return{x+b.x,y+b.y};} V2 operator-(V2 b)const{return{x-b.x,y-b.y};} V2 operator*(double s)const{return{x*s,y*s};} };
inline V2 predict(V2 backward,V2 pastCamera,V2 liveCamera,double age,double pair){
    double a=pair>0?std::clamp(age/pair,0.0,2.0):0.0;
    return (backward*(-1.0)-pastCamera)*a+liveCamera;
}
inline V2 camera(V2 pixel,V2 center,double f,V2 radians){
    if(f<=0)return{};
    double x=(pixel.x-center.x)/f,y=(pixel.y-center.y)/f;
    return {f*(-(1+x*x)*radians.x+x*y*radians.y),f*(x*y*radians.x-(1+y*y)*radians.y)};
}
inline int64_t deadline(int64_t start,uint64_t tick,uint32_t hz){return start+int64_t(tick/hz)*1000000000LL+int64_t(tick%hz)*1000000000LL/hz;}
inline uint64_t nextTick(int64_t start,int64_t now,uint32_t hz){if(now<start)return 0;auto d=uint64_t(now-start);return d/1000000000ULL*hz+((d%1000000000ULL)*hz)/1000000000ULL+1;}
}
