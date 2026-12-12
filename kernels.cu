// A single global camera model, fit to the two most recent images.
// 1 translation, 2 League, 3 CS2 stretched, 4 CS2 native, 5 custom perspective.
__device__ void sourceXY(float x,float y,int w,int h,float dx,float dy,float fx,float fy,float& sx,float& sy){
    if(fx<=0){sx=x-dx;sy=y-dy;return;}
    const float cx=(w-1)*.5f,cy=(h-1)*.5f;
    float u=(x-cx)/fx,v=(y-cy)/fy;
    // Rotate the view ray by pitch then yaw. dx and dy are central offsets.
    float tx=dx/fx,ty=dy/fy;
    float cp=1.f/sqrtf(1.f+ty*ty),cyaw=1.f/sqrtf(1.f+tx*tx);
    float z=(1.f+v*ty)*cp;
    float depth=z+u*tx;
    if(depth<.1f){sx=sy=-1.f;return;}
    sx=cx+fx*(u-z*tx)/depth;
    sy=cy+fy*(v-ty)*cp/(cyaw*depth);
}
using Gray=unsigned char;
__device__ Gray grayOf(uchar4 p){
    return Gray((29*p.x+150*p.y+77*p.z+128)>>8);
}
// One pass generates the full luma plane and exactly V9's rounded 4x4 box means.
// Even out-of-bounds lanes must participate in both shuffles and the barrier.
#ifndef CPU_TEST
extern "C" __global__ void prepare(const uchar4* color,int stride,Gray* plane,Gray* small,int w,int h){
    __shared__ int rows[8][8];
    int tx=threadIdx.x,ty=threadIdx.y,x=blockIdx.x*32+tx,y=blockIdx.y*8+ty;
    int v=0;
    if(x<w && y<h){v=grayOf(color[y*stride+x]);plane[y*w+x]=Gray(v);}
    v+=__shfl_xor_sync(0xffffffffu,v,1);
    v+=__shfl_xor_sync(0xffffffffu,v,2);
    if((tx&3)==0)rows[ty][tx/4]=v;
    __syncthreads();
    if(ty==0&&tx<16){
        int col=tx%8,row=(tx/8)*4;
        int u=blockIdx.x*8+col,vv=blockIdx.y*2+tx/8;
        int sum=rows[row][col]+rows[row+1][col]+rows[row+2][col]+rows[row+3][col];
        if(u<w/4&&vv<h/4)small[vv*(w/4)+u]=Gray((sum+8)/16);
    }
}
#endif
// V12: one camera estimator, normal and expanded search windows.
constexpr int radius=128, side=257, origin=radius*side+radius;
constexpr int costAnchor=1089;
__device__ int encode(int x,int y){return (y+radius)*side+x+radius;}
__device__ int dxOf(int id){return id%side-radius;}
__device__ int dyOf(int id){return id/side-radius;}
__device__ int clampMotion(int v){return min(radius,max(-radius,v));}
__device__ int sampleCost(const Gray* prev,const Gray* cur,int w,int h,int n,int id,float fx=0,float fy=0){
    int x=w/8+((n%32)*3*w)/128+(n*13%7);
    int y=h/8+((n/32)*5*h)/128+(n*17%11);
    int i=y*w+x;
    float sx,sy;
    sourceXY(float(x),float(y),w,h,float(dxOf(id)),float(dyOf(id)),fx,fy,sx,sy);
    if(sx<0||sy<0||sx>w-1||sy>h-1) return 32;
    int delta=int(cur[i])-prev[int(sy+.5f)*w+int(sx+.5f)];
    return min(32,delta<0?-delta:delta);
}
__device__ int candidate(int slot,int stage,const int* shift,int anchor,int wide=0){
    if(!stage){
        int n=wide?33:17,step=wide?8:4;
        // Normal search tracks a reliable large previous displacement.
        int cx=!wide&&shift[4]&&abs(shift[0])>32?min(96,max(-96,(shift[0]/4)*4)):0;
        int cy=!wide&&shift[4]&&abs(shift[1])>32?min(96,max(-96,(shift[1]/4)*4)):0;
        return encode(cx+(slot%n-n/2)*step,cy+(slot/n-n/2)*step);
    }
    int n=wide?11:7,count=n*n;
    if(slot==count+49)return origin;
    int x=slot<count?dxOf(anchor):shift[0],y=slot<count?dyOf(anchor):shift[1];
    int j=slot<count?slot:slot-count,k=slot<count?n:7;
    return encode(clampMotion(x+j%k-k/2),clampMotion(y+j/k-k/2));
}
__device__ int rankShift(int scoreValue,int id){
    int x=dxOf(id),y=dyOf(id);
    return scoreValue*65536+x*x+y*y;
}
__device__ void selectShift(int best,int zero,int id,int* shift){
    bool ok=best<512*16 && best*10+512<zero*9;
    // A genuinely low residual at zero motion is different from failed alignment.
    shift[2]=shift[0];shift[3]=shift[1];
    shift[0]=ok?dxOf(id):0;shift[1]=ok?dyOf(id):0;
    shift[4]=ok||zero<=512*8;
}
__device__ int evaluate(const Gray* prev,const Gray* cur,int w,int h,float fx,float fy,const int* shift,int stage,int slot,int i,int anchor,int wide=0){
    int id=candidate(slot,stage,shift,anchor,wide);
    if(!stage){
        id=encode(dxOf(id)/4,dyOf(id)/4);
        w/=4;h/=4;fx*=.25f;fy*=.25f;
    }
    return stage?sampleCost(prev,cur,w,h,i,id,fx,fy)+sampleCost(prev,cur,w,h,i+256,id,fx,fy)
                 :sampleCost(prev,cur,w,h,i*2+(i/16%2),id,fx,fy);
}
// Conservative parabola fit; do not invent motion in a stationary scene.
__device__ float subpixel(int left,int center,int right){
    if(left<0||right<0||left<center||right<center)return 0;
    int curvature=left+right-2*center;
    if(curvature<128)return 0;
    return fminf(.5f,fmaxf(-.5f,.5f*(left-right)/curvature));
}
#ifndef CPU_TEST
extern "C" __global__ void score(const Gray* prev,const Gray* cur,int w,int h,int* cost,float fx,float fy,int* shift,int stage,int wide){
    __shared__ int sums[8];
    int i=threadIdx.x,slot=blockIdx.x;
    int v=evaluate(prev,cur,w,h,fx,fy,shift,stage,slot,i,stage?cost[costAnchor]:origin,wide);
    #pragma unroll
    for(int d=16;d;d>>=1)v+=__shfl_down_sync(0xffffffffu,v,d);
    if((i&31)==0)sums[i/32]=v;
    __syncthreads();
    if(i<32){
        v=i<8?sums[i]:0;
        #pragma unroll
        for(int d=4;d;d>>=1)v+=__shfl_down_sync(0xffffffffu,v,d);
        if(!i)cost[slot]=v;
    }
}
extern "C" __global__ void choose(int* cost,int* shift,int stage,int wide){
    __shared__ int ranks[256],slots[256];
    int i=threadIdx.x,best=2147483647,slot=0;
    int anchor=stage?cost[costAnchor]:origin;
    int count=stage?(wide?171:99):(wide?1089:289);
    for(int j=i;j<count;j+=256){
        int r=rankShift(cost[j],candidate(j,stage,shift,anchor,wide));
        if(r<best){best=r;slot=j;}
    }
    ranks[i]=best;slots[i]=slot;
    __syncthreads();
    for(int n=128;n>=32;n>>=1){
        if(i<n&&ranks[i+n]<ranks[i]){ranks[i]=ranks[i+n];slots[i]=slots[i+n];}
        __syncthreads();
    }
    if(i<32){
        best=ranks[i];slot=slots[i];
        #pragma unroll
        for(int d=16;d;d>>=1){
            int r=__shfl_down_sync(0xffffffffu,best,d);
            int s=__shfl_down_sync(0xffffffffu,slot,d);
            if(i<d&&r<best){best=r;slot=s;}
        }
        if(!i){
            int id=candidate(slot,stage,shift,anchor,wide);
            if(stage){
                int x=dxOf(id),y=dyOf(id),l=-1,r=-1,u=-1,d=-1;
                // Neighbor costs are adjacent in the winning search neighborhood.
                // Avoid a serial scan through every candidate on the fast path.
                int n=wide?11:7,base=0;
                if(slot>=n*n){base=n*n;n=7;}
                int j=slot-base;
                if(slot<count-1){
                    if(j%n>0&&candidate(slot-1,stage,shift,anchor,wide)==encode(x-1,y))l=cost[slot-1];
                    if(j%n<n-1&&candidate(slot+1,stage,shift,anchor,wide)==encode(x+1,y))r=cost[slot+1];
                    if(j/n>0&&candidate(slot-n,stage,shift,anchor,wide)==encode(x,y-1))u=cost[slot-n];
                    if(j/n<n-1&&candidate(slot+n,stage,shift,anchor,wide)==encode(x,y+1))d=cost[slot+n];
                }
                selectShift(cost[slot],cost[count-1],id,shift);
                bool moving=shift[4]&&(shift[0]||shift[1]);
                shift[5]=moving?__float2int_rn(256*subpixel(l,cost[slot],r)):0;
                shift[6]=moving?__float2int_rn(256*subpixel(u,cost[slot],d)):0;
            }else cost[costAnchor]=id;
        }
    }
}
#endif
// The halo reads last pair's history, never history from a neighboring
// block that may still be running. Scores and rounding are identical to V9.
__device__ Gray confidenceAt(const Gray* cur,const Gray* prev,const Gray* history,
        int x,int y,int w,int h,const int* shift,float fx,float fy,int reset){
    int i=y*w+x;
    if(!shift[4])return 0;
    int last=reset?0:history[i];
    int fixedErr=abs(int(cur[i])-prev[i]);
    if(!shift[0]&&!shift[1])return Gray(fixedErr<=5?last:max(0,last-96));
    float sx,sy;
    sourceXY(float(x),float(y),w,h,float(shift[0]),float(shift[1]),fx,fy,sx,sy);
    if(sx<0||sy<0||sx>w-1||sy>h-1)return Gray(fixedErr<=4?last:0);
    int j=int(sy+.5f)*w+int(sx+.5f);
    int movingErr=abs(int(cur[i])-prev[j]);
    int advantage=movingErr-fixedErr;
    if(fixedErr<=2&&advantage>=10)last=min(255,last+160);
    else if(fixedErr<=10&&advantage>12)last=min(255,last+72);
    else if(movingErr+3<fixedErr||fixedErr>18)last=0;
    else last=max(0,last-18);
    return Gray(last);
}
__device__ Gray edgeWeight(int c,int l,int r,int a,int b){
    int support=min(160,l)+min(160,r)+min(160,a)+min(160,b);
    int confidence=c>=224?255:min(255,max(0,c-68)+support*3/5);
    if(c<48)confidence=support>=480?255:min(80,support/6);
    return Gray(confidence);
}
__device__ void fillTile(Gray* tile,int tid,int ox,int oy,const Gray* cur,const Gray* prev,
        const Gray* history,int w,int h,const int* shift,float fx,float fy,int reset){
    for(int k=tid;k<34*18;k+=256){
        int x=min(w-1,max(0,ox+k%34-1)),y=min(h-1,max(0,oy+k/34-1));
        tile[k]=confidenceAt(cur,prev,history,x,y,w,h,shift,fx,fy,reset);
    }
}
__device__ void saveTile(const Gray* tile,int tid,int ox,int oy,Gray* next,Gray* mask,int w,int h){
    int xx=tid%32,x=ox+xx;
    for(int yy=tid/32;yy<16;yy+=8){
        int y=oy+yy;
        if(x<w&&y<h){
            int i=y*w+x,k=(yy+1)*34+xx+1;
            next[i]=tile[k];
            mask[i]=edgeWeight(tile[k],tile[k-1],tile[k+1],tile[k-34],tile[k+34]);
        }
    }
}
#ifndef CPU_TEST
extern "C" __global__ void protectHud(const Gray* cur,const Gray* prev,const Gray* history,Gray* next,
        Gray* mask,int w,int h,const int* shift,float fx,float fy,int reset){
    __shared__ Gray tile[34*18];
    int ox=blockIdx.x*32,oy=blockIdx.y*16,tid=threadIdx.x+threadIdx.y*32;
    fillTile(tile,tid,ox,oy,cur,prev,history,w,h,shift,fx,fy,reset);
    __syncthreads();
    saveTile(tile,tid,ox,oy,next,mask,w,h);
}
#endif
__device__ Gray restore(Gray predicted,Gray original,int keep){
    return Gray((predicted*(255-keep)+original*keep+127)/255);
}
__device__ Gray mix4(int a,int b,int c,int d,float u,float v,float gain){
    float p=a+u*(b-a),q=c+u*(d-c);
    return (Gray)__float2int_rn(fminf(255.f,fmaxf(0.f,p+v*(q-p)+gain)));
}
extern "C" __global__ void predict(const uchar4* color,int stride,uchar4* dst,int w,int h,
    float t,const int* shift,const Gray* cur,const Gray* prev,const Gray* older,int local,const Gray* mask,float fx,float fy,const int* refined){
    int x=blockIdx.x*blockDim.x+threadIdx.x,y=blockIdx.y*blockDim.y+threadIdx.y;
    if(x>=w||y>=h)return;
    int i=y*w+x,dx=shift[0],dy=shift[1];
    uchar4 here=color[y*stride+x];
    if(!shift[4]||(mask&&mask[i]==255)||(!local&&!dx&&!dy)){
        dst[i]=here;return;
    }
    float sx,sy;
    // Extend only within the bounded host horizon.
    float mx=dx+(refined?refined[0]/256.f:0.f),my=dy+(refined?refined[1]/256.f:0.f);
    sourceXY(float(x),float(y),w,h,t*mx,t*my,fx,fy,sx,sy);
    if(sx<0||sy<0||sx>w-1||sy>h-1){dst[i]=here;return;}
    int l=int(sx),r=min(w-1,l+1),a=int(sy),b=min(h-1,a+1);
    int keep=0;
    if(mask){
        // Suppress a second displaced copy of the overlay at the sampling site.
        int source=mix4(mask[a*w+l],mask[a*w+r],mask[b*w+l],mask[b*w+r],sx-l,sy-a,0.f);
        keep=max(int(mask[i]),source);
        if(keep==255){dst[i]=here;return;}
    }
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
    uchar4 value=make_uchar4(CHANNEL(x),CHANNEL(y),CHANNEL(z),255);
    dst[i]=keep?make_uchar4(restore(value.x,here.x,keep),restore(value.y,here.y,keep),
                            restore(value.z,here.z,keep),255):value;
}
