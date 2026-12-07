"""Wire the separate hardware NVOFA session into every admitted presentation.
Keep native NGX output, all image protection disabled and real capture
history unchanged. Never use the post-warp RGB as a future anchor.
"""
from pathlib import Path
root=Path("fg/source")
def sub(s,a,b):
    assert s.count(a)==1,"generated OFA anchor mismatch: "+a[:140]+" ("+str(s.count(a))+")"
    return s.replace(a,b,1)
def edit(p,f):
    p.write_text(f(p.read_text(encoding="utf-8")),encoding="utf-8")
(root/"jf-generated-ofa.h").write_text(Path("jf-generated-ofa.h").read_text(encoding="utf-8"),encoding="utf-8")
def compositor(s):
    s=sub(s,'#include "jf_original.h"','#include "jf_original.h"\n#include "jf-generated-ofa.h"')
    s=sub(s,"JfNativeLatewarp native_; ID3D12Resource* nativeFlow_[2]{};",
      """JfNativeLatewarp native_; ID3D12Resource* nativeFlow_[2]{};
    JfGeneratedOFA generatedOFA_;
    ComPtr<ID3D12CommandAllocator> genAlloc_[Ring];
    ComPtr<ID3D12GraphicsCommandList> genList_[Ring];""")
    a='        for(auto& r:real_) HR(dev->CreateCommittedResource(&hp,D3D12_HEAP_FLAG_NONE,&colorDesc,Read,nullptr,IID_PPV_ARGS(&r)),"V130 original real history");'
    s=sub(s,a,a+"""
        generatedOFA_.Init(dev,queue,real_[0].Get(),real_[1].Get(),cache_.Get(),workW_,workH_);
        for(UINT i=0;i<Ring;++i){
            HR(dev->CreateCommandAllocator(D3D12_COMMAND_LIST_TYPE_DIRECT,IID_PPV_ARGS(&genAlloc_[i])),"Generated OFA final allocator");
            HR(dev->CreateCommandList(0,D3D12_COMMAND_LIST_TYPE_DIRECT,genAlloc_[i].Get(),nullptr,IID_PPV_ARGS(&genList_[i])),"Generated OFA final list");
            HR(genList_[i]->Close(),"Generated OFA initial close");
        }""")
    a="        ID3D12Resource* mv=p.historyValid>.5f?nativeFlow_[UINT(p.keyR)]:nullptr;"
    b=r'''        ID3D12Resource* mv=p.historyValid>.5f?nativeFlow_[UINT(p.keyR)]:nullptr;
        const bool generatedFlow=true;
        if(generatedFlow){
            if(!haveReal_)throw std::runtime_error("Generated NVOFA missing real anchor");
            // Fresh extrapolated RGB always compares with latest unwarped real.
            // Real presentations and spare-slot real warps compare the real pair.
            // The first real anchor is duplicated by the existing cache initialization.
            const UINT current=cacheIsReal_?index_:2u;
            const UINT reference=cacheIsReal_?1u-index_:index_;
            auto* referenceColor=real_[reference].Get();
            // Explicitly establish compute SRV states, even when the
            // compositor's ordinary Read state is pixel-only.
            if(Read!=npsr){Barrier(l,input,Read,npsr);Barrier(l,referenceColor,Read,npsr);}
            generatedOFA_.RecordInput(l,current,reference);
            if(Read!=npsr){Barrier(l,input,npsr,Read);Barrier(l,referenceColor,npsr,Read);}
            HR(l->Close(),"Generated NVOFA input close");
            ID3D12CommandList* prep[]={l};
            queue->ExecuteCommandLists(1,prep);
            generatedOFA_.Execute(queue);
            // The prep allocator is still in flight: do not reset it. The
            // existing per-slot final fence protects both allocators.
            l=genList_[slot].Get();
            HR(genAlloc_[slot]->Reset(),"Generated NVOFA final allocator reset");
            HR(l->Reset(genAlloc_[slot].Get(),nullptr),"Generated NVOFA final reset");
            mv=generatedOFA_.RecordExpand(l);
            native_.Invalidate();
        }'''
    s=sub(s,a,b)
    s=sub(s,"if(mv)Barrier(l,mv,Read,npsr);","if(mv&&!generatedFlow)Barrier(l,mv,Read,npsr);")
    s=sub(s,"if(mv)Barrier(l,mv,npsr,Read);","if(mv&&!generatedFlow)Barrier(l,mv,npsr,Read);")
    s=sub(s,"void ShutdownNative() noexcept {native_.Shutdown();}","void ShutdownNative() noexcept {native_.Shutdown();generatedOFA_.Shutdown();}")
    return s
edit(root/"v130_protected_warp.h",compositor)
# Document exactly what is measured: complete final GPU work includes
# input conversion, a hardware OFA queue wait, dense expansion and NGX.
p=Path("fg/FrameWarp.ini");s=p.read_text(encoding="utf-8")
s=sub(s,"[LateWarp]\n","[LateWarp]\n; Strict all-presentation OFA trial: second hardware session, half-resolution R8, 2x2 FAST.\n")
p.write_text(s,encoding="utf-8")
print("Generated-frame hardware OFA: every admitted presentation executes the D3D12 API on unwarped source and latest real reference; explicit GPU fences; no temporal hints or synthetic feedback.")
