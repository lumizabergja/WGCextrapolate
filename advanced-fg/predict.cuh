
// Adapted from source/v117_extrapolation.h in the verified V133 source archive.
// Backward OFA displacement in native pixels -> normalized screen UV.
__device__ float2 av(float x,float y){return make_float2(x,y);}
__device__ float2 aa(float2 a,float2 b){return av(a.x+b.x,a.y+b.y);}
__device__ float2 as(float2 a,float2 b){return av(a.x-b.x,a.y-b.y);}
__device__ float2 am(float2 a,float b){return av(a.x*b,a.y*b);}
__device__ float ad(float2 a,float2 b){return a.x*b.x+a.y*b.y;}
__device__ float al(float2 a){return sqrtf(ad(a,a));}
__device__ float ac(float x,float l,float h){return fminf(h,fmaxf(l,x));}
__device__ float sm(float l,float h,float x){float t=ac((x-l)/(h-l),0,1);return t*t*(3-2*t);}
__device__ bool inside(float2 p){return p.x>=0&&p.x<=1&&p.y>=0&&p.y<=1;}
__device__ float2 cell(const char* f,int pitch,int gw,int gh,int x,int y,int w,int h){
    x=max(0,min(gw-1,x));y=max(0,min(gh-1,y));
    short2 s=reinterpret_cast<const short2*>(f+y*pitch)[x];return av(s.x/(32.f*w),s.y/(32.f*h));
}
__device__ float2 af(const char* f,int pitch,int gw,int gh,float2 p,int w,int h){
    float x=p.x*gw-.5f,y=p.y*gh-.5f;
    int l=int(floorf(x)),t=int(floorf(y));float u=x-l,v=y-t;
    float2 a=cell(f,pitch,gw,gh,l,t,w,h),b=cell(f,pitch,gw,gh,l+1,t,w,h),
           c=cell(f,pitch,gw,gh,l,t+1,w,h),d=cell(f,pitch,gw,gh,l+1,t+1,w,h);
    return aa(am(aa(am(a,1-u),am(b,u)),1-v),am(aa(am(c,1-u),am(d,u)),v));
}
__device__ uchar4 ap(const uchar4* f,int stride,int w,int h,float2 p){
    float x=ac(p.x*w-.5f,0,w-1),y=ac(p.y*h-.5f,0,h-1);
    int l=int(x),t=int(y),r=min(w-1,l+1),b=min(h-1,t+1);
    uchar4 A=f[t*stride+l],B=f[t*stride+r],C=f[b*stride+l],D=f[b*stride+r];
    return make_uchar4(mix4(A.x,B.x,C.x,D.x,x-l,y-t),mix4(A.y,B.y,C.y,D.y,x-l,y-t),mix4(A.z,B.z,C.z,D.z,x-l,y-t),255);
}
__device__ float residual(uchar4 a,uchar4 b){return (abs(int(a.x)-b.x)+abs(int(a.y)-b.y)+abs(int(a.z)-b.z))/765.f;}
__device__ uchar4 blend(uchar4 a,uchar4 b,float t){
    return make_uchar4((unsigned char)__float2int_rn(a.x+(int(b.x)-a.x)*t),(unsigned char)__float2int_rn(a.y+(int(b.y)-a.y)*t),(unsigned char)__float2int_rn(a.z+(int(b.z)-a.z)*t),255);
}
__device__ float2 med(float2 a,float2 b,float2 c){return av(a.x+b.x+c.x-fminf(a.x,fminf(b.x,c.x))-fmaxf(a.x,fmaxf(b.x,c.x)),a.y+b.y+c.y-fminf(a.y,fminf(b.y,c.y))-fmaxf(a.y,fmaxf(b.y,c.y)));}
__device__ float2 clip2(float2 v,float c){return av(ac(v.x,-c,c),ac(v.y,-c,c));}
__device__ float2 change(float2 d,float2 v,float cap){return am(d,fminf(1.f,fminf(cap,.5f*al(v)+.001f)/fmaxf(al(d),.00001f)));}
struct AdvancedStats {float2 g,gx,gy;float scene;};
extern "C" __global__ void advancedInput(const Gray* src,Gray* dst,int pitch,int w,int h){
    int x=blockIdx.x*blockDim.x+threadIdx.x,y=blockIdx.y*blockDim.y+threadIdx.y;
    if(x<w&&y<h)dst[y*pitch+x]=src[y*w+x];
}
extern "C" __global__ void advancedStats(const char* f,int fp,int gw,int gh,const uchar4* color,int stride,const uchar4* prev,int w,int h,AdvancedStats* out){
    float2 a[9];for(int i=0;i<9;++i)a[i]=af(f,fp,gw,gh,av(.2f+.3f*(i%3),.27f+.22f*(i/3)),w,h);
    float2 t=med(a[0],a[1],a[2]),m=med(a[3],a[4],a[5]),b=med(a[6],a[7],a[8]);
    float2 l=med(a[0],a[3],a[6]),r=med(a[2],a[5],a[8]);
    AdvancedStats s{};s.g=med(t,m,b);s.gx=clip2(am(as(r,l),1.f/.6f),.04f);s.gy=clip2(am(as(b,t),1.f/.44f),.04f);
    float e=0;for(int j=0;j<5;++j){float2 u=av(j==2?.5f:(j&1)?.8f:.2f,j<2?.3f:j==2?.5f:.7f),q=aa(u,af(f,fp,gw,gh,u,w,h));if(inside(q))e+=residual(ap(color,stride,w,h,u),ap(prev,w,w,h,q));}
    s.scene=sm(.19f,.32f,e*.2f);*out=s;
}
extern "C" __global__ void advancedPredict(const uchar4* color,int stride,uchar4* dst,int pitch,int w,int h,float horizon,
    const char* f,int fp,const char* oldf,int oldfp,int gw,int gh,const uchar4* prev,const AdvancedStats* st,const AdvancedStats* oldst,
    float priorScale,const Gray* mask){
    int x=blockIdx.x*blockDim.x+threadIdx.x,y=blockIdx.y*blockDim.y+threadIdx.y;if(x>=w||y>=h)return;
    uchar4 base=color[y*stride+x];int i=y*w+x,o=y*pitch+x;dst[o]=base;
    if(horizon<=.00001f||st->scene>.9f||(mask&&mask[i]==255))return;
    float2 uv=av((x+.5f)/w,(y+.5f)/h),v=af(f,fp,gw,gh,uv,w,h);
    float2 g=aa(st->g,aa(am(st->gx,uv.x-.5f),am(st->gy,uv.y-.5f)));
    float2 q=aa(uv,am(v,horizon));if(!inside(q))return;
    float2 vv=af(f,fp,gw,gh,q,w,h),local=as(vv,g),correction=av(0,0);float stable=horizon;
    if(priorScale>0&&oldst->scene<=.9f){
        float2 oldpos=aa(q,vv);
        if(inside(oldpos)){
            float2 gp=am(oldst->g,priorScale),pv=am(af(oldf,oldfp,gw,gh,oldpos,w,h),priorScale);
            float2 gd=change(as(g,gp),g,.012f),ld=change(as(local,as(pv,gp)),local,.008f);
            float reliable=1-sm(.008f,.035f,al(as(vv,pv)));
            float rev=(ad(g,gp)<0&&al(gp)>.002f)||(ad(vv,pv)<0&&al(pv)>.002f)?1.f:0.f;
            float stopping=(1-sm(.15f,.75f,al(vv)/fmaxf(al(pv),.001f)))*sm(.002f,.012f,al(pv));
            stable=horizon*(1-.55f*fmaxf(rev,stopping));
            correction=am(aa(gd,am(ld,reliable)),.35f*stable*stable*(1-rev)*(1-stopping));
        }
    }
    float agree=1-sm(.002f,.018f,al(as(v,vv)));
    float cw=(1-agree)*(1-sm(.005f,.025f,al(local)))*.35f;
    q=aa(aa(uv,am(aa(g,am(local,1-cw)),stable)),correction);if(!inside(q))return;
    float2 actual=af(f,fp,gw,gh,q,w,h),old=aa(q,actual);
    if(!inside(old)||al(actual)>.15f)return;
    uchar4 next=ap(color,stride,w,h,q),previous=ap(prev,w,w,h,old);
    float r=residual(next,previous),d=al(as(actual,v));
    float conf=(1-sm(.045f,.20f,r))*(1-sm(.003f,.025f,d));
    conf*=sm(0,.012f,fminf(fminf(q.x,q.y),fminf(1-q.x,1-q.y)));
    float recovery=(1-sm(.015f,.055f,r))*sm(.002f,.012f,d);
    uchar4 value=blend(blend(base,previous,.20f*recovery),next,conf);
    if(mask){int sx=min(w-1,max(0,int(q.x*w))),sy=min(h-1,max(0,int(q.y*h)));
        value=blend(value,base,max(int(mask[i]),int(mask[sy*w+sx]))/255.f);}
    dst[o]=value;
}
