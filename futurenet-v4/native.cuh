
// FutureNet V4 experiment. OIHW weight layout, FP16 Tensor Core operands,
// FP32 accumulation. 96x64 latent features; native BGRA output and exact mask.
constexpr int FW=96,FH=64,FN=FW*FH;
__device__ int fc(int x,int n){return max(0,min(n-1,x));}
__device__ float clip1(float x){return fminf(1.f,fmaxf(0.f,x));}
__device__ unsigned fp16pair(float a,float b){
 unsigned short l,h;
 asm("cvt.rn.f16.f32 %0, %1;":"=h"(l):"f"(a));
 asm("cvt.rn.f16.f32 %0, %1;":"=h"(h):"f"(b));
 return unsigned(l)|(unsigned(h)<<16);
}
__device__ void fmma(float* d,const unsigned* a,const unsigned* b){
 asm volatile("mma.sync.aligned.m16n8k16.row.col.f32.f16.f16.f32 {%0,%1,%2,%3}, {%4,%5,%6,%7}, {%8,%9}, {%0,%1,%2,%3};"
 :"+f"(d[0]),"+f"(d[1]),"+f"(d[2]),"+f"(d[3]):"r"(a[0]),"r"(a[1]),"r"(a[2]),"r"(a[3]),"r"(b[0]),"r"(b[1]));
}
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
__device__ float fweight(const float* w,int off,int c,int co,int k,int K){return c<co&&k<K?w[off+c*K+k]:0.f;}
extern "C" __global__ void fnConv(const float* in,float* out,const float* weights,int iw,int ih,int ow,int oh,int ci,int co,int side,int stride,int dilation,int wo,int bo,int activation){
 int lane=threadIdx.x&31,group=lane>>2,t=lane&3,warp=threadIdx.x>>5;
 int tile=blockIdx.x*4+warp,ct=(co+7)/8,pixel=(tile/ct)*16,col=(tile%ct)*8;
 if(pixel>=ow*oh)return;int K=ci*side*side;float d[4]={0,0,0,0};
 for(int k=0;k<K;k+=16){
  int j=k+t*2,c=col+group;unsigned a[4],b[2];
  a[0]=fp16pair(uvInput(in,pixel+group,j,iw,ih,ow,oh,ci,side,stride,dilation),uvInput(in,pixel+group,j+1,iw,ih,ow,oh,ci,side,stride,dilation));
  a[1]=fp16pair(uvInput(in,pixel+group+8,j,iw,ih,ow,oh,ci,side,stride,dilation),uvInput(in,pixel+group+8,j+1,iw,ih,ow,oh,ci,side,stride,dilation));
  a[2]=fp16pair(uvInput(in,pixel+group,j+8,iw,ih,ow,oh,ci,side,stride,dilation),uvInput(in,pixel+group,j+9,iw,ih,ow,oh,ci,side,stride,dilation));
  a[3]=fp16pair(uvInput(in,pixel+group+8,j+8,iw,ih,ow,oh,ci,side,stride,dilation),uvInput(in,pixel+group+8,j+9,iw,ih,ow,oh,ci,side,stride,dilation));
  b[0]=fp16pair(fweight(weights,wo,c,co,j,K),fweight(weights,wo,c,co,j+1,K));
  b[1]=fp16pair(fweight(weights,wo,c,co,j+8,K),fweight(weights,wo,c,co,j+9,K));
  fmma(d,a,b);
 }
 for(int j=0;j<4;j++){int r=pixel+group+(j/2)*8,c=col+t*2+j%2;if(r<ow*oh&&c<co){float v=d[j]+weights[bo+c];out[r*co+c]=activation?v/(1.f+expf(-v)):v;}}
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
extern "C" __global__ void fnRender(const uchar4* old,const uchar4* prev,const uchar4* cur,const unsigned char* mask,const float* z,uchar4* dst,int pitch,int w,int h,float t){
 int i=ni();if(i>=w*h)return;int x=i%w,y=i/w;uchar4 c=cur[i];
 // Only selected native gun pixels are hard-copied. No fixed rectangle.
 if(mask[i]){dst[y*pitch+x]=c;return;}
 float u=(x+.5f)*FW/w-.5f,v=(y+.5f)*FH/h-.5f;
 float logits[4],mm=-1e20f,den=0;for(int k=0;k<4;k++){logits[k]=fz(z,64,u,v,k+6);mm=fmaxf(mm,logits[k]);}for(int k=0;k<4;k++){logits[k]=expf(logits[k]-mm);den+=logits[k];}for(int k=0;k<4;k++)logits[k]/=den;
 float dx=tanhf(fz(z,64,u,v,10))*6.f*t,dy=tanhf(fz(z,64,u,v,11))*6.f*t;
 bool stable=feq(old[i],prev[i])&&feq(prev[i],c),hood=stable;
 if(stable)for(int a=-1;a<=1&&hood;a++)for(int b=-1;b<=1;b++){int j=fc(y+a,h)*w+fc(x+b,w);if(!feq(old[j],prev[j])||!feq(prev[j],cur[j])){hood=false;break;}}
 float sl=fz(z,64,u,v,14);
 bool legacy=hood||logits[1]+logits[2]>=.38f||(logits[3]>=.6f&&fmaxf(fabsf(dx),fabsf(dy))<.25f);
 if((stable&&((legacy&&sl>-1.5f)||sl>1.5f))||logits[2]>=.8f){dst[y*pitch+x]=c;return;}
 float sx=fminf(w-1.f,fmaxf(0.f,x+dx*w/FW)),sy=fminf(h-1.f,fmaxf(0.f,y+dy*h/FH));
 bool good=fbg(mask,w,h,sx,sy);if(!good){for(int j=1;j<=8;j++){float q=j*.125f,xx=sx+(x-sx)*q,yy=sy+(y-sy)*q;if(fbg(mask,w,h,xx,yy)){sx=xx;sy=yy;good=true;break;}}}
 // Do not sample masked gun pixels into the surrounding environment.
 unsigned char rgb[3];for(int k=0;k<3;k++){float base=good?fcolor(cur,w,h,sx,sy,k):frgb(c,k);rgb[k]=(unsigned char)(.5f+255.f*clip1(base+fz(z,64,u,v,k)));}
 dst[y*pitch+x]=make_uchar4(rgb[2],rgb[1],rgb[0],c.w);
}

// Cached endpoint coefficients. Compute expensive nonlinear operations on the
// 96x64 grid once per anchor, not on 2 million output pixels at every slot.
extern "C" __global__ void fnCache(const float* z,float* q){
 int i=ni();if(i>=FN)return;int x=i%FW,y=i/FW;float* c=q+i*8;
 c[0]=tanhf(fshuffle(z,64,x,y,10))*6.f;c[1]=tanhf(fshuffle(z,64,x,y,11))*6.f;
 for(int k=0;k<3;k++)c[k+2]=fshuffle(z,64,x,y,k);
 float p[4],m=-1e20f,s=0;for(int k=0;k<4;k++){p[k]=fshuffle(z,64,x,y,k+6);m=fmaxf(m,p[k]);}
 for(int k=0;k<4;k++){p[k]=expf(p[k]-m);s+=p[k];}
 c[5]=(p[1]+p[2])/s;c[6]=p[2]/s;c[7]=fshuffle(z,64,x,y,14);
}
extern "C" __global__ void fnKeep(const uchar4* old,const uchar4* prev,const uchar4* cur,const unsigned char* gun,const float* q,unsigned char* keep,int w,int h){
 int i=ni();if(i>=w*h)return;if(gun[i]){keep[i]=1;return;}
 int x=i%w,y=i/w;float u=(x+.5f)*FW/w-.5f,v=(y+.5f)*FH/h-.5f;
 float hud=ns(q,8,FW,FH,u,v,6),sl=ns(q,8,FW,FH,u,v,7);
 bool stable=feq(old[i],prev[i])&&feq(prev[i],cur[i]),hood=stable;
 if(stable)for(int a=-1;a<=1&&hood;a++)for(int b=-1;b<=1;b++){int j=fc(y+a,h)*w+fc(x+b,w);if(!feq(old[j],prev[j])||!feq(prev[j],cur[j])){hood=false;break;}}
 bool legacy=hood||ns(q,8,FW,FH,u,v,5)>=.38f;
 keep[i]=(stable&&((legacy&&sl>-1.5f)||sl>1.5f))||hud>=.8f;
}
extern "C" __global__ void fnRenderCached(const uchar4* cur,const unsigned char* gun,const unsigned char* keep,const float* q,uchar4* dst,int pitch,int w,int h,float t){
 int i=ni();if(i>=w*h)return;int x=i%w,y=i/w;uchar4 c=cur[i];if(keep[i]){dst[y*pitch+x]=c;return;}
 float u=(x+.5f)*FW/w-.5f,v=(y+.5f)*FH/h-.5f;
 float sx=fminf(w-1.f,fmaxf(0.f,x+t*ns(q,8,FW,FH,u,v,0)*w/FW));
 float sy=fminf(h-1.f,fmaxf(0.f,y+t*ns(q,8,FW,FH,u,v,1)*h/FH));
 bool good=fbg(gun,w,h,sx,sy);
 if(!good){for(int j=1;j<=8;j++){float a=j*.125f,xx=sx+(x-sx)*a,yy=sy+(y-sy)*a;if(fbg(gun,w,h,xx,yy)){sx=xx;sy=yy;good=true;break;}}}
 unsigned char rgb[3];for(int k=0;k<3;k++){float base=good?fcolor(cur,w,h,sx,sy,k):frgb(c,k);rgb[k]=(unsigned char)(.5f+255.f*clip1(base+t*ns(q,8,FW,FH,u,v,k+2)));}
 dst[y*pitch+x]=make_uchar4(rgb[2],rgb[1],rgb[0],c.w);
}
