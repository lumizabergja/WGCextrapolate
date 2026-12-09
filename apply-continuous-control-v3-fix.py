from pathlib import Path
root=Path("fg/source")
def sub(s,a,b):
    assert s.count(a)==1, f"V3 fix anchor mismatch ({s.count(a)}): {a[:180]}"
    return s.replace(a,b,1)
p=root/"mouse-semantic-v1.h"
s=p.read_text(encoding="utf-8")
s=sub(s,"Stages=19, TableSize=16, FloatCount=71052","Stages=20, TableSize=17, FloatCount=71052")
s=sub(s,"        {0,3,1,1,0,0,0,9,-1,true},               // native horizontal learned filter",
        "        {0,4,1,1,0,0,0,9,-1,false},              // compact learned kernel parameters")
s=sub(s,"        {0,1,1,1,0,0,0,10,-1,true}};             // native vertical filter + residual",
        """        {0,4,1,1,0,0,0,11,-1,true},              // low-resolution RGB/semantic preparation
        {0,1,1,1,0,0,0,10,-1,true}};             // native learned filter reconstruction""")
s=sub(s,"const bool native=render||stage==16,mlp=l.op==5||l.op==6;\n        const UINT dw=native?sw_:(mlp?1:cw_),dh=native?sh_:(mlp?1:ch_);",
      """const bool native=render,mlp=l.op==5||l.op==6||l.op==9;
        const UINT dw=native?sw_:(mlp?1:(stage==18?aw_:cw_)),dh=native?sh_:(mlp?1:(stage==18?ah_:ch_));""")
s=sub(s,"count_[j]=(j==16?sw_*sh_:((l.op==5||l.op==6)?1:cw_*ch_))*l.co;if(j!=17)feature_[j]=Feature(dev,count_[j]);",
      "count_[j]=((l.op==5||l.op==6||l.op==9)?1:(j==18?aw_*ah_:cw_*ch_))*l.co;if(j!=17)feature_[j]=Feature(dev,count_[j]);")
s=sub(s,"range[0].NumDescriptors=14;","range[0].NumDescriptors=15;")
s=sub(s,"range[1].OffsetInDescriptorsFromTableStart=14;","range[1].OffsetInDescriptorsFromTableStart=15;")
s=sub(s,"featureSrv(render?11:-1);","featureSrv(j==18?11:-1);")
s=sub(s,"featureSrv(render?12:-1);","featureSrv(j==18?12:-1);")
s=sub(s,"featureSrv(j==16||render?15:-1);","featureSrv(j==16?15:-1);")
s=sub(s,"featureSrv(render?16:-1);                           // t13",
      """featureSrv(render?16:-1);                           // t13 compact kernels
            featureSrv(render?18:-1);                           // t14 packed feature map""")
# Put trained weights in local GPU memory, not a CPU-visible upload heap
# that the convolutions read millions of times per prediction.
s=sub(s,"weights_=jf::Buf(dev,FloatCount*4,D3D12_HEAP_TYPE_UPLOAD,D3D12_RESOURCE_STATE_GENERIC_READ);",
      """auto upload=jf::Buf(dev,FloatCount*4,D3D12_HEAP_TYPE_UPLOAD,D3D12_RESOURCE_STATE_GENERIC_READ);
        weights_=jf::Buf(dev,FloatCount*4,D3D12_HEAP_TYPE_DEFAULT,D3D12_RESOURCE_STATE_COPY_DEST);""")
s=sub(s,'HR(weights_->Map(0,&empty,&ptr),"MouseSemantic weights map");',
      'HR(upload->Map(0,&empty,&ptr),"V3 local weights map");')
s=sub(s,"std::memcpy(ptr,data.data(),FloatCount*4);weights_->Unmap(0,nullptr);",
      """std::memcpy(ptr,data.data(),FloatCount*4);upload->Unmap(0,nullptr);
        {
            D3D12_COMMAND_QUEUE_DESC qd{};qd.Type=D3D12_COMMAND_LIST_TYPE_DIRECT;
            ComPtr<ID3D12CommandQueue> q;
            HR(dev->CreateCommandQueue(&qd,IID_PPV_ARGS(&q)),"V3 local weights queue");
            ComPtr<ID3D12CommandAllocator> alloc;
            HR(dev->CreateCommandAllocator(D3D12_COMMAND_LIST_TYPE_DIRECT,IID_PPV_ARGS(&alloc)),"V3 local weights allocator");
            ComPtr<ID3D12GraphicsCommandList> list;
            HR(dev->CreateCommandList(0,D3D12_COMMAND_LIST_TYPE_DIRECT,alloc.Get(),nullptr,IID_PPV_ARGS(&list)),"V3 local weights command list");
            list->CopyBufferRegion(weights_.Get(),0,upload.Get(),0,FloatCount*4);
            Barrier(list.Get(),weights_.Get(),D3D12_RESOURCE_STATE_COPY_DEST,FeatureRead);
            HR(list->Close(),"V3 local weights close");
            ID3D12CommandList* lists[]={list.Get()};q->ExecuteCommandLists(1,lists);
            ComPtr<ID3D12Fence> fence;HR(dev->CreateFence(0,D3D12_FENCE_FLAG_NONE,IID_PPV_ARGS(&fence)),"V3 local weights fence");
            HR(q->Signal(fence.Get(),1),"V3 local weights signal");
            HANDLE event=CreateEventW(nullptr,FALSE,FALSE,nullptr);
            if(!event)throw std::runtime_error("V3 weights event failed.");
            const HRESULT waitHr=fence->SetEventOnCompletion(1,event);
            if(FAILED(waitHr)){CloseHandle(event);HR(waitHr,"V3 weights event");}
            const DWORD wait=WaitForSingleObject(event,INFINITE);CloseHandle(event);
            if(wait!=WAIT_OBJECT_0)throw std::runtime_error("V3 weights upload wait failed.");
        }""")
