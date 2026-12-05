#include "frame_warp.hpp"
#include <cassert>
#include <iostream>
#include <limits>
int main(){
    fg::Frame f{};
    auto backend=+[](void* p,const fg::Frame&) noexcept { ++*static_cast<int*>(p); return true; };
    int calls=0;
    using fg::Result;
    assert(fg::record_warp(false,backend,&calls,f)==Result::disabled);
    assert(fg::record_warp(true,nullptr,&calls,f)==Result::missing_backend);
    assert(fg::record_warp(true,backend,&calls,f)==Result::missing_resources);
    f.device=1; f.command_buffer=2;
    f.color={3,13,1920,1080}; f.hudless={4,14,1920,1080}; f.ui={5,15,1920,1080};
    f.depth={6,16,1920,1080}; f.motion={7,17,1920,1080}; f.output={8,18,1920,1080};
    assert(fg::record_warp(true,backend,&calls,f)==Result::invalid_camera);
    auto identity=std::array<float,16>{1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1};
    f.rendered={identity,identity}; f.latest=f.rendered; f.camera_valid=true;
    f.source_ns=100; f.input_ns=110; f.deadline_ns=109;
    assert(fg::record_warp(true,backend,&calls,f)==Result::invalid_timing);
    f.deadline_ns=120;
    f.latest.view[0]=std::numeric_limits<float>::quiet_NaN();
    assert(fg::record_warp(true,backend,&calls,f)==Result::invalid_camera);
    f.latest.view=identity;
    auto out=f.output; f.output=f.color;
    assert(fg::record_warp(true,backend,&calls,f)==Result::missing_resources);
    f.output=out;
    assert(calls==0);
    assert(fg::record_warp(true,backend,&calls,f)==Result::recorded);
    f.generated=true;
    assert(fg::record_warp(true,backend,&calls,f)==Result::recorded);
    assert(calls==2);
    assert(fg::record_warp(true,+[](void*,const fg::Frame&) noexcept {return false;},nullptr,f)==Result::backend_failed);
    std::cout<<"PASS: 10 host-contract checks (mock backend only; no GPU or NGX calls)\n";
}
