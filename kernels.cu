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
// Distances in reference-height pixels. The center stays in capture coordinates.
__device__ float box(float x,float y,float left,float top,float right,float bottom){
    return fmaxf(fmaxf(left-x,x-right),fmaxf(top-y,y-bottom));
}
__device__ float coverage(float d,float edge){
    float a=fminf(1.f,fmaxf(0.f,1.f-d/edge));
    return a*a*(3.f-2.f*a);
}
__device__ float protect(float px,float py,int w,int h,unsigned mask,int radius){
    float s=1080.f/h,x=(px+.5f)*s,y=(py+.5f)*s,W=w*s;
    float dx=x-W*.5f,dy=y-540.f, keep=0;
    if(mask&2) keep=coverage(dx*dx+dy*dy-radius*radius,12.f*radius+36.f);
    if(mask&1){
        float d=fminf(box(x,y,0,0,305,330),box(x,y,W-480,0,W,215));
        d=fminf(d,box(dx,y,-390,0,390,112));
        d=fminf(d,box(x,y,0,960,W,1080));
        d=fminf(d,box(x,y,W-275,675,W,1080));
        d=fminf(d,box(x,y,0,725,490,955));
        keep=fmaxf(keep,coverage(d,18.f));
    }
    if(mask&4){
        float u=(mask&8)?-dx:dx;
        // Taper from muzzle to forearms, expanded for viewmodel sway.
        float t=y-585.f;
        float d=fmaxf(-t,fmaxf(65.f-.39f*t-u,u-232.f-1.52f*t));
        keep=fmaxf(keep,coverage(d,48.f));
    }
    return keep;
}
__device__ float2 cameraMotion(float x,float y,int w,int h,float yaw,float pitch){
    float f=.66666667f*h;
    float u=(x+.5f-.5f*w)/f,v=(y+.5f-.5f*h)/f;
    // Inverse perspective projection of a rotated camera ray.
    float sy=sinf(yaw),cy=cosf(yaw),sp=sinf(pitch),cp=cosf(pitch);
    float z=cp-v*sp;
    float scale=f/fmaxf(.08f,cy*z-u*sy);
    return make_float2((cy*u+sy*z)*scale-f*u,(cp*v+sp)*scale-f*v);
}
// Infer yaw and pitch from a correspondence between current and previous rays.
__device__ float2 angles(float x,float y,int w,int h,float2 flow){
    float f=h*(2.f/3.f),u=(x+.5f-w*.5f)/f,v=(y+.5f-h*.5f)/f;
    float a=u+flow.x/f,b=v+flow.y/f;
    float s=b*sqrtf((1+u*u+v*v)/((1+a*a+b*b)*(1+v*v)));
    float tilt=asinf(fminf(1.f,fmaxf(-1.f,s)))-atanf(v);
    float yaw=atanf(a)-atan2f(u,cosf(tilt)-v*sinf(tilt));
    return make_float2(yaw,tilt);
}
// Per-axis input that has yet to appear in the captured image.
// Limit the carry to recent movement and reject inconsistent observations.
__device__ void reconcile(float* state,float input,float measured,float spread){
    float carry=state[0],last=state[2];
    float magnitude=fabsf(input)+fabsf(carry)+fabsf(last);
    float cap=fminf(.105f,1.1f*(fabsf(input)+fabsf(last)));
    float low=fminf(0.f,carry)+fminf(0.f,input)+fminf(0.f,last);
    float high=fmaxf(0.f,carry)+fmaxf(0.f,input)+fmaxf(0.f,last);
    float confidence=coverage(spread-.0025f,.012f);
    float observed=fminf(high,fmaxf(low,measured))*confidence;
    float pending=carry+input-observed;
    // An overshoot after a stop should never cause a reverse turn.
    if(input==0.f && pending*carry<=0) pending=0;
    if(input==0.f && last==0.f) pending=0;
    if(magnitude<.00001f) observed=0;
    state[0]=fminf(cap,fmaxf(-cap,pending*confidence));
    state[1]=observed;
    state[2]=input;
}
#ifdef __CUDACC__
extern "C" __global__ void track(const short2* field,int pitch,int w,int h,
                                 float dx,float dy,float* state){
    __shared__ float xs[128],ys[128];
    int i=threadIdx.x;
    int bx=min((w-1)/4,int((.17f+.66f*((i%16)+.5f)/16)*w*.25f));
    int by=min((h-1)/4,int((.22f+.41f*((i/16)+.5f)/8)*h*.25f));
    float2 sample=angles(4*bx+1.5f,4*by+1.5f,w,h,motion(field,pitch,bx,by));
    xs[i]=sample.x; ys[i]=sample.y;
    __syncthreads();
    for(int k=2;k<=128;k*=2) for(int j=k/2;j;j/=2){
        int p=i^j;
        if(i<p){
            bool up=(i&k)==0;
            float a=xs[i],b=xs[p],c=ys[i],d=ys[p];
            xs[i]=up?fminf(a,b):fmaxf(a,b);
            xs[p]=up?fmaxf(a,b):fminf(a,b);
            ys[i]=up?fminf(c,d):fmaxf(c,d);
            ys[p]=up?fmaxf(c,d):fminf(c,d);
        }
        __syncthreads();
    }
    if(i==0){
        reconcile(state,dx,.5f*(xs[63]+xs[64]),xs[95]-xs[32]);
        reconcile(state+3,dy,.5f*(ys[63]+ys[64]),ys[95]-ys[32]);
    }
}
#endif
__device__ int luma(uchar4 p){return (29*p.x+150*p.y+77*p.z+128)>>8;}
__device__ float selective(int x,int y,int w,int h,unsigned mask,int radius,
    const uchar4* color,int stride,const unsigned char* prev,int prevPitch,
    const short2* field,int pitch){
    float region=protect(x,y,w,h,mask,radius);
    if(region<=0 || (mask&16)) return region;
    if(!prev || !field){
        // No temporal evidence. Keep the center exact and emphasize HUD edges.
        float fixedCenter=(mask&2)?protect(x,y,w,h,2,radius):0.f;
        int g=luma(color[y*stride+x]);
        float edge=fmaxf(fabsf(float(g)-luma(color[y*stride+min(w-1,x+2)])),
                          fabsf(float(g)-luma(color[min(h-1,y+2)*stride+x])));
        float model=(mask&4)?protect(x,y,w,h,mask&12,radius):0.f;
        return fmaxf(fixedCenter,region*fmaxf(model,1.f-coverage(edge-18.f,45.f)));
    }
    float center=(mask&2)?protect(x,y,w,h,2,radius):0.f;
    if(center>=1.f) return 1.f;
    // Sparse cross in the current and previous real captures. Flat surfaces
    // are weak evidence even when optical flow reports zero displacement.
    int dx=(x>=2 && x+2<w)?2:0,dy=(y>=2 && y+2<h)?2:0;
    int gray=luma(color[y*stride+x]);
    float diff=fabsf(float(gray)-prev[y*prevPitch+x]),edge=0.f,total=diff;
    for(int j=0;j<4;++j){
        int xx=x+(j==0?dx:j==1?-dx:0),yy=y+(j==2?dy:j==3?-dy:0);
        int g=luma(color[yy*stride+xx]);
        edge=fmaxf(edge,fabsf(float(g-gray)));
        total+=fabsf(float(g)-prev[yy*prevPitch+xx]);
    }
    float2 local=motion(field,pitch,x/4,y/4);
    float speed2=local.x*local.x+local.y*local.y;
    float stationary=coverage(speed2-.25f,2.f);
    float stable=coverage(total-12.f,76.f)*coverage(diff-4.f,25.f);
    float detail=1.f-coverage(edge-4.f,22.f);
    float evidence=fmaxf(stable*(.12f+.88f*detail),stationary*detail);
    if((mask&4) && y>h*.49f){
        float gun=protect(x,y,w,h,mask&12,radius);
        evidence=fmaxf(evidence,gun*coverage(speed2-1.f,15.f)*(.32f+.68f*detail));
    }
    return fmaxf(center,region*evidence);
}
extern "C" __global__ void predict(const uchar4* color,int stride,const short2* field,
    int pitch,uchar4* dst,int w,int h,float fraction,unsigned mask,int radius,
    float yaw,float tilt,float oldYaw,float oldPitch,const unsigned char* prev,int prevPitch,const float* state){
    int x=blockIdx.x*blockDim.x+threadIdx.x, y=blockIdx.y*blockDim.y+threadIdx.y;
    if(x>=w||y>=h) return;
    int i=y*w+x;
    if(state){
        yaw=fmaxf(-.35f,fminf(.35f,yaw+state[0]));
        tilt=fmaxf(-.35f,fminf(.35f,tilt+state[3]));
        oldYaw=state[1]; oldPitch=state[4];
        if(!fraction && !yaw && !tilt){dst[i]=color[y*stride+x];return;}
    }
    float keep=(mask&7)?selective(x,y,w,h,mask,radius,color,stride,prev,prevPitch,field,pitch):0.f;
    if(keep>=1.f){dst[i]=color[y*stride+x];return;}
    float gx=fmaxf(0.f,(x-1.5f)*.25f),gy=fmaxf(0.f,(y-1.5f)*.25f);
    int a=int(gx),b=int(gy),c=min(a+1,(w-1)/4),d=min(b+1,(h-1)/4);
    float2 v=make_float2(0,0);
    if(field) v=blend(blend(motion(field,pitch,a,b),motion(field,pitch,c,b),gx-a),
                   blend(motion(field,pitch,a,d),motion(field,pitch,c,d),gx-a),gy-b);
    if(yaw!=0 || tilt!=0 || oldYaw!=0 || oldPitch!=0){
        float2 old=cameraMotion(x,y,w,h,oldYaw,oldPitch);
        float2 cur=cameraMotion(x,y,w,h,yaw,tilt);
        float dot=v.x*old.x+v.y*old.y;
        float share=state ? 1.f : fminf(1.f,fmaxf(0.f,dot/(old.x*old.x+old.y*old.y+.01f)));
        v.x=fraction*(v.x-share*old.x)+cur.x;
        v.y=fraction*(v.y-share*old.y)+cur.y;
        fraction=1.f;
    }
    // Current to previous vectors give inverse sampling offsets for future output.
    float sx=fminf(w-1.f,fmaxf(0.f,x+fraction*v.x));
    float sy=fminf(h-1.f,fmaxf(0.f,y+fraction*v.y));
    if(mask&7){
        // Reject displaced samples that would duplicate the protected image.
        keep=fmaxf(keep,selective(min(w-1,int(sx+.5f)),min(h-1,int(sy+.5f)),w,h,
            mask,radius,color,stride,prev,prevPitch,field,pitch));
        sx=mixf(sx,float(x),keep);
        sy=mixf(sy,float(y),keep);
    }
    int l=int(sx),r=min(w-1,l+1),t=int(sy),z=min(h-1,t+1);
    uchar4 A=color[t*stride+l],B=color[t*stride+r],C=color[z*stride+l],D=color[z*stride+r];
    #define SAMPLE(k) channel(A.k,B.k,C.k,D.k,sx-l,sy-t)
    dst[i]=make_uchar4(SAMPLE(x),SAMPLE(y),SAMPLE(z),255);
}

