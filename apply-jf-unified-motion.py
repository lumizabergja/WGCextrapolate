"""Embed the verified unified model's three motion experts in the native FG app.
No runtime claim for the five-RGB-frame HUD head or TensorRT yet."""
from pathlib import Path
import torch,numpy as np,json
root=Path("fg/source")
model=torch.load("unified-model/unified.pt",map_location="cpu",weights_only=True)
def arr(name,a):
    a=np.asarray(a,dtype=np.float32).reshape(-1)
    assert np.isfinite(a).all()
    def fmt(v):
        s=format(float(v),".9g")
        if "." not in s and "e" not in s:s+=".0"
        return s+"f"
    return "inline constexpr float "+name+"[]={"+",".join(fmt(v) for v in a)+"};\n"
head="#pragma once\nnamespace jf::trained {\n"
for i in range(3):
    for k in ("mean","std","scale"):
        head+=arr(k+str(i),model[k][i].numpy())
    for j in range(3):
        head+=arr("w"+str(i)+str(j),model[f"motion.weights.{j}"][i].numpy())
        head+=arr("b"+str(i)+str(j),model[f"motion.biases.{j}"][i].numpy())
head+="}\n"
(root/"jf_trained_weights.h").write_text(head,encoding="utf-8")
(root/"jf_trained_motion.h").write_text(r'''#pragma once
#include "jf_trained_weights.h"
#include "jf_online_learning.h"
#include <array>
#include <algorithm>
#include <cmath>
namespace jf {
inline int trainedProfile=0; // 0 universal, 1 CS2, 2 LoL, -1 disabled
namespace trained {
struct Expert { const float *mean,*stddev,*scale,*w0,*b0,*w1,*b1,*w2,*b2; };
inline constexpr Expert experts[]={
 {mean0,std0,scale0,w00,b00,w01,b01,w02,b02},
 {mean1,std1,scale1,w10,b10,w11,b11,w12,b12},
 {mean2,std2,scale2,w20,b20,w21,b21,w22,b22}};
inline float silu(float x){return x/(1.f+std::exp(-std::clamp(x,-80.f,80.f)));}
template<unsigned IN,unsigned OUT> inline void Layer(const float* x,const float* w,const float* b,float* y,bool activate){
 for(unsigned j=0;j<OUT;++j){float s=b[j];for(unsigned k=0;k<IN;++k)s+=x[k]*w[j*IN+k];y[j]=activate?silu(s):s;}
}
inline std::array<float,6> Residual(int game,const std::array<float,22>& x){
 std::array<float,6> y{};if(game<0||game>2)return y;
 const auto& e=experts[game];float n[22],a[48],b[48];
 for(unsigned i=0;i<22;++i)n[i]=(x[i]-e.mean[i])/e.stddev[i];
 Layer<22,48>(n,e.w0,e.b0,a,true);Layer<48,48>(a,e.w1,e.b1,b,true);Layer<48,6>(b,e.w2,e.b2,y.data(),false);
 for(unsigned i=0;i<6;++i)y[i]*=e.scale[i];return y;
}
}
class TrainedMotion {
 struct Pair {std::array<std::array<float,2>,12> local{};std::array<float,2> global{};std::array<float,12> conf{};};
 std::array<Pair,4> h_{};
 std::array<std::array<float,6>,12> residual_{};
 unsigned count_=0;long long anchor_=0;
 double pairMs_=0;float sx_=1,sy_=1;
 OnlineReadout gain_;bool ready_=false;
public:
 void Observe(long long a,long long b,long long freq,const float* grid,float gx,float gy,float scaleX,float scaleY,unsigned width,unsigned height){
  ready_=false;
  if(trainedProfile<0||trainedProfile>2||!grid||freq<=0||b<=a||!width||!height||!std::isfinite(gx)||!std::isfinite(gy)){count_=0;anchor_=0;return;}
  const double ms=1000.*double(b-a)/double(freq);
  if(ms<.5||ms>50){count_=0;anchor_=0;return;}
  const bool consecutive=anchor_==a;
  const bool wasReady=count_==4&&consecutive;
  if(!consecutive)count_=0;
  sx_=float(width)/1920.f;sy_=float(height)/1080.f;
  const float rx=scaleX/sx_,ry=scaleY/sy_,norm=float(3.125/ms);
  Pair p;p.global={gx*rx*norm,gy*ry*norm};
  for(unsigned ty=0;ty<3;++ty)for(unsigned tx=0;tx<4;++tx){
   unsigned i=ty*4+tx,n=0;float xs[48],ys[48],ox[48],oy[48];
   for(unsigned y=ty*6;y<(ty+1)*6;++y)for(unsigned x=tx*8;x<(tx+1)*8;++x){
    float vx=grid[2*(y*32+x)],vy=grid[2*(y*32+x)+1];
    if(std::isfinite(vx)&&std::isfinite(vy)){ox[n]=xs[n]=vx;oy[n]=ys[n]=vy;++n;}
   }
   if(n<24){count_=0;anchor_=0;return;}
   std::nth_element(xs,xs+n/2,xs+n);std::nth_element(ys,ys+n/2,ys+n);
   const float mx=xs[n/2],my=ys[n/2];unsigned good=0;
   for(unsigned j=0;j<n;++j){float dx=(ox[j]-mx)*rx,dy=(oy[j]-my)*ry;if(dx*dx+dy*dy<16.f)++good;}
   p.conf[i]=float(good)/n;p.local[i]={(mx-gx)*rx*norm,(my-gy)*ry*norm};
  }
  // Fit a bounded motion residual gain against a later completed real pair.
  // Separate fitting and validation windows; never train on generated frames.
  if(onlineLearning&&wasReady&&pairMs_>0&&ms/pairMs_>=.67&&ms/pairMs_<=1.5){
   for(unsigned i=0;i<12;++i)if(p.conf[i]>.8f&&h_[3].conf[i]>.8f)
    for(unsigned k=0;k<2;++k)gain_.Sample(h_[3].local[i][k]/8.f,residual_[i][k]/8.f,p.local[i][k]/8.f);
   gain_.EndPair();
  }
  for(unsigned j=0;j<3;++j)h_[j]=h_[j+1];h_[3]=p;count_=std::min(count_+1,4u);
  pairMs_=ms;anchor_=b;if(count_<4)return;
  for(unsigned i=0;i<12;++i){
   std::array<float,22> f{};
   for(unsigned j=0;j<4;++j){f[2*j]=h_[j].local[i][0];f[2*j+1]=h_[j].local[i][1];f[8+2*j]=h_[j].global[0];f[9+2*j]=h_[j].global[1];f[16+j]=h_[j].conf[i];}
   f[20]=float(i%4)/3.f;f[21]=float(i/4)/2.f;
   residual_[i]=trained::Residual(trainedProfile,f);
  }
  ready_=true;
 }
 bool Ready()const{return ready_;}
 float Correction(unsigned i,unsigned k,double elapsedMs)const{
  if(!ready_||i>=12||k>=2||!std::isfinite(elapsedMs)||pairMs_<=0)return 0;
  const float h=float(std::clamp(elapsedMs/pairMs_,0.,3.));
  if(h<=0)return 0;
  const unsigned j=std::min(2u,unsigned(h));
  const float f=h-float(j);
  const float lo=j?residual_[i][(j-1)*2+k]:0.f,hi=residual_[i][j*2+k];
  const float v=(lo+(hi-lo)*f)*float(pairMs_/3.125)*(k?sy_:sx_)*gain_.Gain();
  return std::isfinite(v)?std::clamp(v,-10.f,10.f):0.f;
 }
};
}
''',encoding="utf-8")
def sub(s,a,b):
    assert s.count(a)==1,"runtime patch anchor mismatch: "+a[:120]
    return s.replace(a,b,1)
