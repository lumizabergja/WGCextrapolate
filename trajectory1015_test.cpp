#include <algorithm>
#include <cmath>
#include <cstdlib>
#include <cstdio>
#include <vector>
#include <cstring>
#include <iostream>
using namespace std;
struct uchar4{unsigned char x,y,z,w;};
uchar4 make_uchar4(int x,int y,int z,int w){return {(unsigned char)x,(unsigned char)y,(unsigned char)z,(unsigned char)w};}
struct Dim{int x;};Dim blockIdx{},blockDim{},threadIdx{};
#define CPU_TEST
#include "neural.cuh"
template<class F>void dispatch(int n,F f){blockDim.x=1;threadIdx.x=0;for(int i=0;i<n;i++){blockIdx.x=i;f();}}
int main(){
 int W=160,H=96,w=40,h=24,n=w*h,N=W*H;
 vector<float> f(3*n),rev(3*n),prior(3*n),cur(n),prev(n),coef(4*n),d(2*n);float camera[5]={};
 // Constant known backward displacement: the five iterations converge to
 // t*v; interpolation operates at native resolution and preserves alpha.
 for(int i=0;i<n;i++){coef[4*i]=2;coef[4*i+1]=-1;coef[4*i+2]=.5f;coef[4*i+3]=-.25f;}
 dispatch(n,[&]{r15Place(coef.data(),d.data(),w,h,.5f);});
 for(int i=0;i<n;i++)if(abs(d[2*i]-1.375f)>.002f||abs(d[2*i+1]+.6875f)>.002f)return 1;
 vector<uchar4> image(N),out(N),same(N);vector<unsigned char> mask(N);
 for(int y=0;y<H;y++)for(int x=0;x<W;x++){int q=(x*7+y*3)%256;image[y*W+x]=make_uchar4(q,q,q,255);}
 dispatch(N,[&]{r15Native(image.data(),W,out.data(),W,W,H,d.data(),mask.data(),w,h);});
 if(!memcmp(image.data(),out.data(),N*4))return 2;
 // Identical source pair must be stationary at each pyramid level.
 dispatch(n,[&]{r15Down(image.data(),W,W,H,cur.data(),w,h);});prev=cur;
 dispatch(n,[&]{r15Match(cur.data(),prev.data(),nullptr,1,1,f.data(),w,h,1);});
 for(int i=0;i<n;i++)if(f[3*i]!=0||f[3*i+1]!=0)return 3;
 dispatch(1,[&]{r15Camera(f.data(),f.data(),cur.data(),prev.data(),camera,w,h);});
 dispatch(n,[&]{r15Coeff(f.data(),f.data(),prior.data(),cur.data(),prev.data(),camera,coef.data(),w,h,W,H,0);});
 dispatch(n,[&]{r15Place(coef.data(),d.data(),w,h,.9375f);});
 dispatch(N,[&]{r15Native(image.data(),W,same.data(),W,W,H,d.data(),mask.data(),w,h);});
 if(memcmp(image.data(),same.data(),N*4))return 4;
 // Forward and reverse known translations must yield opposite interior flow.
 for(int y=0;y<h;y++)for(int x=0;x<w;x++){unsigned k=(unsigned(x)*73856093u)^(unsigned(y)*19349663u);k^=k>>13;k*=1274126177u;k^=k>>16;cur[y*w+x]=float(k&255)/255;}
 for(int y=0;y<h;y++)for(int x=0;x<w;x++)prev[y*w+x]=cur[y*w+max(0,x-2)];
 dispatch(n,[&]{r15Match(cur.data(),prev.data(),nullptr,1,1,f.data(),w,h,1);});
 dispatch(n,[&]{r15Match(prev.data(),cur.data(),nullptr,1,1,rev.data(),w,h,1);});
 double e=0;int count=0;
 for(int y=5;y<h-5;y++)for(int x=5;x<w-5;x++){int i=y*w+x;e+=abs(f[3*i]-2)+abs(rev[3*i]+2)+abs(f[3*i+1])+abs(rev[3*i+1]);count++;}
 if(e/count>.8){cerr<<"translation error "<<e/count<<"\n";return 5;}
 dispatch(1,[&]{r15Camera(f.data(),rev.data(),cur.data(),prev.data(),camera,w,h);});
 dispatch(n,[&]{r15Coeff(f.data(),rev.data(),prior.data(),cur.data(),prev.data(),camera,coef.data(),w,h,W,H,0);});
 vector<float> last;
 for(float t:{.1875f,.375f,.5625f,.75f,.9375f}){
  dispatch(n,[&]{r15Place(coef.data(),d.data(),w,h,t);});
  for(float z:d)if(!isfinite(z))return 6;
  if(d==last)return 7;last=d;
 }
 cout<<"Round1015 CUDA-kernel host smoke PASS: five-step inverse, native reconstruction, exact stationary, bidirectional shift, five distinct horizons; translation error "<<e/count<<"\n";
}
