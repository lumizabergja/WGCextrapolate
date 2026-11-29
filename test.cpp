#include "pacing.hpp"
#include <cassert>
#include <iostream>
using namespace fg320;
int main() {
    Pacer p(0);
    for (int i=0;i<320;++i) { assert(p.deadline()==i*3'125'000LL); p.advance(); }
    assert(p.deadline()==1'000'000'000);
    Pacer a(0); assert(a.choose(0).kind==Decision::NoOutput);
    assert(a.accept({1,0})); auto d=a.choose(0); assert(d.kind==Decision::Real); a.submitted(d);
    assert(a.choose(3'125'000).kind==Decision::NoOutput);
    assert(a.accept({2,16'666'667})); assert(!a.accept({2,17'000'000}));
    assert(!a.publish({0,1})); assert(a.publish({1,2}));
    d=a.choose(18'750'000); assert(d.kind==Decision::Real); a.submitted(d);
    d=a.choose(21'875'000); assert(d.kind==Decision::Predicted && d.alpha>0.3 && d.alpha<0.32);
    assert(a.choose(40'000'000).kind==Decision::NoOutput);
    assert(a.accept({3,33'333'334})); assert(!a.publish({1,2}));
    Pacer late(0); late.skip_expired(100'100'000); assert(late.deadline()==100'000'000); late.advance(); assert(late.deadline()==103'125'000);
    // Ideal 60 Hz input, 320 Hz output, completed flow on each source arrival.
    Pacer s(0); int real=0,pred=0,empty=0; std::uint64_t source=0;
    for (int i=0;i<320;++i) {
        auto t=s.deadline(); auto id=static_cast<std::uint64_t>(t*60/1'000'000'000)+1;
        if(id!=source) { s.accept({id,static_cast<ns>((id-1)*1'000'000'000/60)}); if(source) s.publish({source,id}); source=id; }
        auto x=s.choose(t); s.submitted(x);
        if(x.kind==Decision::Real) ++real; else if(x.kind==Decision::Predicted) ++pred; else ++empty;
        s.advance();
    }
    assert(real==60 && pred==255 && empty==5); // initial interval has no flow
    std::cout<<"PASS: cadence, late-slot skip, stale-flow rejection, real priority, bounded prediction\n";
    std::cout<<"Ideal first second: "<<real<<" real, "<<pred<<" predicted, "<<empty<<" warm-up slots without output\n";
}
