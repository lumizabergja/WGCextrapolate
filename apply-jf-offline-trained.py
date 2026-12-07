from pathlib import Path
import math
root=Path("fg/source")
def sub(s,a,b):
    assert s.count(a)==1,"offline-trained anchor mismatch: "+a[:160]
    return s.replace(a,b,1)
(root/"jf_offline_weights.h").write_text(r'''#pragma once
#include <cmath>
#include <algorithm>
namespace jf {
// Offline CPU Adam training, 36,000 synthetic trajectories x 12 steps.
// Independent validation selects epoch; independent test: 12,000 trajectories.
// No gameplay captures or CS2-specific ground truth.
inline float OfflineMotionReadout(float v,float a,float u,float h){
    return 1.18615961f*v+.41741279f*a+.20438124f*u-.04175667f*h
           -.24872123f*std::tanh(v)+.05128436f*std::tanh(a+u);
}
}
''',encoding="utf-8")
p=root/"jf_continuous.h";s=p.read_text(encoding="utf-8")
s='#include "jf_offline_weights.h"\n'+s
s=sub(s,"float prediction=1.07845172f*v+.29677422f*a+.26038063f*u+.03728278f*h\n                         -.20118598f*std::tanh(v)-.00931701f*std::tanh(a+u);",
      "float prediction=OfflineMotionReadout(v,a,u,h);")
s=sub(s,"const float basis=std::clamp(1.07845172f*v+.29677422f*a-.20118598f*std::tanh(v)\n                            -.00931701f*std::tanh(a),-1.5f,1.5f)-v;",
      "const float basis=std::clamp(OfflineMotionReadout(v,a,0.f,0.f),-1.5f,1.5f)-v;")
p.write_text(s,encoding="utf-8")
# Old learned scalar belongs to old weights; do not reuse it.
p=root/"jf_online_learning_io.h";s=p.read_text(encoding="utf-8")
s=sub(s,"FG-LearnedMotion-v1.txt","FG-LearnedMotion-v2.txt");p.write_text(s,encoding="utf-8")
p=Path("fg/tests/jf_offline_weights.cpp");p.write_text(r'''#include "../source/jf_offline_weights.h"
#include <cassert>
#include <cmath>
int main(){
 using namespace jf;
 assert(OfflineMotionReadout(0,0,0,0)==0);
 float x=OfflineMotionReadout(.5f,.1f,.2f,-.1f);
 assert(std::isfinite(x));
 assert(std::abs(x+OfflineMotionReadout(-.5f,-.1f,-.2f,.1f))<1e-6f);
 assert(std::abs(x-.580f)<.05f);
}
''',encoding="utf-8")
print("Offline trained recurrent weights installed; previous rendering safeguards unchanged.")
