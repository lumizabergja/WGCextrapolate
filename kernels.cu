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
extern "C" __global__ void luminance(const uchar4* color,int stride,Gray* plane,int w,int h){
    int x=blockIdx.x*blockDim.x+threadIdx.x,y=blockIdx.y*blockDim.y+threadIdx.y;
    if(x<w&&y<h){
        uchar4 p=color[y*stride+x];
        plane[y*w+x]=(29*p.x+150*p.y+77*p.z+128)>>8;
    }
}
__device__ int sampleCost(const Gray* prev,const Gray* cur,int w,int h,int n,int id,float fx=0,float fy=0){
    int x=w/8+((n%32)*3*w)/128+(n*13%7);
    int y=h/8+((n/32)*5*h)/128+(n*17%11);
    int i=y*w+x;
    float sx,sy;
    sourceXY(float(x),float(y),w,h,float(id%65-32),float(id/65-32),fx,fy,sx,sy);
    if(sx<0||sy<0||sx>w-1||sy>h-1) return 32;
    int delta=int(cur[i])-prev[int(sy+.5f)*w+int(sx+.5f)];
    return min(32,delta<0?-delta:delta);
}
// Stage zero evaluates 17x17 translations of 4x4 box averages.
// Stage one always checks two 7x7 neighborhoods plus stationary.
extern "C" __global__ void shrink(const Gray* src,Gray* dst,int w,int h){
    int x=blockIdx.x*blockDim.x+threadIdx.x,y=blockIdx.y*blockDim.y+threadIdx.y;
    if(x>=w/4||y>=h/4)return;
    int sum=0;
    for(int a=0;a<4;a++)for(int b=0;b<4;b++)sum+=src[(4*y+a)*w+4*x+b];
    dst[y*(w/4)+x]=Gray((sum+8)/16);
}
__device__ int candidate(int slot,int stage,const int* shift,int anchor){
    if(!stage)return (slot/17*4)*65+slot%17*4;
    if(slot==98)return 2112;
    int x=slot<49?anchor%65-32:shift[0];
    int y=slot<49?anchor/65-32:shift[1];
    return min(64,max(0,y+slot%49/7+29))*65+min(64,max(0,x+slot%7+29));
}
__device__ int rankShift(int scoreValue,int id){
    int x=id%65-32,y=id/65-32;
    return scoreValue*4096+x*x+y*y;
}
__device__ void selectShift(int best,int zero,int id,int* shift){
    bool ok=best<512*16 && best*10+512<zero*9;
    shift[2]=shift[0];shift[3]=shift[1];
    shift[0]=ok?id%65-32:0;shift[1]=ok?id/65-32:0;
    shift[4]=best<512*16;
}
__device__ int evaluate(const Gray* prev,const Gray* cur,int w,int h,float fx,float fy,const int* shift,int stage,int slot,int i,int anchor){
    int id=candidate(slot,stage,shift,anchor);
    if(!stage){
        id=(slot/17+24)*65+slot%17+24;
        w/=4;h/=4;fx*=.25f;fy*=.25f;
    }
    return stage?sampleCost(prev,cur,w,h,i,id,fx,fy)+sampleCost(prev,cur,w,h,i+256,id,fx,fy)
                 :sampleCost(prev,cur,w,h,i*2+(i/16%2),id,fx,fy);
}
#ifndef CPU_TEST
extern "C" __global__ void score(const Gray* prev,const Gray* cur,int w,int h,int* cost,float fx,float fy,int* shift,int stage){
    __shared__ int sums[256];
    int i=threadIdx.x,slot=blockIdx.x;
    sums[i]=evaluate(prev,cur,w,h,fx,fy,shift,stage,slot,i,stage?cost[289]:2112);
    __syncthreads();
    for(int n=128;n;n>>=1){
        if(i<n)sums[i]+=sums[i+n];
        __syncthreads();
    }
    if(!i)cost[slot]=sums[0];
}
extern "C" __global__ void choose(int* cost,int* shift,int stage){
    __shared__ int ranks[256],slots[256];
    int i=threadIdx.x,best=2147483647,slot=0;
    int anchor=stage?cost[289]:2112;
    for(int j=i;j<(stage?99:289);j+=256){
        int r=rankShift(cost[j],candidate(j,stage,shift,anchor));
        if(r<best){best=r;slot=j;}
    }
    ranks[i]=best;slots[i]=slot;
    __syncthreads();
    for(int n=128;n;n>>=1){
        if(i<n&&ranks[i+n]<ranks[i]){ranks[i]=ranks[i+n];slots[i]=slots[i+n];}
        __syncthreads();
    }
    if(!i){
        int id=candidate(slots[0],stage,shift,anchor);
        if(stage)selectShift(cost[slots[0]],cost[98],id,shift);
        else cost[289]=id;
    }
}
#endif
// Compare a fixed screen sample to the one predicted by the camera.
// Each thread owns its history byte. A second pass reads only completed history.
extern "C" __global__ void classify(const Gray* cur,const Gray* prev,Gray* history,
    int w,int h,const int* shift,float fx,float fy,int reset){
    int x=blockIdx.x*blockDim.x+threadIdx.x,y=blockIdx.y*blockDim.y+threadIdx.y;
    if(x>=w||y>=h)return;
    int i=y*w+x;
    int last=reset?0:history[i];
    if(!shift[4]){history[i]=0;return;}
    int fixedErr=abs(int(cur[i])-prev[i]);
    if(!shift[0]&&!shift[1]){
        history[i]=fixedErr<=5?last:max(0,last-96);
        return;
    }
    float sx,sy;
    sourceXY(float(x),float(y),w,h,float(shift[0]),float(shift[1]),fx,fy,sx,sy);
    if(sx<0||sy<0||sx>w-1||sy>h-1){
        history[i]=fixedErr<=4?last:0;
        return;
    }
    int j=int(sy+.5f)*w+int(sx+.5f);
    int movingErr=abs(int(cur[i])-prev[j]);
    int advantage=movingErr-fixedErr;
    if(fixedErr<=2&&advantage>=10) last=min(255,last+160);
    else if(fixedErr<=10&&advantage>12)last=min(255,last+72);
    else if(movingErr+3<fixedErr||fixedErr>18)last=0;
    else last=max(0,last-18);
    history[i]=Gray(last);
}
extern "C" __global__ void feather(const Gray* history,Gray* mask,int w,int h){
    int x=blockIdx.x*blockDim.x+threadIdx.x,y=blockIdx.y*blockDim.y+threadIdx.y;
    if(x>=w||y>=h)return;
    int i=y*w+x;
    int c=history[i],l=history[x?i-1:i],r=history[x+1<w?i+1:i];
    int a=history[y?i-w:i],b=history[y+1<h?i+w:i];
    int support=min(160,l)+min(160,r)+min(160,a)+min(160,b);
    // A line of stable pixels locks immediately. Isolated matches need history.
    int confidence=c>=224?255:min(255,max(0,c-68)+support*3/5);
    if(c<48)confidence=support>=480?255:min(80,support/6);
    mask[i]=Gray(confidence);
}
__device__ Gray restore(Gray predicted,Gray original,int keep){
    return Gray((predicted*(255-keep)+original*keep+127)/255);
}
__device__ Gray mix4(int a,int b,int c,int d,float u,float v,float gain){
    float p=a+u*(b-a),q=c+u*(d-c);
    return (Gray)__float2int_rn(fminf(255.f,fmaxf(0.f,p+v*(q-p)+gain)));
}
extern "C" __global__ void predict(const uchar4* color,int stride,uchar4* dst,int w,int h,
    float t,const int* shift,const Gray* cur,const Gray* prev,const Gray* older,int local,const Gray* mask,float fx,float fy){
    int x=blockIdx.x*blockDim.x+threadIdx.x,y=blockIdx.y*blockDim.y+threadIdx.y;
    if(x>=w||y>=h)return;
    int i=y*w+x,dx=shift[0],dy=shift[1];
    uchar4 here=color[y*stride+x];
    if(!shift[4]||(mask&&mask[i]==255)||(!local&&!dx&&!dy)){
        dst[i]=here;return;
    }
    float sx,sy;
    if(fx>0)t=fminf(t,1.f);
    sourceXY(float(x),float(y),w,h,t*dx,t*dy,fx,fy,sx,sy);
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
