from pathlib import Path
root=Path("fg/source")
def sub(s,a,b):
    assert s.count(a)==1,"adaptive quality anchor mismatch: "+a[:160]
    return s.replace(a,b,1)
def edit(n,f):
    p=root/n;p.write_text(f(p.read_text(encoding="utf-8")),encoding="utf-8")

# A bounded freshness heuristic, not a depth estimator. The configured
# maximum is never exceeded and zero continues to disable the cap.
p=root/"jf_warp_bound.h"
s=p.read_text(encoding="utf-8")
s=sub(s,"inline bool BoundWarp(",r'''inline float AdaptiveWarpCap(float cap,double age,double interval,double flowAge,bool valid){
    if(!(cap>0))return 0;
    if(!valid||!std::isfinite(age)||!std::isfinite(interval)||!std::isfinite(flowAge)||
       age<0||interval<=0||flowAge<0)return cap*.5f;
    const double cadence=std::clamp(interval,3.,50.);
    const double freshness=1.-std::clamp((flowAge-cadence*.5)/cadence,0.,1.);
    const double anchor=1.-std::clamp((age-cadence)/cadence,0.,1.);
    return cap*float(.5+.5*freshness*anchor);
}
inline bool BoundWarp(''')
p.write_text(s,encoding="utf-8")

