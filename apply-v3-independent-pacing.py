from pathlib import Path
p=Path("fg/source/v3_camera_presenter.h")
s=p.read_text(encoding="utf-8-sig")
def sub(a,b):
    global s
    if s.count(a)!=1: raise RuntimeError("V3 pacing anchor mismatch: "+a[:100]+" count="+str(s.count(a)))
    s=s.replace(a,b,1)
sub("#include <thread>","#include <thread>\n#include <stop_token>")
sub("anchor<ring_[start_].q","(count_==Cap&&anchor<ring_[start_].q)")
sub("if(!cap.EnterProducerThread(err))fail(\"V3 NvFBC CUDA context\");guard.current=true;","// The independent capture worker below owns the CUDA context.")
sub("sd.Flags=DXGI_SWAP_CHAIN_FLAG_FRAME_LATENCY_WAITABLE_OBJECT|(tearing?DXGI_SWAP_CHAIN_FLAG_ALLOW_TEARING:0);","sd.Flags=tearing?DXGI_SWAP_CHAIN_FLAG_ALLOW_TEARING:0;")
sub('Check(swap->SetMaximumFrameLatency(1),"V3 latency limit");Handle credit;credit.h=swap->GetFrameLatencyWaitableObject();Require(credit.h!=nullptr,"V3 waitable swapchain unavailable");','// Fence-protected back buffers; never gate the requested cadence on the waitable object.')
sub("const unsigned maxFps=std::min(refresh,opt.target?std::clamp(opt.target,40u,320u):320u);","const unsigned maxFps=opt.target?std::clamp(opt.target,40u,320u):refresh;")
sub("bool hadCredit=false,foreground=false;unsigned rr=0;","bool foreground=false;int64_t resumeQ=0;")
a=s.index("    while(!stop.load()&&IsWindow(game)&&IsWindow(output)){")
b=s.index("        const UINT frame=swap->GetCurrentBackBufferIndex();",a)
s=s[:a]+r'''
    // Capture may block inside the driver even with NOWAIT. It must never
    // own the render thread. A pinned slot cannot be recycled; other slots
    // can be recycled only after both their CUDA and GPU fences complete.
    std::mutex slotMu;
    int pinned=-1;
    std::atomic<bool> captureActive{false},captureFailed{false};
    std::string captureError;
    std::atomic<uint64_t> captured{0},anchors{0},presented{0},warpPresent{0},poseChanges{0},drops{0},validInput{0};
    std::atomic<unsigned> targetFps{maxFps};
    auto statsPath=opt.profile.parent_path()/L"V3CameraStats.txt";
    std::jthread producer([&](std::stop_token token){
        bool context=false;
        try {
            std::wstring ce;
            if(!cap.EnterProducerThread(ce))throw std::runtime_error("V3 capture thread CUDA context unavailable");
            context=true;
            SetThreadPriority(GetCurrentThread(),THREAD_PRIORITY_ABOVE_NORMAL);
            auto reportAt=Now()+freq;
            uint64_t lastC=0,lastA=0,lastP=0,lastW=0,lastM=0,lastD=0,lastI=0;
            while(!token.stop_requested()&&!stop.load()){
                const auto tick=Now();
                if(tick>=reportAt){
                    const auto c=captured.load(),a=anchors.load(),p=presented.load(),wcount=warpPresent.load(),m=poseChanges.load(),d=drops.load(),i=validInput.load();
                    try {
                        std::ofstream f(statsPath,std::ios::trunc);
                        f<<"Window: approximately 1 second\nWindows refresh: "<<refresh<<"\nTarget FPS: "<<targetFps.load()
                         <<"\nCapture successes: "<<c-lastC<<"\nAdopted capture anchors: "<<a-lastA
                         <<"\nAccepted presents: "<<p-lastP<<"\nNonzero camera warp presents: "<<wcount-lastW
                         <<"\nChanged pose on same anchor: "<<m-lastM<<"\nValid input snapshots: "<<i-lastI
                         <<"\nPresent busy/occluded: "<<d-lastD<<"\nNot measured scanout FPS; capture successes may include repeated content.\n";
                    }catch(...){}
                    lastC=c;lastA=a;lastP=p;lastW=wcount;lastM=m;lastD=d;lastI=i;reportAt=tick+freq;
                }
                if(!captureActive.load()){Sleep(1);continue;}
                const UINT64 rd=ready->GetCompletedValue(),gd=done->GetCompletedValue();
                Require(rd!=UINT64_MAX&&gd!=UINT64_MAX,"V3 capture device removed");
                int free=-1;
                {
                    std::lock_guard<std::mutex> lock(slotMu);
                    for(int i=0;i<3;++i){
                        if(i==pinned||slots[i].ready>rd||slots[i].read>gd)continue;
                        if(free<0||slots[i].ready<slots[free].ready)free=i;
                    }
                    if(free>=0)slots[free].valid=false;
                }
                if(free<0){Sleep(1);continue;}
                LARGE_INTEGER q{};
                const auto value=++captureSerial;
                const auto result=cap.GrabToSlot(UINT(free),value,q,ce,true);
                if(result==NvFbcGrabResult::Frame){
                    if(cap.SourceWidth()!=w||cap.SourceHeight()!=h||cap.BufferWidth()!=pitch)throw std::runtime_error("V3 game resolution changed: restart FG");
                    if(cap.LastSourcePid()&&cap.LastSourcePid()!=pid)throw std::runtime_error("V3 captured another PID");
                    {
                        std::lock_guard<std::mutex> lock(slotMu);
                        auto& dst=slots[free];dst.ready=value;dst.q=q.QuadPart;dst.valid=true;
                    }
                    ++captured;
                }else if(result==NvFbcGrabResult::Timeout){Sleep(1);}
                else throw std::runtime_error("V3 capture failed: "+std::string(ce.begin(),ce.end()));
            }
        }catch(const std::exception& e){
            captureError=e.what();captureFailed.store(true,std::memory_order_release);
        }catch(...){
            captureError="V3 capture thread failed";captureFailed.store(true,std::memory_order_release);
        }
        if(context){std::wstring ce;cap.DrainWrites(ce);cap.LeaveProducerThread();}
    });
    UINT64 lastPresentedAnchor=0;float lastYaw=0,lastPitch=0;
    while(!stop.load()&&IsWindow(game)&&IsWindow(output)){
        if(captureFailed.load(std::memory_order_acquire))throw std::runtime_error(captureError);
        DWORD fgPid=0;HWND fg=GetForegroundWindow();if(fg)GetWindowThreadProcessId(fg,&fgPid);
        const bool focused=active.load()&&!paused.load()&&!IsIconic(game)&&(fgPid==pid||fg==output);
        if(!focused){
            captureActive.store(false);
            if(foreground){
                input.Reset();anchor=-1;anchorTime=0;priorReal=0;pendingCount=0;lastPresentedAnchor=0;
                std::lock_guard<std::mutex> lock(slotMu);pinned=-1;
            }
            foreground=false;idle();continue;
        }
        if(!foreground){foreground=true;next=0;resumeQ=Now();captureActive.store(true);}
        if(resized.load())throw std::runtime_error("V3 display changed: press Stop and Start");
        {
            const auto readyDone=ready->GetCompletedValue();
            Require(readyDone!=UINT64_MAX,"V3 device removed");
            std::lock_guard<std::mutex> lock(slotMu);
            int newest=anchor;
            for(unsigned i=0;i<3;++i)
                if(slots[i].valid&&slots[i].q>=resumeQ&&slots[i].ready<=readyDone&&(newest<0||slots[i].ready>slots[newest].ready))newest=int(i);
            if(newest>=0&&newest!=anchor){
                priorReal=anchorTime;anchor=newest;pinned=anchor;anchorTime=slots[anchor].q;++anchors;
                if(priorReal&&anchorTime>priorReal){auto dt=anchorTime-priorReal;if(dt>=freq/1000&&dt<freq/5)realPeriod=.8*realPeriod+.2*dt;}
            }
        }
        const auto now=Now();
        const float fps=opt.multiplier?std::clamp(float(freq/realPeriod)*opt.multiplier,40.f,float(std::max(40u,refresh))):float(std::max(40u,maxFps));
        targetFps.store(unsigned(fps));
        const int64_t period=std::max<int64_t>(1,int64_t(double(freq)/fps));
        if(anchor<0||now<next||now-anchorTime>freq/10){idle();continue;}
''' +s[b:]
sub("auto prediction=snapshot.ok?model.PredictOnline","if(snapshot.ok)++validInput;\n        auto prediction=snapshot.ok?model.PredictOnline")
sub('s.read=busy[frame]=++serial;Check(queue->Signal(done.Get(),serial),"V3 graphics signal");Check(swap->Present(tearing?0:1,tearing?DXGI_PRESENT_ALLOW_TEARING:0),"V3 present");hadCredit=false;next=std::max(next+period,Now()+period/2);visible();',r'''busy[frame]=++serial;
        {std::lock_guard<std::mutex> lock(slotMu);s.read=serial;}
        Check(queue->Signal(done.Get(),serial),"V3 graphics signal");
        const HRESULT phr=swap->Present(0,DXGI_PRESENT_DO_NOT_WAIT|(tearing?DXGI_PRESENT_ALLOW_TEARING:0));
        next=next>0?next+((now-next)/period+1)*period:now+period;
        if(phr==DXGI_ERROR_WAS_STILL_DRAWING||phr==DXGI_STATUS_OCCLUDED){++drops;continue;}
        Check(phr,"V3 present");
        ++presented;const bool moving=apply&&(std::abs(y)+std::abs(p)>1e-7f);
        if(moving)++warpPresent;
        const float appliedYaw=apply?y:0.f,appliedPitch=apply?p:0.f;
        if(lastPresentedAnchor==s.ready&&(std::abs(appliedYaw-lastYaw)+std::abs(appliedPitch-lastPitch)>1e-7f))++poseChanges;
        lastPresentedAnchor=s.ready;lastYaw=appliedYaw;lastPitch=appliedPitch;
        visible();''')
sub("    SaveProfile(opt,device,model);\n}","    captureActive.store(false);producer.request_stop();producer.join();\n    SaveProfile(opt,device,model);\n}")
p.write_text(s,encoding="utf-8")
print("V3 independent capture/present pacing and actual counters installed.")
