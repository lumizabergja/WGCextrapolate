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
    float yaw,float tilt,float oldYaw,float oldPitch,const unsigned char* prev,int prevPitch){
    int x=blockIdx.x*blockDim.x+threadIdx.x, y=blockIdx.y*blockDim.y+threadIdx.y;
    if(x>=w||y>=h) return;
    int i=y*w+x;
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
        float share=fminf(1.f,fmaxf(0.f,dot/(old.x*old.x+old.y*old.y+.01f)));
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
