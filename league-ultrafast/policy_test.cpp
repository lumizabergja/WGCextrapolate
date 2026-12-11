#include "policy.h"
#include <cassert>
#include <iostream>
int main(){
 assert(prediction_factor(0,.016,true,true)==0);
 assert(std::abs(prediction_factor(.008,.016,true,true)-.5f)<1e-6);
 assert(prediction_factor(.016,.016,true,true)==1);
 assert(prediction_factor(.040,.016,true,true)==1);
 assert(prediction_factor(.090,.016,true,true)<.26f);
 assert(prediction_factor(.101,.016,true,true)==0);
 assert(prediction_factor(.008,.016,false,true)==0);
 assert(prediction_factor(.008,.016,true,false)==0);
 assert(prediction_factor(-.01,.016,true,true)==0);
 assert(prediction_factor(.01,0,true,true)==0);
 assert(prediction_factor(NAN,.016,true,true)==0);
 std::cout<<"Prediction policy: 11 checks PASS\n";
}