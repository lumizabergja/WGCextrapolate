from pathlib import Path
root=Path("fg/source")
def sub(s,a,b):
    assert s.count(a)==1,"anchor mismatch: "+a[:110]
    return s.replace(a,b,1)
def edit(name,f):
    p=root/name
    p.write_text(f(p.read_text(encoding="utf-8")),encoding="utf-8")

# Only prediction is tapered. Actual raw counts are never smoothed.
def prediction(s):
    s=sub(s,"const double ms=std::max(0.,cap*stability-age);",
      """const double freshness=std::clamp((1.5-age)/.75,0.,1.);
    const double ms=std::max(0.,cap*stability-age)*freshness;""")
    return s
edit("jf_prediction.h",prediction)

def mouse(s):
    s=sub(s,"void Publish(const FitResult& r){fit[0]=r.f[0];fit[1]=r.f[1];delay_ms=r.delay;}",
'''void Publish(const FitResult& r){
    // Refits change calibration, not input. Retain reliable gains through
    // transient weak observations, and limit drift from a single noisy fit.
    static unsigned long long publishedEpoch=~0ull;
    static unsigned misses[2]{};
    if(publishedEpoch!=fitEpoch){publishedEpoch=fitEpoch;misses[0]=misses[1]=0;}
    const bool had=fit[0].ok||fit[1].ok;
    for(int k=0;k<2;++k){
        if(!r.f[k].ok){
            if(++misses[k]>=4)fit[k]=r.f[k];
            continue;
        }
        misses[k]=0;
        if(!fit[k].ok){fit[k]=r.f[k];continue;}
        auto gain=[](double a,double b){
            const double bound=std::max(.015,std::abs(a)*.10);
            return a+std::clamp((b-a)*.25,-bound,bound);
        };
        const double gx=gain(fit[k].gx,r.f[k].gx),gy=gain(fit[k].gy,r.f[k].gy);
        fit[k]=r.f[k];fit[k].gx=gx;fit[k].gy=gy;
    }
    if(r.f[0].ok||r.f[1].ok)
        delay_ms=had?delay_ms+std::clamp((r.delay-delay_ms)*.25,-1.,1.):r.delay;
}''')
    # Self-test retains exact batch-fit behavior, independent of live smoothing.
    s=sub(s,"void Refit(){Publish(CalculateFit(obs,Snapshot()));} // synchronous self-test only",
      "void Refit(){auto r=CalculateFit(obs,Snapshot());fit[0]=r.f[0];fit[1]=r.f[1];delay_ms=r.delay;} // synchronous self-test only")
    s=sub(s,"    if (!fit[0].ok && !fit[1].ok) return false;",
'''    // Keep a single calibration for an entire real-image anchor. A worker
    // publication cannot suddenly change the pose of an already displayed image.
    static LONGLONG anchor=0;
    static unsigned long long epoch=~0ull;
    static Fit anchorFit[2];static double anchorDelay=0.;
    if(anchor!=t_frame||epoch!=fitEpoch){
        anchor=t_frame;epoch=fitEpoch;
        anchorFit[0]=fit[0];anchorFit[1]=fit[1];anchorDelay=delay_ms;
    }
    if(!anchorFit[0].ok&&!anchorFit[1].ok)return false;''')
    s=sub(s,"(LONGLONG)(delay_ms * QpcFreq() / 1000.0), t_now, c);",
      "(LONGLONG)(anchorDelay * QpcFreq() / 1000.0), t_now, c);")
    s=sub(s,"if (fit[k].ok) { sx += (float)(fit[k].gx * c[k][0]); sy += (float)(fit[k].gy * c[k][1]); }",
      "if (anchorFit[k].ok) { sx += (float)(anchorFit[k].gx * c[k][0]); sy += (float)(anchorFit[k].gy * c[k][1]); }")
    s=sub(s,"const auto& gain=fit[last[3].held];","const auto& gain=anchorFit[last[3].held];")
    return s
edit("jf_mouse.cpp",mouse)

