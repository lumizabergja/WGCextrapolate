#!/usr/bin/env python3
"""Patch original FG-CUDA V1 source in place, with exact-anchor validation.
Only modifies extrapolation internals and passes the existing real-frame interval.
Usage: python apply.py <path to V1 Source directory>
"""
from pathlib import Path
import sys, shutil
root=Path(sys.argv[1]) if len(sys.argv)>1 else Path('.')
paths={n:root/n for n in ('kernels.cu','flow.h','present_loop.h')}
src={n:p.read_text(encoding='utf-8') for n,p in paths.items()}
def edit(n, old, new):
    s=src[n]
    if s.count(old)!=1:
        raise SystemExit(f'Unmodified source required: {n}: anchor matched {s.count(old)} times: {old[:80]}')
    src[n]=s.replace(old,new,1)
# Preserve original CUDA kernel interface by appending prediction parameters to a separate GPU state.
# Existing shift, search and HUD mask remain unchanged. The existing direct stream is untouched.
helper=r'''
// Algorithm-only V1 extension: V117-style bounded temporal extrapolation
// using the already-estimated global displacement, not an optical-flow engine.
__device__ float advancedSmooth(float a,float b,float x){
    float t=fminf(1.f,fmaxf(0.f,(x-a)/(b-a)));return t*t*(3.f-2.f*t);
}
__device__ void advancedDisplacement(float horizon,float dx,float dy,float px,float py,
        float scale,int priorValid,int w,int h,float& ox,float& oy){
    ox=horizon*dx;oy=horizon*dy;
    if(!priorValid||horizon<=0.f||scale<=0.f)return;
    float vx=dx/w,vy=dy/h,ux=px*scale/w,uy=py*scale/h;
    float speed=sqrtf(vx*vx+vy*vy),oldSpeed=sqrtf(ux*ux+uy*uy);
    float reversal=(vx*ux+vy*uy<0.f&&oldSpeed>.002f)?1.f:0.f;
    float stopping=(1.f-advancedSmooth(.15f,.75f,speed/fmaxf(oldSpeed,.001f)))*advancedSmooth(.002f,.012f,oldSpeed);
    float t=horizon*(1.f-.55f*fmaxf(reversal,stopping));
    float ax=vx-ux,ay=vy-uy,mag=sqrtf(ax*ax+ay*ay);
    float bound=fminf(.012f,.5f*speed+.001f);
    float correction=.35f*t*t*fminf(1.f,bound/fmaxf(mag,.00001f))*(1.f-reversal)*(1.f-stopping);
    ox=t*dx+correction*ax*w;oy=t*dy+correction*ay*h;
}
#ifndef CPU_TEST
extern "C" __global__ void advancedHistory(const int* shift,float* history,int reset,float scale){
    if(threadIdx.x||blockIdx.x)return;
    float dx=shift[0]+shift[5]/256.f,dy=shift[1]+shift[6]/256.f;
    // Previous velocity is from the preceding accepted real-frame pair only.
    history[2]=history[0];history[3]=history[1];
    history[5]=(!reset&&history[4]>0.f&&shift[4])?scale:0.f;
    history[0]=dx;history[1]=dy;history[4]=shift[4]?1.f:0.f;
}
#endif
'''
# Duplicate only the prediction kernel; the original remains available for existing tests.
s=src['kernels.cu']; anchor='extern "C" __global__ void predict('
if s.count(anchor)!=1: raise SystemExit('Unique V1 predict kernel not found')
start=s.index(anchor); brace=s.index('{',start); depth=1; end=brace+1
while depth and end<len(s):
    depth+=(s[end]=='{')-(s[end]=='}');end+=1
if depth: raise SystemExit('Unterminated prediction kernel')
original=s[start:end]
new=original.replace('void predict(', 'void advancedPredict(',1)
old='const Gray* __restrict__ mask,float fx,float fy)'
if new.count(old)!=1: raise SystemExit('V1 prediction signature differs')
new=new.replace(old,'const Gray* __restrict__ mask,float fx,float fy,const float* temporal,const Gray* curLuma,const Gray* oldLuma)',1)
old='    sourceXY(float(x),float(y),w,h,t*(dx+shift[5]/256.f),t*(dy+shift[6]/256.f),fx,fy,sx,sy);'
if new.count(old)!=1: raise SystemExit('V1 displacement expression differs')
new=new.replace(old,'''    float ox,oy;
    advancedDisplacement(t,temporal[0],temporal[1],temporal[2],temporal[3],temporal[5],temporal[5]>0.f,w,h,ox,oy);
    sourceXY(float(x),float(y),w,h,ox,oy,fx,fy,sx,sy);''',1)
