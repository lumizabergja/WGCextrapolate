#include "prediction.hpp"
#include <cassert>
#include <iostream>
using namespace fg;
static bool eq(V2 a,V2 b){return std::abs(a.x-b.x)<1e-9&&std::abs(a.y-b.y)<1e-9;}
int main(){
 assert(eq(predict({8,0},{-10,0},{0,0},.008,.016),{1,0}));
 assert(eq(predict({8,0},{-10,0},{6,0},.008,.016),{7,0}));
 assert(eq(predict({10,0},{-10,0},{-3,2},.010,.016),{-3,2}));
 assert(eq(predict({2,2},{1,1},{4,-2},0,.016),{4,-2}));
 assert(eq(camera({640,480},{640,480},640,{.01,-.02}),{-6.4,12.8}));
 assert(deadline(0,320,320)==1000000000LL);
 assert(deadline(0,60,60)==1000000000LL);
 assert(deadline(0,1,320)==3125000LL);
 assert(nextTick(0,10000000,320)==4);
 assert(nextTick(0,100000000,320)==33);
 std::cout<<"PASS: 10 prediction, camera, reversal and pacing assertions\n";
}
