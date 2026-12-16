
// NVOFA current -> previous displacement, S10.5 fixed point in native pixels.
__device__ float2 ofCell(const char* f,int pitch,int gw,int gh,int x,int y){
    x=max(0,min(gw-1,x));y=max(0,min(gh-1,y));
    short2 p=reinterpret_cast<const short2*>(f+y*pitch)[x];
    return make_float2(p.x/32.f,p.y/32.f);
}
__device__ float2 ofLerp(float2 a,float2 b,float t){return make_float2(a.x+(b.x-a.x)*t,a.y+(b.y-a.y)*t);}
__device__ float2 ofSample(const char* f,int pitch,int gw,int gh,float x,float y){
    float u=(x+.5f)*.5f-.5f,v=(y+.5f)*.5f-.5f;
    int l=int(floorf(u)),t=int(floorf(v));float a=u-l,b=v-t;
    return ofLerp(ofLerp(ofCell(f,pitch,gw,gh,l,t),ofCell(f,pitch,gw,gh,l+1,t),a),
                  ofLerp(ofCell(f,pitch,gw,gh,l,t+1),ofCell(f,pitch,gw,gh,l+1,t+1),a),b);
}
__device__ bool ofInside(float x,float y,int w,int h){return x>=0&&y>=0&&x<=w-1&&y<=h-1;}
__device__ Gray ofLuma(const Gray* p,int w,int h,float x,float y){
    int l=int(x),t=int(y),r=min(w-1,l+1),b=min(h-1,t+1);
    return mix4(p[t*w+l],p[t*w+r],p[b*w+l],p[b*w+r],x-l,y-t);
}
extern "C" __global__ void ofInput2(const Gray* src,Gray* dst,int pitch,int w,int h){
    int x=blockIdx.x*blockDim.x+threadIdx.x,y=blockIdx.y*blockDim.y+threadIdx.y;
    if(x<w&&y<h)dst[y*pitch+x]=src[y*w+x];
}
extern "C" __global__ void ofHudShift(const char* f,int pitch,int gw,int gh,int w,int h,int* shift){
    // Only for the existing V1 static/HUD mask: robust median of nine OFA samples.
    // The actual predictor uses the full local vector field, not this global summary.
    float xs[9],ys[9];
    for(int i=0;i<9;++i){
        auto v=ofSample(f,pitch,gw,gh,(.2f+.3f*(i%3))*(w-1),(.27f+.22f*(i/3))*(h-1));
        xs[i]=-v.x;ys[i]=-v.y;
    }
    for(int i=1;i<9;++i){
        float a=xs[i],b=ys[i];int j=i;
        while(j>0&&xs[j-1]>a){xs[j]=xs[j-1];--j;}xs[j]=a;
        j=i;while(j>0&&ys[j-1]>b){ys[j]=ys[j-1];--j;}ys[j]=b;
    }
    shift[2]=shift[0];shift[3]=shift[1];shift[0]=__float2int_rn(xs[4]);shift[1]=__float2int_rn(ys[4]);
    shift[4]=1;shift[5]=__float2int_rn((xs[4]-shift[0])*256.f);shift[6]=__float2int_rn((ys[4]-shift[1])*256.f);
}
extern "C" __global__ void ofPredict2(const uchar4* color,int stride,uchar4* dst,int pitch,int w,int h,float horizon,
    const char* f,int fp,const char* oldf,int oldfp,int gw,int gh,const Gray* mask,const Gray* cur,const Gray* prev,
    const float* temporal,int priorValid){
    int x=blockIdx.x*blockDim.x+threadIdx.x,y=blockIdx.y*blockDim.y+threadIdx.y;
    if(x>=w||y>=h)return;
    int i=y*w+x,o=y*pitch+x;uchar4 here=color[y*stride+x];
    dst[o]=here;
    if(horizon<=0||(mask&&mask[i]==255))return;
    auto v=ofSample(f,fp,gw,gh,float(x),float(y));
    float qx=x+horizon*v.x,qy=y+horizon*v.y;
    if(!ofInside(qx,qy,w,h))return;
    auto vv=ofSample(f,fp,gw,gh,qx,qy);
    float px=qx+vv.x,py=qy+vv.y;
    float2 old=vv;float scale=0;
    if(priorValid&&temporal[5]>0&&ofInside(px,py,w,h)){
        old=ofSample(oldf,oldfp,gw,gh,px,py);scale=temporal[5];
    }
    float ox,oy;
    advancedDisplacement(horizon,vv.x,vv.y,old.x,old.y,scale,scale>0,w,h,ox,oy);
    float sx=x+ox,sy=y+oy;
    if(!ofInside(sx,sy,w,h))return;
    auto actual=ofSample(f,fp,gw,gh,sx,sy);
    px=sx+actual.x;py=sy+actual.y;
    if(!ofInside(px,py,w,h))return;
    int l=int(sx),t=int(sy),r=min(w-1,l+1),b=min(h-1,t+1);
    int keep=0;
    if(mask)keep=max(int(mask[i]),int(ofLuma(mask,w,h,sx,sy)));
    float err=fabsf(float(ofLuma(cur,w,h,sx,sy))-ofLuma(prev,w,h,px,py))/255.f;
    float ex=(actual.x-v.x)/w,ey=(actual.y-v.y)/h;
    float conf=(1-advancedSmooth(.045f,.20f,err))*(1-advancedSmooth(.003f,.025f,sqrtf(ex*ex+ey*ey)));
    keep=max(keep,__float2int_rn(255.f*(1-conf)));
    uchar4 A=color[t*stride+l],B=color[t*stride+r],C=color[b*stride+l],D=color[b*stride+r];
    uchar4 value=make_uchar4(mix4(A.x,B.x,C.x,D.x,sx-l,sy-t),mix4(A.y,B.y,C.y,D.y,sx-l,sy-t),mix4(A.z,B.z,C.z,D.z,sx-l,sy-t),255);
    dst[o]=keep?make_uchar4(restore(value.x,here.x,keep),restore(value.y,here.y,keep),restore(value.z,here.z,keep),255):value;
}