# Photometric rejection of unsupported source pixels using V1's existing luma history.
old='    uchar4 A=color[a*stride+l],B=color[a*stride+r],C=color[b*stride+l],D=color[b*stride+r];'
if new.count(old)!=1: raise SystemExit('V1 bilinear source expression differs')
new=new.replace(old,'''    // Compare the selected source with its actual correspondence in the preceding real frame.
    // This rejects unsupported motion without additional color buffers, masks or capture stages.
    float px,py;
    sourceXY(sx,sy,w,h,temporal[0],temporal[1],fx,fy,px,py);
    if(px>=0&&py>=0&&px<=w-1&&py<=h-1){
        int il=int(px),it=int(py),ir=min(w-1,il+1),ib=min(h-1,it+1);
        float prior=mix4(oldLuma[it*w+il],oldLuma[it*w+ir],oldLuma[ib*w+il],oldLuma[ib*w+ir],px-il,py-it);
        float curr=mix4(curLuma[a*w+l],curLuma[a*w+r],curLuma[b*w+l],curLuma[b*w+r],sx-l,sy-a);
        int reject=__float2int_rn(255.f*advancedSmooth(.045f,.20f,fabsf(curr-prior)/255.f));
        keep=max(keep,reject);
    }
    uchar4 A=color[a*stride+l],B=color[a*stride+r],C=color[b*stride+l],D=color[b*stride+r];''',1)
src['kernels.cu']=s+'\n'+helper+'\n#ifndef CPU_TEST\n'+new+'\n#endif\n'
# Allocate only six floats of temporal GPU state. No OFA, neural model, new UI, or presenter.
edit('flow.h','    bool recover=false;','''    bool recover=false;
    CUfunction advancedHistory{},advancedPredict{};
    CUdeviceptr temporal{};
    double previousInterval=0;''')
edit('flow.h','        check(cuModuleGetFunction(&warp,module,"predict"));','''        check(cuModuleGetFunction(&warp,module,"predict"));
        check(cuModuleGetFunction(&advancedHistory,module,"advancedHistory"));
        check(cuModuleGetFunction(&advancedPredict,module,"advancedPredict"));
        check(cuMemAlloc(&temporal,6*sizeof(float)));
        check(cuMemsetD32Async(temporal,0,6,stream));''')
edit('flow.h','void prepare(CUdeviceptr color,bool continuous){','void prepare(CUdeviceptr color,bool continuous,double interval=0.){')
edit('flow.h','        if(!continuous)valid=0;','        if(!continuous){valid=0;previousInterval=0;}')
edit('flow.h','        valid=std::min(3,valid+1);','''        int resetHistory=valid<2||previousInterval<=0||interval<=0;
        float scale=resetHistory?0.f:float(std::clamp(interval/previousInterval,.25,4.));
        void* temporalArgs[]={&shift,&temporal,&resetHistory,&scale};
        check(cuLaunchKernel(advancedHistory,1,1,1,1,1,1,0,stream,temporalArgs,nullptr));
        previousInterval=interval;
        valid=std::min(3,valid+1);''')
edit('flow.h','        void* args[]={&color,&stride,&dest,&pitch,&w,&h,&fraction,&shift,&mask,&fx,&fy};\n        launch(warp,args);','''        void* args[]={&color,&stride,&dest,&pitch,&w,&h,&fraction,&shift,&mask,&fx,&fy,&temporal,&planes[0],&planes[1]};
        launch(advancedPredict,args);''')
edit('flow.h','        if(shift)cuMemFree(shift);','        if(shift)cuMemFree(shift);\n        if(temporal)cuMemFree(temporal);')
edit('present_loop.h','flow.prepare(cap.color[current],continuous);','flow.prepare(cap.color[current],continuous,delta);')
# Validate all anchors before writing anything, leave backups for a reversible comparison.
for n,p in paths.items():
    backup=p.with_name(p.name+'.original-v1')
    if backup.exists():raise SystemExit(f'Backup already exists: {backup}')
for n,p in paths.items():
    shutil.copy2(p,p.with_name(p.name+'.original-v1'))
    p.write_text(src[n],encoding='utf-8')
print('Applied algorithm-only patch. Rebuild V1 with its original build command.')