def compositor(s):
    s=sub(s,"bool worldReady_{};","bool worldReady_{};UINT64 maskGeneration_[2]{};")
    s=sub(s,"worldReady_=false;native_.Invalidate();}","worldReady_=false;maskGeneration_[0]=maskGeneration_[1]=0;native_.Invalidate();}")
    s=sub(s,"Params p,ID3D12Resource* generatedSource){","Params p,ID3D12Resource* generatedSource,UINT64 maskGeneration){")
    s=sub(s,'''                Barrier(l,mask,Read,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
                maskPass_.Run(l,flowIndex,&constants,maskW_,maskH_);
                Barrier(l,mask,D3D12_RESOURCE_STATE_UNORDERED_ACCESS,npsr);''',
'''                // One identical no-warp mask per completed real flow generation.
                // Repeated camera refreshes do not rerun the protection shader.
                if(maskGeneration_[flowIndex]!=maskGeneration||maskGeneration==0){
                    Barrier(l,mask,Read,D3D12_RESOURCE_STATE_UNORDERED_ACCESS);
                    maskPass_.Run(l,flowIndex,&constants,maskW_,maskH_);
                    Barrier(l,mask,D3D12_RESOURCE_STATE_UNORDERED_ACCESS,npsr);
                    maskGeneration_[flowIndex]=maskGeneration;
                    native_.Invalidate();
                }else Barrier(l,mask,Read,npsr);''')
    return s
edit("v130_protected_warp.h",compositor)
def main(s):
    s=sub(s,"            UINT64 jfObserved[2]{};",
      "            float jfCacheResidualX=0.f,jfCacheResidualY=0.f;\n            UINT64 jfObserved[2]{};")
    s=sub(s,"if(real)v130CacheAlpha=0.f;else if(!reuseWarp)v130CacheAlpha=v130SpecAlpha;",
      "if(real){v130CacheAlpha=0.f;jfCacheResidualX=jfCacheResidualY=0.f;}else if(!reuseWarp)v130CacheAlpha=v130SpecAlpha;")
    s=sub(s,'''                    if(!real && jfFlow>=0 && jfT1[jfFlow]==latestTime){
                        // Extrapolation already contains the previous interval's camera flow.
                        sx+=v130CacheAlpha*jfMedianX[jfFlow]*float(d.width)/d.sourceWidth;
                        sy+=v130CacheAlpha*jfMedianY[jfFlow]*float(d.height)/d.sourceHeight;
                    }''',
'''                    if(!real&&!reuseWarp){
                        jfCacheResidualX=jfCacheResidualY=0.f;
                        if(jfFlow>=0&&jfT1[jfFlow]==latestTime){
                            jfCacheResidualX=v130CacheAlpha*jfMedianX[jfFlow]*float(d.width)/d.sourceWidth;
                            jfCacheResidualY=v130CacheAlpha*jfMedianY[jfFlow]*float(d.height)/d.sourceHeight;
                        }
                    }
                    // The residual belongs to the cached prediction, not to
                    // whichever median happens to finish on a later refresh.
                    if(!real){sx+=jfCacheResidualX;sy+=jfCacheResidualY;}''')
    s=sub(s,"(!real&&!reuseWarp)?d.v129Surface.Get():nullptr);",
      "(!real&&!reuseWarp)?d.v129Surface.Get():nullptr,jfFlow>=0?jfObserved[jfFlow]:0);")
    # Do not add a speculative LateWarp job behind a busy final GPU queue.
    # Real frames bypass this gate. A new mailbox interrupts the fence wait.
    s=sub(s,"                    if(newRealReady())continue;\n                    LARGE_INTEGER finalNow{};",
'''                    if(newRealReady())continue;
                    if(v130WarpEnabled_&&d.frameFence->GetCompletedValue()<lastGpuDone){
                        LARGE_INTEGER busyNow{};QueryPerformanceCounter(&busyNow);
                        waitPrediction(busyNow.QuadPart+minStep,2,d.frameFence.Get(),lastGpuDone);
                        continue;
                    }
                    LARGE_INTEGER finalNow{};''')
    return s
edit("main.cpp",main)

p=Path("fg/tests/jf_prediction.cpp")
s=p.read_text(encoding="utf-8")
s=sub(s,"assert(AdaptiveLead(s,2,3).ms==0);",
"""assert(AdaptiveLead(s,2,3).ms==0);
 assert(AdaptiveLead(s,1.49,3).ms<.03);
 assert(AdaptiveLead(s,.5,3).ms>AdaptiveLead(s,1.25,3).ms);""")
p.write_text(s,encoding="utf-8")
print("Stable LateWarp: per-anchor calibration, prediction freshness taper, cached protection masks, residual continuity and speculative GPU admission.")