p.write_text(s,encoding="utf-8")

p=root/"main.cpp"
s=p.read_text(encoding="utf-8")
# Presentation telemetry is opt-in and reports successful Present calls,
# not guessed or scheduled output FPS. Only one small text snapshot/second.
s='#include <fstream>\n'+s
s=sub(s,"UINT color=0,motionSet=0,synthetic=0;",
      """UINT color=0,motionSet=0,synthetic=0;
            wchar_t statFlag[8]{};
            const bool controlStats=GetEnvironmentVariableW(L"FG_CONTROL_STATS",statFlag,8)&&statFlag[0]==L'1';
            UINT64 controlReal=0,controlGenerated=0,controlLaunched=0,controlSuperseded=0,controlUncalibrated=0;
            LONGLONG controlStatsAt=0;""")
# Fix the arbitration: a ready generated frame may be presented even if a
# newer capture has arrived, once per real-frame interval. Keep capture
# ownership intact by deferring claim/staged-slot consumption on that tick.
s=sub(s,"const bool realReady=stagedSlot>=0 || newRealReady();",
      """const bool controlPrefer=d.extrapolator.SemanticEnabled() && v130WarpEnabled_ && haveReal && synthetic==0 &&
                    now.QuadPart>=nextSynthetic && specSequence==lastSequence && specOrdinal==synthetic && specDone &&
                    d.v129SpecFence->GetCompletedValue()>=specDone;
                const bool realReady=!controlPrefer && (stagedSlot>=0 || newRealReady());""")
a=s.index("                // V129: launch one prediction")
b=s.index("                // Anchor pacing to the actual Present call",a)
q=s[a:b]
q=sub(q,"d.frameFence->GetCompletedValue()>=lastGpuDone && !newRealReady()) {",
        "d.frameFence->GetCompletedValue()>=lastGpuDone && (continuousAction||!newRealReady())) {")
q=sub(q,"if(!newRealReady() && (continuousAction || !nearReal(finalNow.QuadPart))) {",
        "if((continuousAction||!newRealReady()) && (continuousAction || !nearReal(finalNow.QuadPart))) {")
q=sub(q,"                        d.extrapolator.SemanticSubmitted();",
        "                        d.extrapolator.SemanticSubmitted();\n                        if(continuousAction)++controlLaunched;")
q=sub(q,"int slot=claimLatestMailbox(stagedSlot>=0?stagedSequence:lastSequence);",
        "int slot=controlPrefer?-1:claimLatestMailbox(stagedSlot>=0?stagedSequence:lastSequence);")
q=sub(q,"if(stagedSlot>=0) {","if(stagedSlot>=0 && !controlPrefer) {")
q=sub(q,"if(newRealReady())continue;","if(!controlPrefer && newRealReady())continue;")
q=sub(q,"mouseControl=MousePredict(latestTime,mouseNow.QuadPart,sx,sy);",
        """mouseControl=MousePredict(latestTime,mouseNow.QuadPart,sx,sy);
                        if(continuousAction&&!mouseControl){
                            // Default CS2 gain until the observed mouse/flow fit is ready.
                            // Read-only HID input; never write game input.
                            const auto counts=gLateMouse.Since(latestTime);
                            sx=-float(counts.first)*float(d.width)*.00024f;
                            sy=-float(counts.second)*float(d.height)*.00040f;
                            mouseControl=true;++controlUncalibrated;
                        }""")
q=sub(q,"                    specSequence=0;\n                    priorFlow=",
        """                    if(continuousAction && specSequence==lastSequence && specDone)++controlSuperseded;
                    specSequence=0;
                    priorFlow=""")
s=s[:a]+q+s[b:]
s=sub(s,'HR(d.swapchain->Present(sync,flags),"V120 Present");credit=false;',
      '''HR(d.swapchain->Present(sync,flags),"V120 Present");credit=false;
                if(d.extrapolator.SemanticEnabled()){
                    if(real)++controlReal;else ++controlGenerated;
                    if(controlStats&&submitTime-controlStatsAt>=freq){
                        controlStatsAt=submitTime;
                        std::ofstream f("FG-Control-Stats.txt",std::ios::trunc);
                        f<<"V3.1 actual successful Present calls (not scanout measured)\\n"
                         <<"Real: "<<controlReal<<"\\nGenerated: "<<controlGenerated
                         <<"\\nNeural submissions: "<<controlLaunched<<"\\nSuperseded: "<<controlSuperseded
                         <<"\\nUncalibrated mouse commands: "<<controlUncalibrated
                         <<"\\nLast neural GPU duration ms: "<<1000.*double(gpuCost)/double(freq)
                         <<"\\nMotion history ready: "<<flowResolved<<"\\n";
                    }
                }''')
p.write_text(s,encoding="utf-8")
print("V3.1: sparse learned native filter, GPU-local weights, ready-prediction arbitration, raw mouse startup gain and optional Present telemetry.")
