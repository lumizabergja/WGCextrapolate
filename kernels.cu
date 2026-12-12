// Single screen translation. Positive x means the world moved right.
using Gray=unsigned char;
extern "C" __global__ void luminance(const uchar4* color,int stride,Gray* plane,int w,int h){
    int x=blockIdx.x*blockDim.x+threadIdx.x,y=blockIdx.y*blockDim.y+threadIdx.y;
    if(x<w&&y<h){
        uchar4 p=color[y*stride+x];
        plane[y*w+x]=(29*p.x+150*p.y+77*p.z+128)>>8;
    }
}
__device__ int sampleCost(const Gray* prev,const Gray* cur,int w,int h,int n,int id){
    int x=w/8+((n%32)*3*w)/128+(n*13%7);
    int y=h/8+((n/32)*5*h)/128+(n*17%11);
    int i=y*w+x;
    int delta=int(cur[i])-prev[i-(id%65-32)-(id/65-32)*w];
    return min(32,delta<0?-delta:delta);
}
#ifndef CPU_TEST
extern "C" __global__ void score(const Gray* prev,const Gray* cur,int w,int h,int* cost){
    __shared__ int sums[256];
    int i=threadIdx.x,id=blockIdx.x;
    sums[i]=sampleCost(prev,cur,w,h,i,id)+sampleCost(prev,cur,w,h,i+256,id);
    __syncthreads();
    for(int n=128;n;n>>=1){
        if(i<n) sums[i]+=sums[i+n];
        __syncthreads();
    }
    if(!i) cost[id]=sums[0];
}
#endif
__device__ int rankShift(const int* costs,int i){
    int x=i%65-32,y=i/65-32;
    return costs[i]*4096+x*x+y*y;
}
__device__ void selectShift(const int* costs,int id,int* shift){
    // Reject weak evidence and unrelated frames. Preserve one previous shift.
    int best=costs[id],zero=costs[2112];
    bool ok=best<512*16 && best*10+512<zero*9;
    shift[2]=shift[0];shift[3]=shift[1];
    shift[0]=ok?id%65-32:0; shift[1]=ok?id/65-32:0;
    shift[4]=best<512*16;
}
#ifndef CPU_TEST
extern "C" __global__ void choose(const int* costs,int* shift){
    __shared__ int ids[256];
    int i=threadIdx.x,best=2112;
    for(int j=i;j<4225;j+=256) if(rankShift(costs,j)<rankShift(costs,best)) best=j;
    ids[i]=best;
    __syncthreads();
    for(int n=128;n;n>>=1){
        if(i<n&&rankShift(costs,ids[i+n])<rankShift(costs,ids[i])) ids[i]=ids[i+n];
        __syncthreads();
    }
    if(!i) selectShift(costs,ids[0],shift);
}
#endif
__device__ bool hud(int x,int y,int w,int h){
    return (y>=h*78/100 && (x<w/5 || x>=w*4/5)) ||
           (y>=h*85/100 && x>=w/4 && x<w*3/4) ||
           (y<h/16 && x>=w*3/4);
}
__device__ Gray mix4(int a,int b,int c,int d,float u,float v,float gain){
    float p=a+u*(b-a),q=c+u*(d-c);
    return (Gray)__float2int_rn(fminf(255.f,fmaxf(0.f,p+v*(q-p)+gain)));
}
extern "C" __global__ void predict(const uchar4* color,int stride,uchar4* dst,int w,int h,
    float t,const int* shift,const Gray* cur,const Gray* prev,const Gray* older,int local,int mx,int my){
    int x=blockIdx.x*blockDim.x+threadIdx.x,y=blockIdx.y*blockDim.y+threadIdx.y;
    if(x>=w||y>=h)return;
    int i=y*w+x,dx=shift[0],dy=shift[1];
    uchar4 here=color[y*stride+x];
    if(!shift[4]||hud(x,y,w,h)||(abs(x-mx)<28&&abs(y-my)<28)||(!local&&!dx&&!dy)){
        dst[i]=here;return;
    }
    float sx=x-t*dx,sy=y-t*dy;
    if(sx<0||sy<0||sx>w-1||sy>h-1){dst[i]=here;return;}
    int l=int(sx),r=min(w-1,l+1),a=int(sy),b=min(h-1,a+1);
    if(hud(l,a,w,h)||hud(r,b,w,h)||(abs(l-mx)<28&&abs(a-my)<28)){dst[i]=here;return;}
    float gain=0;
    if(local){
        // Predict only consistent brightness changes at camera-aligned positions.
        int u=l-dx,v=a-dy,U=u-shift[2],V=v-shift[3];
        if(u>=0&&v>=0&&u<w&&v<h&&U>=0&&V>=0&&U<w&&V<h){
            int d=int(cur[a*w+l])-prev[v*w+u],e=int(prev[v*w+u])-older[V*w+U];
            if(d*e>0&&abs(d-e)<8&&abs(d)<=16) gain=t*.5f*d;
        }
    }
    uchar4 A=color[a*stride+l],B=color[a*stride+r],C=color[b*stride+l],D=color[b*stride+r];
    #define CHANNEL(k) mix4(A.k,B.k,C.k,D.k,sx-l,sy-a,gain)
    dst[i]=make_uchar4(CHANNEL(x),CHANNEL(y),CHANNEL(z),255);
}