p=root/"jf_continuous.h";s=p.read_text(encoding="utf-8")
s='#include "jf_trained_motion.h"\n'+s
s=sub(s,"    unsigned observationCount_=0;","    unsigned observationCount_=0;\n    TrainedMotion trained_;")
s=sub(s,"float medianX,float medianY,float scaleX,float scaleY,OnlineReadout* learner=nullptr){","float medianX,float medianY,float scaleX,float scaleY,OnlineReadout* learner=nullptr,unsigned outputW=1920,unsigned outputH=1080){")
s=sub(s,"        const bool contiguous=anchor_==a;","        trained_.Observe(a,b,frequency,grid,medianX,medianY,scaleX,scaleY,outputW,outputH);\n        const bool contiguous=anchor_==a;")
s=sub(s,"out[2*i]=.65f*t.confidence*std::clamp(t.x.displacement-alpha*t.bx,-10.f,10.f);","out[2*i]=.65f*t.confidence*std::clamp(trained_.Ready()? .5f*(t.x.displacement-alpha*t.bx)+.5f*trained_.Correction(i,0,end):t.x.displacement-alpha*t.bx,-10.f,10.f);")
s=sub(s,"out[2*i+1]=.65f*t.confidence*std::clamp(t.y.displacement-alpha*t.by,-10.f,10.f);","out[2*i+1]=.65f*t.confidence*std::clamp(trained_.Ready()? .5f*(t.y.displacement-alpha*t.by)+.5f*trained_.Correction(i,1,end):t.y.displacement-alpha*t.by,-10.f,10.f);")
p.write_text(s,encoding="utf-8")
p=root/"main.cpp";s=p.read_text(encoding="utf-8")
anchor='    jf::onlineLearning=GetPrivateProfileIntW(L"OnlineLearning",L"enabled",1,mouseIni.c_str())!=0;'
s=sub(s,anchor,anchor+'\n    jf::trainedProfile=std::clamp(int(GetPrivateProfileIntW(L"UnifiedMotion",L"profile",0,mouseIni.c_str())),-1,2);')
s=sub(s,"jf::onlineLearning?&onlineReadout.model:nullptr);","jf::onlineLearning?&onlineReadout.model:nullptr,d.width,d.height);")
p.write_text(s,encoding="utf-8")
p=Path("fg/FrameWarp.ini");s=p.read_text(encoding="utf-8")
s+="\n[UnifiedMotion]\n; Experimental trained CPU regional residual: -1 off, 0 universal, 1 CS2, 2 LoL.\nprofile=0\n"
p.write_text(s,encoding="utf-8")
# Real trained weights versus PyTorch, all profiles.
torch.manual_seed(9);inputs=torch.randn(3,22);expected=[]
for i in range(3):
    x=(inputs[i]-model["mean"][i])/model["std"][i]
    for j in range(3):
        x=torch.nn.functional.linear(x,model[f"motion.weights.{j}"][i],model[f"motion.biases.{j}"][i])
        if j<2:x=torch.nn.functional.silu(x)
    expected.append((x*model["scale"][i]).numpy())
test='#include "../source/jf_trained_motion.h"\n#include <cassert>\n'+arr("test_input",inputs.numpy())+arr("test_expected",np.stack(expected))
test+=r'''
int main(){
 for(int i=0;i<3;++i){
  std::array<float,22> x{};for(unsigned k=0;k<22;++k)x[k]=test_input[i*22+k];
  auto y=jf::trained::Residual(i,x);
  for(unsigned k=0;k<6;++k)assert(std::abs(y[k]-test_expected[i*6+k])<.001f);
 }
 jf::TrainedMotion m;float grid[1152]{};
 for(int i=0;i<4;++i)m.Observe(1000+10000*i,11000+10000*i,1000000,grid,0,0,1,1,1920,1080);
 assert(m.Ready());assert(std::isfinite(m.Correction(0,0,3.125)));
 m.Observe(999999,1009999,1000000,grid,0,0,1,1,1920,1080);assert(!m.Ready());
}
'''
Path("fg/tests/jf_trained_motion.cpp").write_text(test,encoding="utf-8")
print("Integrated all three trained motion experts into real-pair native FG regional prediction. Existing HUD renderer unchanged. CPU inference, bounded gain learning only.")
