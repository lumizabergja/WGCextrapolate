
// FutureNet V4 CUDA cores only. FP32 operands and accumulation.
// Weights transposed on host from OIHW to K-major, output channels contiguous. 96x64 latent features; native BGRA output and exact mask.
constexpr int FW=96,FH=64,FN=FW*FH;
__device__ int fc(int x,int n){return max(0,min(n-1,x));}
__device__ float clip1(float x){return fminf(1.f,fmaxf(0.f,x));}
__device__ float frgb(uchar4 p,int k){return (k==0?p.z:k==1?p.y:p.x)*(1.f/255.f);}
__device__ bool feq(uchar4 a,uchar4 b){return a.x==b.x&&a.y==b.y&&a.z==b.z;}
extern "C" __global__ void fnCopy(const uchar4* src,int stride,uchar4* dst,int w,int h){int i=ni();if(i<w*h)dst[i]=src[i/w*stride+i%w];}
extern "C" __global__ void fnDown(const uchar4* src,float* dst,int w,int h){
 int i=ni();if(i>=FN)return;int x=i%FW,y=i/FW;
 int a=x*w/FW,b=(x+1)*w/FW,c=y*h/FH,d=(y+1)*h/FH;
 b=max(a+1,b);d=max(c+1,d);float sum[3]={};
 for(int yy=c;yy<d;yy++)for(int xx=a;xx<b;xx++){uchar4 z=src[fc(yy,h)*w+fc(xx,w)];for(int k=0;k<3;k++)sum[k]+=frgb(z,k);}
 for(int k=0;k<3;k++)dst[i*3+k]=sum[k]/float((b-a)*(d-c));
}
extern "C" __global__ void fnFeatures(const float* a,const float* b,const float* c,float* out,float t){
 int i=ni();if(i>=FN)return;float* q=out+i*16;
 for(int k=0;k<3;k++){q[k]=a[i*3+k];q[k+3]=b[i*3+k];q[k+6]=c[i*3+k];}
 q[9]=t;q[10]=2.f*(i%FW)/(FW-1)-1.f;q[11]=2.f*(i/FW)/(FH-1)-1.f;
 for(int k=12;k<16;k++)q[k]=0.f;
}
// Each lane computes one output channel. Shared input tile broadcasts the
// same RGB/feature samples to all output channels for a spatial position.
// Only ordinary FP32 CUDA fmaf operations; no MMA or half conversions.
extern "C" __global__ void fnConv(const float* in,float* out,const float* weights,int iw,int ih,int ow,int oh,int ci,int co,int side,int stride,int dilation,int wo,int bo,int activation){
 constexpr int P=4,T=32;
 __shared__ float tile[P][T];
 int lane=threadIdx.x&31,p=threadIdx.x>>5;
 int pixel=blockIdx.x*P+p, ox=pixel%ow,oy=pixel/ow;
 int K=ci*side*side;
 float sum0=lane<co?weights[bo+lane]:0.f;
 float sum1=lane+32<co?weights[bo+lane+32]:0.f;
 for(int base=0;base<K;base+=T){
  int k=base+lane, c=k/(side*side),a=(k/side)%side,b=k%side;
  int x=ox*stride+(b-side/2)*dilation,y=oy*stride+(a-side/2)*dilation;
  tile[p][lane]=(pixel<ow*oh&&k<K&&x>=0&&x<iw&&y>=0&&y<ih)?in[(y*iw+x)*ci+c]:0.f;
  __syncwarp();
  int count=min(T,K-base);
  for(int j=0;j<count;j++){
   float v=tile[p][j];
   if(lane<co)sum0=fmaf(v,weights[wo+(base+j)*co+lane],sum0);
   if(lane+32<co)sum1=fmaf(v,weights[wo+(base+j)*co+lane+32],sum1);
  }
  __syncwarp();
 }
 if(pixel<ow*oh){
  if(lane<co)out[pixel*co+lane]=activation?sum0/(1.f+expf(-sum0)):sum0;
  if(lane+32<co)out[pixel*co+lane+32]=activation?sum1/(1.f+expf(-sum1)):sum1;
 }
}
__device__ float fshuffle(const float* z,int channels,int x,int y,int k){
 x=fc(x,FW);y=fc(y,FH);return z[((y/2)*(FW/2)+x/2)*channels+k*4+(y&1)*2+(x&1)];
}
__device__ float fz(const float* z,int ch,float x,float y,int k){
 int a=(int)floorf(x),b=(int)floorf(y);float u=x-a,v=y-b;
 return (1-v)*((1-u)*fshuffle(z,ch,a,b,k)+u*fshuffle(z,ch,a+1,b,k))+v*((1-u)*fshuffle(z,ch,a,b+1,k)+u*fshuffle(z,ch,a+1,b+1,k));
}
extern "C" __global__ void fnMask(const uchar4* latest,const float* low,const float* logits,unsigned char* mask,int w,int h){
 int i=ni();if(i>=w*h)return;int x=i%w,y=i/w;float u=(x+.5f)*FW/w-.5f,v=(y+.5f)*FH/h-.5f;
 int a=(int)floorf(u),b=(int)floorf(v);float fx=u-a,fy=v-b,num=0,den=0;
 uchar4 c=latest[i];for(int j=0;j<2;j++)for(int k=0;k<2;k++){
 int xx=fc(a+k,FW),yy=fc(b+j,FH),q=(yy*FW+xx)*3;float e=0;for(int ch=0;ch<3;ch++){float d=frgb(c,ch)-low[q+ch];e+=d*d;}
 float wt=(k?fx:1-fx)*(j?fy:1-fy)*expf(-35.f*e);float p=1.f/(1.f+expf(-fshuffle(logits,16,xx,yy,0)));num+=wt*p;den+=wt;}
 mask[i]=(num>=.8f*fmaxf(den,1e-12f))?1:0;
}
__device__ bool fbg(const unsigned char* m,int w,int h,float x,float y){
 int a=fc((int)floorf(x),w),b=fc((int)floorf(y),h),c=fc(a+1,w),d=fc(b+1,h);
 return !(m[b*w+a]||m[b*w+c]||m[d*w+a]||m[d*w+c]);
}
__device__ float fcolor(const uchar4* c,int w,int h,float x,float y,int k){
 x=fminf(w-1.f,fmaxf(0.f,x));y=fminf(h-1.f,fmaxf(0.f,y));int a=(int)x,b=(int)y,aa=fc(a+1,w),bb=fc(b+1,h);float u=x-a,v=y-b;
 return (1-v)*((1-u)*frgb(c[b*w+a],k)+u*frgb(c[b*w+aa],k))+v*((1-u)*frgb(c[bb*w+a],k)+u*frgb(c[bb*w+aa],k));
}

