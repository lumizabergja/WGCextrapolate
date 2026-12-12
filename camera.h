#pragma once
#include <algorithm>
#include <cstdint>
struct Counts { uint32_t x{},y{}; };
struct Options { unsigned mask{}; float sens=1.5f; int radius=20; bool mouse=false; };
struct Correction {float x{},y{},oldX{},oldY{};};
inline Correction correction(Counts prev,Counts base,Counts live,float sens,double age,double lead){
    auto delta=[](uint32_t a,uint32_t b){return float(int32_t(a-b));};
    float k=sens*.022f*.01745329252f;
    float gain=1.f+float(std::clamp(lead/std::max(.002,age),0.,.35));
    auto limit=[](float a){return std::clamp(a,-.065f,.065f);};
    return {limit(delta(live.x,base.x)*k*gain),limit(delta(live.y,base.y)*k*gain),
            limit(delta(base.x,prev.x)*k),limit(delta(base.y,prev.y)*k)};
}
