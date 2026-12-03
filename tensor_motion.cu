// NVRTC standalone: no CUDA toolkit headers needed. IEEE binary16 via PTX.
__device__ __forceinline__ unsigned short fsHalf(float v){
 unsigned short h;asm("cvt.rn.f16.f32 %0, %1;" : "=h"(h) : "f"(v));return h;
}
__device__ __forceinline__ float fsFloat(unsigned short h){
 float v;asm("cvt.f32.f16 %0, %1;" : "=f"(v) : "h"(h));return v;
}
__device__ __forceinline__ int fsMin(int a,int b){return a<b?a:b;}

__device__ float rgb(const unsigned char* p,int pitch,int w,int h,float x,float y,int c){
 x=fminf(w-1.f,fmaxf(0.f,x));y=fminf(h-1.f,fmaxf(0.f,y));
 int a=int(x),b=int(y),d=fsMin(a+1,w-1),e=fsMin(b+1,h-1);float u=x-a,v=y-b;int k=2-c;
 float A=p[b*pitch+4*a+k],B=p[b*pitch+4*d+k],C=p[e*pitch+4*a+k],D=p[e*pitch+4*d+k];
 return ((A+(B-A)*u)*(1-v)+(C+(D-C)*u)*v)/255.f;
}
extern "C" __global__ void flowseek_input(const unsigned char* src,int pitch,int w,int h,void* dst,int halfIO){
 int x=blockIdx.x*blockDim.x+threadIdx.x,y=blockIdx.y*blockDim.y+threadIdx.y;
 if(x>=480||y>=270)return;
 for(int c=0;c<3;++c){float v=rgb(src,pitch,w,h,(x+.5f)*w/480.f-.5f,(y+.5f)*h/270.f-.5f,c);int i=(c*270+y)*480+x;
 if(halfIO)((unsigned short*)dst)[i]=fsHalf(v);else ((float*)dst)[i]=v;}
}
__device__ float at(const void* f,int x,int y,int c,int fp16,int inter){
 int i=inter?(y*480+x)*2+c:(c*270+y)*480+x;return fp16?fsFloat(((const unsigned short*)f)[i]):((const float*)f)[i];
}
extern "C" __global__ void flowseek_pack(const void* f,int fp16,int inter,int w,int h,unsigned* out){
 int x=blockIdx.x*blockDim.x+threadIdx.x,y=blockIdx.y*blockDim.y+threadIdx.y;int gw=(w+3)/4,gh=(h+3)/4;
 if(x>=gw||y>=gh)return;
 float sx=fminf(479.f,fmaxf(0.f,(x+.5f)*4*480.f/w-.5f)),sy=fminf(269.f,fmaxf(0.f,(y+.5f)*4*270.f/h-.5f));
 int a=int(sx),b=int(sy),c=fsMin(a+1,479),d=fsMin(b+1,269);float u=sx-a,v=sy-b;int s[2];
 for(int k=0;k<2;++k){float A=at(f,a,b,k,fp16,inter),B=at(f,c,b,k,fp16,inter),C=at(f,a,d,k,fp16,inter),D=at(f,c,d,k,fp16,inter);
 float m=((A+(B-A)*u)*(1-v)+(C+(D-C)*u)*v)*(k?h/270.f:w/480.f)*32.f;
 s[k]=((__float_as_uint(m)&0x7f800000u)!=0x7f800000u)?__float2int_rn(fminf(32767.f,fmaxf(-32768.f,m))):0;}
 out[y*gw+x]=(unsigned(s[0])&65535u)|(unsigned(s[1])<<16);
}
