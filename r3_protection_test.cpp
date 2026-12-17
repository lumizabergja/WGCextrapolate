#include <algorithm>
#include <cmath>
#include <cstdlib>
#include <cstring>
#include <cstdio>
#include <vector>
#include <stdexcept>
using namespace std;
struct uchar4 {unsigned char x,y,z,w;};
uchar4 make_uchar4(int x,int y,int z,int w){return {(unsigned char)x,(unsigned char)y,(unsigned char)z,(unsigned char)w};}
struct Dim{int x;};Dim blockIdx{},blockDim{},threadIdx{};
#define CPU_TEST
#include "neural.cuh"
#include "round3_model.h"
template<class F>void dispatch(int n,F f){blockDim.x=1;threadIdx.x=0;for(int i=0;i<n;i++){blockIdx.x=i;f();}}
void require(bool ok,const char* name){if(!ok)throw runtime_error(name);}
int main(){
 static_assert(sizeof(r3::cs_prior)/sizeof(float)==GM_N);
 static_assert(sizeof(r3::lol_prior)/sizeof(float)==GM_N);
 static_assert(sizeof(r3::gun_prior)/sizeof(float)==GM_N);
 static_assert(sizeof(r3::cs_coef)/sizeof(float)==12&&sizeof(r3::lol_coef)/sizeof(float)==12&&sizeof(r3::gun_coef)/sizeof(float)==18);
 vector<float> frame(GM_N*3,.25f),feat(GM_N*8);vector<unsigned char> mask(GM_N);
 dispatch(GM_N,[&]{gmFeatures(frame.data(),frame.data(),frame.data(),feat.data());});
 for(int game:{1,2,3}){
  dispatch(GM_N,[&]{gmDetect(feat.data(),game==3?r3::cs_prior:r3::lol_prior,game==3?r3::cs_coef:r3::lol_coef,r3::gun_prior,r3::gun_coef,mask.data(),game);});
  int protectedCount=0;for(auto v:mask){require(v==0||v==255,"binary mask");protectedCount+=v==255;}
  if(game==1)require(protectedCount==0,"generic game unchanged");
  printf("Round 3 original classifier profile %d protected cells %d/%d\n",game,protectedCount,GM_N);
 }
 // Exact original source and destination mask behavior with V1005's local field.
 int W=384,H=288,w=64,h=48,N=W*H;
 vector<uchar4> im(N),base(N),out(N);vector<float> flow(w*h*3,0.f);
 for(int y=0;y<H;y++)for(int x=0;x<W;x++)im[y*W+x]=make_uchar4(x%251,y%251,(x+y)%251,255);
 for(int i=0;i<w*h;i++)flow[i*3]=1.f/3;
 fill(mask.begin(),mask.end(),0);
 auto render=[&]{dispatch(N,[&]{nnNativeScaledR3(im.data(),W,out.data(),W,W,H,nullptr,nullptr,nullptr,flow.data(),nullptr,w,h,1.f,0,mask.data());});};
 dispatch(N,[&]{nnNativeScaled(im.data(),W,base.data(),W,W,H,nullptr,nullptr,nullptr,flow.data(),nullptr,w,h,1.f,0);});
 render();require(!memcmp(base.data(),out.data(),N*4),"empty R3 mask must be byte-identical to old V1005");
 int x=100,y=100,i=y*W+x;require(memcmp(&base[i],&im[i],4)!=0,"fixture motion");
 mask[(y/2)*GM_W+x/2]=255;render();require(!memcmp(&out[i],&im[i],4),"destination protection");
 fill(mask.begin(),mask.end(),0);mask[(y/2)*GM_W+(x+2)/2]=255;render();require(!memcmp(&out[i],&im[i],4),"source protection");
 require(!memcmp(&out[10*W+10],&base[10*W+10],4),"unmasked motion unchanged");
 printf("R3 protection host tests PASS: original weights, binary output, source/destination restore, unmasked V1005 identity.\n");
}