# Existing final pass: CPU computes the uniform rotation coefficients
# once. When NGX disagrees with the analytic sample, reconstruct from
# the four original texels, using bounded edge-directed interpolation
# only across a coherent edge. No overshoot or extra image allocation.
def compositor(s):
    s=sub(s,"    float sy,cy,sp,cp;\n    sincos(delta.x,sy,cy);sincos(delta.y,sp,cp);",
      "    const float sy=history.x,cy=history.y,sp=realDelta.x,cp=realDelta.y;")
    s=sub(s,"float4 PSNative(V i):SV_Target{",r'''
float Luma(float3 c){return dot(c,float3(.2126,.7152,.0722));}
float4 EdgeReference(float2 uv,float4 linearRef){
    const float2 pos=uv/pixel-.5;
    const int2 a=int2(floor(pos)),last=int2(round(1/pixel))-1;
    const int2 p00=clamp(a,int2(0,0),last);
    const int2 p10=clamp(a+int2(1,0),int2(0,0),last);
    const int2 p01=clamp(a+int2(0,1),int2(0,0),last);
    const int2 p11=clamp(a+int2(1,1),int2(0,0),last);
    float4 a00=picture.Load(int3(p00,0)),a10=picture.Load(int3(p10,0));
    float4 a01=picture.Load(int3(p01,0)),a11=picture.Load(int3(p11,0));
    const float x0=Luma(a10.rgb)-Luma(a00.rgb),x1=Luma(a11.rgb)-Luma(a01.rgb);
    const float y0=Luma(a01.rgb)-Luma(a00.rgb),y1=Luma(a11.rgb)-Luma(a10.rgb);
    const float gx=min(abs(x0),abs(x1)),gy=min(abs(y0),abs(y1));
    float2 t=frac(pos);
    // Smooth bounded interpolation across the edge normal, not a global
    // sharpen. Keep flat textures and diagonal/ambiguous edges bilinear.
    if(x0*x1>0 && gx>2*gy+.035){
        t.x=lerp(t.x,t.x*t.x*(3-2*t.x),.35*smoothstep(.035,.18,gx));
    }else if(y0*y1>0 && gy>2*gx+.035){
        t.y=lerp(t.y,t.y*t.y*(3-2*t.y),.35*smoothstep(.035,.18,gy));
    }else return linearRef;
    return lerp(lerp(a00,a10,t.x),lerp(a01,a11,t.x),t.y);
}
float4 PSNative(V i):SV_Target{''')
    s=sub(s,"    [branch] if(MaskAt(srcP)>.5)return base;",
      r'''    [branch] if(MaskAt(srcP)>.5)return base;
    // The bilinear source footprint must not drag protected HUD pixels
    // into the moving world. Native pixel restore wins at those boundaries.
    [branch] if(flowIndex>.5){
        const int2 a=int2(floor(suv/pixel-.5));
        const int2 last=int2(round(1/pixel))-1;
        if(max(max(MaskAt(clamp(a,int2(0,0),last)),MaskAt(clamp(a+int2(1,0),int2(0,0),last))),
               max(MaskAt(clamp(a+int2(0,1),int2(0,0),last)),MaskAt(clamp(a+int2(1,1),int2(0,0),last))))>.5)return base;
    }''')
    s=sub(s,"    float4 outColor=lerp(ref,ngx,confidence);",
      """    float4 corrected=ref;
    [branch] if(error>.045)corrected=EdgeReference(suv,ref);
    float4 outColor=lerp(corrected,ngx,confidence);""")
    s=sub(s,"            p.keyR=mask?(UINT(p.keyR)==index_?1.f:2.f):0.f;",
      """            p.keyR=mask?(UINT(p.keyR)==index_?1.f:2.f):0.f;
            // History/realDelta fields are no longer needed by the mask or
            // NGX here; repurpose their four existing shader constants.
            p.historyX=sinf(p.dx);p.historyY=cosf(p.dx);
            p.realDx=sinf(p.dy);p.realDy=cosf(p.dy);""")

    # GPU timestamps bracket the existing final compositor. Ring slot
    # ownership already provides a completion fence; never block on query.
    s=sub(s,"JfNativeLatewarp native_;",
      """JfNativeLatewarp native_;
    ComPtr<ID3D12QueryHeap> costQueries_;
    ComPtr<ID3D12Resource> costReadback_;
    UINT64 costHz_{};bool costPending_[Ring]{};
    double costSeconds_=0.;""")
    s=sub(s,"        auto desc=back->GetDesc();w_=UINT(desc.Width);h_=desc.Height;",
      """        auto desc=back->GetDesc();w_=UINT(desc.Width);h_=desc.Height;
        D3D12_QUERY_HEAP_DESC qd{};qd.Type=D3D12_QUERY_HEAP_TYPE_TIMESTAMP;qd.Count=Ring*2;
        if(SUCCEEDED(queue->GetTimestampFrequency(&costHz_))&&costHz_&&
           SUCCEEDED(dev->CreateQueryHeap(&qd,IID_PPV_ARGS(&costQueries_)))){
            costReadback_=jf::Buf(dev,Ring*2*sizeof(UINT64),D3D12_HEAP_TYPE_READBACK,D3D12_RESOURCE_STATE_COPY_DEST);
        }""")
    s=sub(s,"    bool Available(UINT64 completed) const {",
      """    LONGLONG PollCost(UINT64 completed,LONGLONG qpcFrequency){
        if(costReadback_&&costHz_){
            for(UINT i=0;i<Ring;++i)if(costPending_[i]&&busy_[i]<=completed){
                const SIZE_T offset=SIZE_T(i)*2*sizeof(UINT64);
                D3D12_RANGE r{offset,offset+2*sizeof(UINT64)};void* ptr=nullptr;
                if(SUCCEEDED(costReadback_->Map(0,&r,&ptr))){
                    const auto* t=reinterpret_cast<const UINT64*>(static_cast<const BYTE*>(ptr)+offset);
                    if(t[1]>t[0]){
                        const double seconds=double(t[1]-t[0])/double(costHz_);
                        if(seconds>0&&seconds<.1)costSeconds_=std::max(seconds,costSeconds_*.875+seconds*.125);
                    }
                    D3D12_RANGE none{0,0};costReadback_->Unmap(0,&none);
                }
                costPending_[i]=false;
            }
        }
        return LONGLONG(costSeconds_*double(qpcFrequency));
    }
    bool Available(UINT64 completed) const {""")
    s=sub(s,'HR(l->Reset(alloc_[slot].Get(),nullptr),"V130 reset");',
      '''HR(l->Reset(alloc_[slot].Get(),nullptr),"V130 reset");
        // A slot is never overwritten before its preceding fence completes.
        // PollCost is called by the scheduler before Submit.
        const bool measure=costReadback_!=nullptr&&(p.dx!=0.f||p.dy!=0.f);
        if(measure)l->EndQuery(costQueries_.Get(),D3D12_QUERY_TYPE_TIMESTAMP,slot*2);''')
    s=sub(s,'        HR(l->Close(),"V130 final close");',
      '''        if(measure){
            l->EndQuery(costQueries_.Get(),D3D12_QUERY_TYPE_TIMESTAMP,slot*2+1);
            l->ResolveQueryData(costQueries_.Get(),D3D12_QUERY_TYPE_TIMESTAMP,slot*2,2,costReadback_.Get(),UINT64(slot)*2*sizeof(UINT64));
        }
        costPending_[slot]=measure;
        HR(l->Close(),"V130 final close");''')
    return s