// A single global backward translation (current pixel -> previous pixel).
// Coarse matching on the existing mask grid; native sparse matching refines it.
// Only one final float2 motion vector is stored; no dense motion CNN.
extern "C" __global__ void fnGlobalScore(const float* prev,const float* cur,const uchar4* oldNative,const uchar4* curNative,const unsigned char* gun,const float* center,float* scores,int w,int h,int stage){
 int k=blockIdx.x,l=threadIdx.x;
 int side=stage==0?17:stage==1?9:5,rad=side/2;
 int ox=k%side-rad,oy=k/side-rad;
 float dx=stage==0?float(ox):center[0]+ox*(stage==1?3.f:1.f);
 float dy=stage==0?float(oy):center[1]+oy*(stage==1?3.f:1.f);
 __shared__ float es[128],nsamples[128];
 float err=0.f,count=0.f;
 if(stage==0){
  for(int i=l;i<FN;i+=128){
   int x=i%FW,y=i/FW;
   if(x<9||x>=FW-9||y<9||y>=FH-9)continue;
   int px=(x*w+w/2)/FW,py=(y*h+h/2)/FH;
   if(gun[py*w+px])continue;
   int j=(y+oy)*FW+x+ox;float e=0;
   for(int c=0;c<3;c++)e+=fabsf(cur[i*3+c]-prev[j*3+c]);
   err+=fminf(e,.65f);count+=1;
  }
 }else{
  // Deterministic jittered native samples avoid aliasing regular pixel grids.
  for(int i=l;i<2048;i+=128){
   unsigned hsh=unsigned(i)*747796405u+2891336453u;hsh=((hsh>>((hsh>>28)+4))^hsh)*277803737u;hsh=(hsh>>22)^hsh;
   int x=(i%64*w+int(hsh&255u)*w/256)/64;
   int y=(i/64*h+int((hsh>>8)&255u)*h/256)/32;
   int xx=x+int(dx),yy=y+int(dy);
   if(x<16||y<16||x>=w-16||y>=h-16||xx<0||yy<0||xx>=w||yy>=h||gun[y*w+x])continue;
   uchar4 a=curNative[y*w+x],b=oldNative[yy*w+xx];
   float e=float(abs(int(a.x)-int(b.x))+abs(int(a.y)-int(b.y))+abs(int(a.z)-int(b.z)))/255.f;
   err+=fminf(e,.65f);count+=1;
  }
 }
 es[l]=err;nsamples[l]=count;__syncthreads();
 for(int n=64;n;n>>=1){if(l<n){es[l]+=es[l+n];nsamples[l]+=nsamples[l+n];}__syncthreads();}
 if(!l)scores[k]=nsamples[0]>=64?es[0]/nsamples[0]+.000015f*(abs(ox)+abs(oy)):1e6f;
}
extern "C" __global__ void fnGlobalPick(const float* scores,float* motion,int w,int h,int stage){
 if(threadIdx.x||blockIdx.x)return;
 int side=stage==0?17:stage==1?9:5,rad=side/2,mid=rad*side+rad,best=mid;
 for(int i=0;i<side*side;i++)if(scores[i]<scores[best])best=i;
 if(scores[best]>=1e5f){if(stage==0){motion[0]=0;motion[1]=0;}return;}
 int x=best%side-rad,y=best/side-rad;
 if(stage==0){motion[0]=roundf(x*float(w)/FW);motion[1]=roundf(y*float(h)/FH);}
 else{float step=stage==1?3.f:1.f;motion[0]+=step*x;motion[1]+=step*y;}
 // Subpixel parabolic refinement of the final native integer search.
 if(stage==2){
  float c=scores[best];
  if(x>-rad&&x<rad){float a=scores[best-1],b=scores[best+1],d=a+b-2*c;if(d>1e-6f&&a<1e5f&&b<1e5f)motion[0]+=fminf(.5f,fmaxf(-.5f,.5f*(a-b)/d));}
  if(y>-rad&&y<rad){float a=scores[best-side],b=scores[best+side],d=a+b-2*c;if(d>1e-6f&&a<1e5f&&b<1e5f)motion[1]+=fminf(.5f,fmaxf(-.5f,.5f*(a-b)/d));}
 }
}
extern "C" __global__ void fnKeepGlobal(const uchar4* old,const uchar4* prev,const uchar4* cur,const unsigned char* gun,const float* motion,unsigned char* keep,int w,int h){
 int i=ni();if(i>=w*h)return;if(gun[i]){keep[i]=1;return;}
 // Hard-copy confirmed stationary, textured pixels, including thin HUD marks.
 // During motion, do not lock large uniform background areas merely because
 // their color happens to match across frames.
 uchar4 c=cur[i];if(!feq(old[i],prev[i])||!feq(prev[i],c)){keep[i]=0;return;}
 if(fabsf(motion[0])+fabsf(motion[1])<.2f){keep[i]=1;return;}
 int x=i%w,y=i/w,edge=0,stableNeighbors=0;
 for(int a=-1;a<=1;a++)for(int b=-1;b<=1;b++){
  if(!a&&!b)continue;int j=fc(y+a,h)*w+fc(x+b,w);uchar4 v=cur[j];
  edge=max(edge,abs(int(c.x)-int(v.x))+abs(int(c.y)-int(v.y))+abs(int(c.z)-int(v.z)));
  stableNeighbors+=feq(old[j],prev[j])&&feq(prev[j],v);
 }
 keep[i]=(edge>=24&&stableNeighbors>=2)||edge>=100;
}
extern "C" __global__ void fnRenderGlobal(const uchar4* cur,const unsigned char* gun,const unsigned char* keep,const float* motion,uchar4* dst,int pitch,int w,int h,float t){
 int i=ni();if(i>=w*h)return;int x=i%w,y=i/w;uchar4 c=cur[i];
 if(keep[i]){dst[y*pitch+x]=c;return;}
 float sx=fminf(w-1.f,fmaxf(0.f,x+t*motion[0])),sy=fminf(h-1.f,fmaxf(0.f,y+t*motion[1]));
 // Avoid reprojecting the protected gun into its surrounding background.
 if(!fbg(gun,w,h,sx,sy)){
  bool good=false;for(int j=1;j<=8;j++){float a=j*.125f,xx=sx+(x-sx)*a,yy=sy+(y-sy)*a;if(fbg(gun,w,h,xx,yy)){sx=xx;sy=yy;good=true;break;}}
  if(!good){dst[y*pitch+x]=c;return;}
 }
 int a=(int)sx,b=(int)sy,aa=fc(a+1,w),bb=fc(b+1,h);float u=sx-a,v=sy-b;
 uchar4 A=cur[b*w+a],B=cur[b*w+aa],C=cur[bb*w+a],D=cur[bb*w+aa];
 #define GMIX(k) (unsigned char)(.5f+(1-v)*((1-u)*A.k+u*B.k)+v*((1-u)*C.k+u*D.k))
 dst[y*pitch+x]=make_uchar4(GMIX(x),GMIX(y),GMIX(z),c.w);
 #undef GMIX
}
