// Blackwell Tensor V1: forward extrapolation uses current->previous backward motion.
// Each warp scores 8 candidate patches using genuine FP16 MMA / FP32 accumulators.
// SSD = |B|^2 - 2 A.B + |A|^2; the final term is common to every candidate.
typedef unsigned int U;
__device__ __forceinline__ int clampi(int x,int n){return x<0?0:(x>=n?n-1:x);}
__device__ __forceinline__ float lum(const U* p,int pitch,int w,int h,int x,int y){
    U v=p[clampi(y,h)*pitch+clampi(x,w)];
    return float((v&255)+2*((v>>8)&255)+((v>>16)&255))*(1.0f/1020.0f);
}
__device__ __forceinline__ float tap(const U* p,int pitch,int w,int h,int x,int y,int k,int spacing){
    return lum(p,pitch,w,h,x+((k&3)-1)*spacing,y+((k>>2)-1)*spacing);
}
__device__ __forceinline__ U half2(float x,float y){
    unsigned short a,b;
    asm("cvt.rn.f16.f32 %0,%1;":"=h"(a):"f"(x));
    asm("cvt.rn.f16.f32 %0,%1;":"=h"(b):"f"(y));
    return U(a)|(U(b)<<16);
}
__device__ __forceinline__ void mma(U a,U b,U c,U d,float& r0,float& r1){
    float r2,r3;
    asm volatile("mma.sync.aligned.m16n8k16.row.col.f32.f16.f16.f32 "
        "{%0,%1,%2,%3},{%4,%4,%5,%5},{%6,%7},{%8,%8,%8,%8};"
        :"=f"(r0),"=f"(r1),"=f"(r2),"=f"(r3):"r"(a),"r"(b),"r"(c),"r"(d),"f"(0.0f));
}
__device__ __forceinline__ int absi(int v){return v<0?-v:v;}
__device__ void search(const U* a,const U* b,int pa,int pb,int w,int h,int x,int y,
    int spacing,int step,int& dx,int& dy){
    const int lane=threadIdx.x&31, g=lane>>2,k=(lane&3)*2;
    const float a0=tap(a,pa,w,h,x,y,k,spacing),a1=tap(a,pa,w,h,x,y,k+1,spacing);
    const float a2=tap(a,pa,w,h,x,y,k+8,spacing),a3=tap(a,pa,w,h,x,y,k+9,spacing);
    U A0=half2(a0,a1),A1=half2(a2,a3);
    float best=1e20f;int bx=dx,by=dy;
    // First batch center + seven neighbors; second batch final neighbor.
    // All lanes execute every MMA and shuffle, including unused duplicate columns.
    for(int batch=0;batch<2;++batch){
        int cand=batch?8:g;
        int ox=cand==0?0:((cand-1)%3-1);
        int oy=cand==0?0:((cand-1)/3-1);
        // Candidate order: center, NW,N,NE,W,E,SW,S,SE.
        if(cand>=5){int j=cand;ox=j%3-1;oy=j/3-1;}
        int qx=x+dx+ox*step,qy=y+dy+oy*step;
        float b0=tap(b,pb,w,h,qx,qy,k,spacing),b1=tap(b,pb,w,h,qx,qy,k+1,spacing);
        float b2=tap(b,pb,w,h,qx,qy,k+8,spacing),b3=tap(b,pb,w,h,qx,qy,k+9,spacing);
        float norm=b0*b0+b1*b1+b2*b2+b3*b3;
        norm+=__shfl_xor_sync(0xffffffff,norm,1);
        norm+=__shfl_xor_sync(0xffffffff,norm,2);
        float d0,d1;mma(A0,A1,half2(b0,b1),half2(b2,b3),d0,d1);
        for(int j=0;j<(batch?1:8);++j){
            float dot=__shfl_sync(0xffffffff,(j&1)?d1:d0,j/2);
            float bn=__shfl_sync(0xffffffff,norm,j*4);
            int c=batch?8:j;
            int xx=c==0?0:((c-1)%3-1),yy=c==0?0:((c-1)/3-1);
            if(c>=5){xx=c%3-1;yy=c/3-1;}
            int tx=dx+xx*step,ty=dy+yy*step;
            // Avoid clamped-edge false matches; prefer center in ambiguous regions.
            float score=bn-2.0f*dot+0.0001f*float(absi(xx)+absi(yy));
            if(x+tx<0||x+tx>=w||y+ty<0||y+ty>=h)score+=1000.0f;
            if(score<best){best=score;bx=tx;by=ty;}
        }
    }
    dx=bx;dy=by;
}
__device__ __forceinline__ U pack(int x,int y){return (U(x*32)&65535u)|(U(y*32)<<16);}
__device__ __forceinline__ int low(U x){return int(short(x&65535u))/32;}
__device__ __forceinline__ int high(U x){return int(short(x>>16))/32;}
extern "C" __global__ void tensor_coarse(const U* a,const U* b,int pa,int pb,int w,int h,U* coarse){
    int i=blockIdx.x*(blockDim.x/32)+threadIdx.x/32, cw=(w+31)/32,ch=(h+31)/32;
    if(i>=cw*ch)return; // warp-uniform
    int x=clampi((i%cw)*32+16,w),y=clampi((i/cw)*32+16,h),dx=0,dy=0;
    search(a,b,pa,pb,w,h,x,y,8,32,dx,dy);
    search(a,b,pa,pb,w,h,x,y,8,16,dx,dy);
    search(a,b,pa,pb,w,h,x,y,8,8,dx,dy);
    if((threadIdx.x&31)==0)coarse[i]=pack(dx,dy);
}
extern "C" __global__ void tensor_fine(const U* a,const U* b,int pa,int pb,int w,int h,const U* coarse,U* flow){
    int i=blockIdx.x*(blockDim.x/32)+threadIdx.x/32, lw=(w+7)/8,lh=(h+7)/8;
    if(i>=lw*lh)return;
    int gx=i%lw,gy=i/lw,x=clampi(gx*8+4,w),y=clampi(gy*8+4,h);
    U seed=coarse[(gy/4)*((w+31)/32)+gx/4];int dx=low(seed),dy=high(seed);
    search(a,b,pa,pb,w,h,x,y,2,4,dx,dy);
    search(a,b,pa,pb,w,h,x,y,2,2,dx,dy);
    search(a,b,pa,pb,w,h,x,y,2,1,dx,dy);
    if((threadIdx.x&31)==0){
        U v=pack(dx,dy);int fw=(w+3)/4,fh=(h+3)/4;
        for(int j=0;j<2;++j)for(int k=0;k<2;++k)
            if(gy*2+j<fh&&gx*2+k<fw)flow[(gy*2+j)*fw+gx*2+k]=v;
    }
}