edit("v130_protected_warp.h",compositor)

def main(s):
    s=sub(s,"const bool doWarp=learned && jf::BoundWarp(sx,sy,float(d.height),float(jf::maxWarpPixels));",
      """const double ageMs=1000.*double(std::max<LONGLONG>(0,lateNow.QuadPart-latestTime))/double(freq);
                    const double intervalMs=1000.*double(realInterval)/double(freq);
                    const double flowAgeMs=jfFlow>=0?1000.*double(std::max<LONGLONG>(0,latestTime-jfT1[jfFlow]))/double(freq):1e9;
                    const float cap=jf::AdaptiveWarpCap(float(jf::maxWarpPixels),ageMs,intervalMs,flowAgeMs,jfFlow>=0);
                    const bool doWarp=learned && jf::BoundWarp(sx,sy,float(d.height),cap);""")
    s=sub(s,"LONGLONG specStart=0,specLatency=freq/2000;",
      "LONGLONG specStart=0,specLatency=freq/2000,warpBudget=0;")
    s=sub(s,"std::max({pressure,jitter/2,gpuCost+freq/10000,specLatency})",
      "std::max({pressure,jitter/2,gpuCost+freq/10000,specLatency,warpBudget+freq/10000})")
    s=sub(s,"                const auto warpDeadline=(!v130WarpEnabled_",
      """                if(v130WarpEnabled_)warpBudget=std::min(displayStep,
                    d.v130Warp.PollCost(d.frameFence->GetCompletedValue(),freq));
                const auto warpDeadline=(!v130WarpEnabled_""")
    s=sub(s,"?std::max(nextWarp,realGuardEnd(now.QuadPart)):std::max(nextWarp,now.QuadPart+minStep));",
      "?std::max(nextWarp,realGuardEnd(now.QuadPart+warpBudget)):std::max(nextWarp,now.QuadPart+minStep));")
    return s
edit("main.cpp",main)

# Warp-local WMMA fast path for an exactly zero feature tile. All 32
# lanes vote together; a warp has private shared-memory slices. Replace
# block barriers with warp barriers to avoid divergence deadlocks.
def tensor(s):
    s=sub(s," @!%p1 bra FEATURES_DONE;"," setp.ne.u32 %p5,0,0;\n @!%p1 bra FEATURES_DONE;")
    anchor=" mov.b32 %r26,{%hh0,%hh1};"
    assert s.count(anchor)==4
    s=s.replace(anchor,anchor+"\n setp.ne.u32 %p7,%r26,0;\n or.pred %p5,%p5,%p7;")
    s=sub(s," FEATURES_DONE:\n bar.sync 0;",
      """ FEATURES_DONE:
 bar.warp.sync 0xffffffff;
 vote.sync.any.pred %p6,%p5,0xffffffff;
 @!%p6 bra COPY_RAW;""")
    s=sub(s," bar.sync 0;\n @!%p2 bra FINISH;"," bar.warp.sync 0xffffffff;\n @!%p2 bra FINISH;")
    s=sub(s," WRITE:\n mul.wide.u32"," COPY_RAW:\n @!%p2 bra FINISH;\n WRITE:\n mul.wide.u32")
    return s
edit("jf_tensor_refine.ptx",tensor)
def cuda(s):
    a=s.index('R"JFTENSOR(')+len('R"JFTENSOR(');b=s.index(')JFTENSOR";',a)
    return s[:a]+tensor(s[a:b])+s[b:]
edit("nvof_cuda_bridge.cpp",cuda)

p=Path("fg/tests/jf_warp_bound.cpp")
s=p.read_text(encoding="utf-8")
s=sub(s," float x=12,y=-5;",
  """ assert(jf::AdaptiveWarpCap(24,4,16,0,true)==24);
 assert(jf::AdaptiveWarpCap(24,4,16,100,true)==12);
 assert(jf::AdaptiveWarpCap(24,100,16,0,true)==12);
 assert(jf::AdaptiveWarpCap(24,4,16,0,false)==12);
 assert(jf::AdaptiveWarpCap(0,4,16,0,false)==0);
 assert(jf::AdaptiveWarpCap(24,4,16,16,true)>12&&jf::AdaptiveWarpCap(24,4,16,16,true)<24);
 float x=12,y=-5;""")
p.write_text(s,encoding="utf-8")
print("Adaptive warp cap, bounded edge reconstruction, per-anchor rotation constants, nonblocking GPU timestamps, zero-feature WMMA fast path.")
