// BGRA capture, byte pitches for NVOFA. No temporal blending or cost surface.
extern "C" __global__ void luminance(const uchar4* color,int stride,
    unsigned char* plane,int pitch,int w,int h){
    int x=blockIdx.x*blockDim.x+threadIdx.x, y=blockIdx.y*blockDim.y+threadIdx.y;
    if(x>=w||y>=h) return;
    uchar4 p=color[y*stride+x];
    plane[y*pitch+x]=(29*p.x+150*p.y+77*p.z+128)>>8;
}
__device__ float2 motion(const short2* field,int pitch,int x,int y){
    short2 v=field[y*pitch+x];
    return make_float2(v.x/32.f,v.y/32.f);
}
__device__ float mixf(float a,float b,float t){return fmaf(t,b-a,a);}
__device__ float2 blend(float2 a,float2 b,float t){
    return make_float2(mixf(a.x,b.x,t),mixf(a.y,b.y,t));
}
__device__ unsigned char channel(int a,int b,int c,int d,float u,float v){
    return __float2int_rn(mixf(mixf(a,b,u),mixf(c,d,u),v));
}
extern "C" __global__ void predict(const uchar4* color,int stride,const short2* field,
    int pitch,uchar4* dst,int w,int h,float fraction){
    int x=blockIdx.x*blockDim.x+threadIdx.x, y=blockIdx.y*blockDim.y+threadIdx.y;
    if(x>=w||y>=h) return;
    int i=y*w+x;
    float gx=fmaxf(0.f,(x-1.5f)*.25f),gy=fmaxf(0.f,(y-1.5f)*.25f);
    int a=int(gx),b=int(gy),c=min(a+1,(w-1)/4),d=min(b+1,(h-1)/4);
    float2 v=blend(blend(motion(field,pitch,a,b),motion(field,pitch,c,b),gx-a),
                   blend(motion(field,pitch,a,d),motion(field,pitch,c,d),gx-a),gy-b);
    // Current to previous vectors give inverse sampling offsets for future output.
    float sx=fminf(w-1.f,fmaxf(0.f,x+fraction*v.x));
    float sy=fminf(h-1.f,fmaxf(0.f,y+fraction*v.y));
    int l=int(sx),r=min(w-1,l+1),t=int(sy),z=min(h-1,t+1);
    uchar4 A=color[t*stride+l],B=color[t*stride+r],C=color[z*stride+l],D=color[z*stride+r];
    #define SAMPLE(k) channel(A.k,B.k,C.k,D.k,sx-l,sy-t)
    dst[i]=make_uchar4(SAMPLE(x),SAMPLE(y),SAMPLE(z),255);
}

#include "weights.h"
// In S10.5 units, estimate the correction toward the axial neighborhood.
extern "C" __global__ void refine(const short2* src,short2* dst,int pitch,int w,int h){
    int x=blockIdx.x*blockDim.x+threadIdx.x, y=blockIdx.y*blockDim.y+threadIdx.y;
    if(x>=w||y>=h) return;
    int i=y*pitch+x;
    short2 v=src[i];
    if((v.x==0&&v.y==0)||!x||!y||x==w-1||y==h-1){dst[i]=v;return;}
    short2 a=src[i-1],b=src[i+1],c=src[i-pitch],d=src[i+pitch];
    if((a.x==v.x&&a.y==v.y)||(b.x==v.x&&b.y==v.y)||
       (c.x==v.x&&c.y==v.y)||(d.x==v.x&&d.y==v.y)){dst[i]=v;return;}
    float dx=(a.x+b.x+c.x+d.x)*.25f-v.x,dy=(a.y+b.y+c.y+d.y)*.25f-v.y;
    int sx=max(max(int(a.x),int(b.x)),max(int(c.x),int(d.x)))-min(min(int(a.x),int(b.x)),min(int(c.x),int(d.x)));
    int sy=max(max(int(a.y),int(b.y)),max(int(c.y),int(d.y)))-min(min(int(a.y),int(b.y)),min(int(c.y),int(d.y)));
    int bucket=min(7,int(fabsf(dx)+fabsf(dy))/16)*8+min(7,(sx+sy)/32);
    float k=(sx+sy)==0?0.f:gain[bucket];
    v.x=__float2int_rn(fmaf(k,dx,v.x));
    v.y=__float2int_rn(fmaf(k,dy,v.y));
    dst[i]=v;
}