// V6. Conditional separable filtering. No V5 cameraMotion or predict call.
#ifdef __CUDACC__
#define FG_TABLE __device__ __constant__
#else
#define FG_TABLE static const
#endif
#include "weights.h"
__device__ float clampSym(float a,float v){return fminf(v,fmaxf(-v,a));}
__device__ float conditioned(float input,float old,float local,float age){
    float d=clampSym(local-old,14);
    float residual=response[1]*d+response[2]*clampSym(d,1)+response[3]*clampSym(d,6)+response[4]*d;
    return clampSym(response[0]*input+age*residual,16);
}
__device__ unsigned char byte6(float v){
    return (unsigned char)__float2int_rn(fmaxf(0.f,fminf(255.f,v)));
}
extern "C" __global__ void condition6(const uchar4* color,int stride,const short2* field,
   int pitch,uchar4* masked,int w,int h,float age,unsigned mask,int radius,
   float mx,float my,float ox,float oy,const unsigned char* prev,int prevPitch,
   const float* state,float2* code){
    int x=blockIdx.x*blockDim.x+threadIdx.x,y=blockIdx.y*blockDim.y+threadIdx.y;
    if(x>=w || y>=h) return;
    int i=y*w+x;
    uchar4 pixel=color[y*stride+x];
    pixel.w=(mask&7)?byte6(255*selective(x,y,w,h,mask,radius,color,stride,prev,prevPitch,field,pitch)):0;
    masked[i]=pixel;
    if(state){mx+=state[0];my+=state[3];ox=state[1];oy=state[4];}
    float2 local=make_float2(0,0);
    if(field && age>0){
        float u=fmaxf(0.f,(x-1.5f)*.25f),v=fmaxf(0.f,(y-1.5f)*.25f);
        int a=int(u),b=int(v),c=min(a+1,(w-1)/4),d=min(b+1,(h-1)/4);
        local=blend(blend(motion(field,pitch,a,b),motion(field,pitch,c,b),u-a),
                    blend(motion(field,pitch,a,d),motion(field,pitch,c,d),u-a),v-b);
    }
    // Screen position, incremental mouse angle and past input as local features.
    float f=h*(2.f/3.f),u=(x+.5f-w*.5f)/f,v=(y+.5f-h*.5f)/f;
    float xx=f*(1+u*u),xy=f*u*v,yy=f*(1+v*v);
    code[i]=make_float2(conditioned(xx*mx+xy*my,xx*ox+xy*oy,local.x,age),
                        conditioned(yy*my+xy*mx,yy*oy+xy*ox,local.y,age));
}
__device__ float edge6(float a,float b,float c,float d,float e,float dist){
    float out=0;
    for(int j=0;j<12;j++){
        const float* k=edgeW+6*j;
        float h=edgeB[j]+(k[0]*(b-a)+k[1]*(c-a)+k[2]*(d-a)+k[3]*(e-a))/255.f+
                k[4]*(dist/16.f)+k[5]*(a/255.f-.5f);
        out+=fmaxf(h,0.f)*edgeV[j];
    }
    return a+255.f*clampSym(out,.12f)*fminf(1.f,dist);
}
extern "C" __global__ void filter6(const uchar4* src,const uchar4* orig,uchar4* dst,
                                  const float2* code,int w,int h,int vertical,uchar4* result){
    int x=blockIdx.x*blockDim.x+threadIdx.x,y=blockIdx.y*blockDim.y+threadIdx.y;
    if(x>=w || y>=h) return;
    int i=y*w+x,step=vertical?w:1,n=vertical?h:w,p=vertical?y:x;
    float center=vertical?code[i].y:code[i].x;
    uchar4 original=orig[i];
    float keep=original.w/255.f;
    float r=0,g=0,b=0;
    float outside=fmaxf(-p-center,p+center-(n-1));
    if(keep>=1.f){r=original.x;g=original.y;b=original.z;}
    else if(outside>0 && n>=5){
        int edge=center<0?i-p*step:i+(n-1-p)*step;
        int inc=center<0?step:-step;
        uchar4 A=src[edge],B=src[edge+inc],C=src[edge+2*inc],D=src[edge+3*inc],E=src[edge+4*inc];
        #define EDGE6(q) edge6(A.q,B.q,C.q,D.q,E.q,outside)
        r=EDGE6(x);g=EDGE6(y);b=EDGE6(z);
        #undef EDGE6
    }else{
        float sum=0,blocked=0;
        // Fixed neighborhood. Evaluate only nonzero coefficients of the learned basis.
        for(int t=-16;t<=16;t++){
            float z=4*fabsf(float(t)-center);
            if(z>=16) continue;
            int j=min(15,int(z));
            float coeff=mixf(synthesis[j],synthesis[j+1],z-j);
            int q=min(n-1,p+t); if(q<0)q=0;
            uchar4 v=src[i+(q-p)*step];
            blocked+=fmaxf(0.f,coeff)*(v.w/255.f);
            r+=v.x*coeff;g+=v.y*coeff;b+=v.z*coeff;sum+=coeff;
        }
        float inv=1.f/fmaxf(.25f,sum);
        r*=inv;g*=inv;b*=inv;
        keep=fmaxf(keep,fminf(1.f,blocked));
    }
    dst[i]=make_uchar4(byte6(mixf(r,original.x,keep)),byte6(mixf(g,original.y,keep)),
                       byte6(mixf(b,original.z,keep)),vertical?255:original.w);
    if(result) result[i]=dst[i];
}
extern "C" __global__ void step7(const uchar4* color,int stride,const short2* field,
   int pitch,uchar4* masked,int w,int h,float age,unsigned mask,int radius,
   float mx,float my,float ox,float oy,const unsigned char* prev,int prevPitch,
   const float* state,float2* code,const uchar4* history,int fresh){
    int x=blockIdx.x*blockDim.x+threadIdx.x,y=blockIdx.y*blockDim.y+threadIdx.y;
    if(x>=w || y>=h) return;
    int i=y*w+x;
    uchar4 pixel=color[y*stride+x];
    pixel.w=(mask&7)?byte6(255*selective(x,y,w,h,mask,radius,color,stride,prev,prevPitch,field,pitch)):0;
    if(!fresh && pixel.w<255){
        uchar4 last=history[i];
        float k=pixel.w/255.f;
        pixel.x=byte6(mixf(last.x,pixel.x,k));
        pixel.y=byte6(mixf(last.y,pixel.y,k));
        pixel.z=byte6(mixf(last.z,pixel.z,k));
    }
    masked[i]=pixel;
    if(state){
        if(fresh){mx+=state[0];my+=state[3];}
        ox=state[1];oy=state[4];
    }
    float2 local=make_float2(0,0);
    if(field && age>0){
        float u=fmaxf(0.f,(x-1.5f)*.25f),v=fmaxf(0.f,(y-1.5f)*.25f);
        int a=int(u),b=int(v),c=min(a+1,(w-1)/4),d=min(b+1,(h-1)/4);
        local=blend(blend(motion(field,pitch,a,b),motion(field,pitch,c,b),u-a),
                    blend(motion(field,pitch,a,d),motion(field,pitch,c,d),u-a),v-b);
    }
    // Screen position, incremental mouse angle and past input as local features.
    float f=h*(2.f/3.f),u=(x+.5f-w*.5f)/f,v=(y+.5f-h*.5f)/f;
    float xx=f*(1+u*u),xy=f*u*v,yy=f*(1+v*v);
    code[i]=make_float2(conditioned(xx*mx+xy*my,xx*ox+xy*oy,local.x,age),
                        conditioned(yy*my+xy*mx,yy*oy+xy*ox,local.y,age));
}
