#pragma once
#include <cmath>
#include <algorithm>
// Candidate 0 is immutable original 1015. All corrections are bounded.
struct R15Scale {float v,a;};
inline R15Scale r15Scale(int i){
 static constexpr R15Scale scales[]={{1,1},{.95f,1},{1.05f,1},{1,.75f},{1,1.25f},{.95f,.75f},{1.05f,.75f},{.95f,1.25f},{1.05f,1.25f}};
 return scales[i>=0&&i<9?i:0];
}
struct R15Guard {
 struct Window {
  double total[3]{},motion[3]{},quiet[3]{},edge[3]{};
  int n{},wins{},active{},stationary{};
  void add(const float* p,int count){
   double sum[3]{},m[3]{},q[3]{},e[3]{};int a=0,s=0;
   for(int i=0;i<count;i++,p+=7){
    bool moving=p[6]>.02f;bool still=p[6]<.008f;
    a+=moving;s+=still;
    for(int k=0;k<3;k++){sum[k]+=p[k];e[k]+=p[3+k];if(moving)m[k]+=p[k];if(still)q[k]+=p[k];}
   }
   if(a<8)return;
   n++;active+=a;stationary+=s;
   wins+=sum[2]<sum[0]&&sum[2]<sum[1];
   for(int k=0;k<3;k++){total[k]+=sum[k];motion[k]+=m[k];quiet[k]+=q[k];edge[k]+=e[k];}
  }
  bool pass()const{
   if(active<128||stationary<128||wins*100<n*60)return false;
   for(int k=0;k<2;k++)
    if(total[2]>.985*total[k]||motion[2]>.99*motion[k]||quiet[2]>quiet[k]+.0001*stationary||edge[2]>edge[k]*1.001)return false;
   return true;
  }
 };
 int current=0,candidate=1,phase=0,regression=0,cooldown=0,slots=0,misses=0;
 unsigned long long evaluated=0,promoted=0,rejected=0,rolledBack=0;
 Window window{},watch{};
 void next(){candidate=candidate%8+1;if(candidate==current)candidate=candidate%8+1;phase=0;window={};}
 void resetEvidence(){window={};watch={};phase=0;regression=0;}
 void rollback(){if(current){current=0;++rolledBack;}cooldown=640;resetEvidence();}
 void pacing(bool ok,unsigned skipped){
  if(cooldown>0)--cooldown;
  misses+=(!ok?1:0)+int(std::min(skipped,64u));
  if(++slots>=64){if(misses>=3)rollback();slots=misses=0;}
 }
 void observe(const float* p,int count,int testedCurrent,int testedCandidate){
  if(testedCurrent!=current||testedCandidate!=candidate||cooldown)return;
  ++evaluated;
  Window single;single.add(p,count);
  if(single.n==0)return;
  if(current){
   watch.add(p,count);
   if(single.total[1]>single.total[0]*1.15+.001||single.edge[1]>single.edge[0]*1.15+.001)++regression;else regression=0;
   if(regression>=3){rollback();return;}
   if(watch.n>=12){bool worse=watch.total[1]>watch.total[0]*1.02||watch.motion[1]>watch.motion[0]*1.02||watch.edge[1]>watch.edge[0]*1.02||watch.quiet[1]>watch.quiet[0]+.0002*watch.stationary;watch={};if(worse){rollback();return;}}
  }
  window.add(p,count);
  if(window.n<(phase?64:32))return;
  if(window.pass()){
   if(!phase){phase=1;window={};return;}
   current=candidate;++promoted;watch={};regression=0;next();return;
  }
  ++rejected;next();
 }
};
