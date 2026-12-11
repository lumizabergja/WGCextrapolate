#include "pacing.h"
#include <cassert>
int main(){
    Pacing p(320);
    int real=0,generated=0;
    p.deadline=1;
    for(int i=0;i<320;i++){
        double now=1+i/320.;
        if(now+1e-9>=1+real/60.){
            p.accept(1+real/60.);
            ++real;
        }else if(p.fraction(now)>0) ++generated;
        p.advance(now);
    }
    assert(real==60 && generated==255); // first pair needs one warm-up interval
    assert(p.fraction(2.1)==0);
    assert(!p.accept(2.5));
    assert(p.accept(2.51));
    assert(p.fraction(2.515)>.49 && p.fraction(2.515)<.51);
    p.advance(3);
    assert(p.deadline>3 && p.deadline<3.004);
}
