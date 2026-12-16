#pragma once
// Fixed presentation deadlines. No future frame wait; latest real frame wins at each slot.
// Existing V1 capture, analysis, CUDA kernels, presentation resources and UI remain.
inline void presentLoop(Shared& state,Capture& cap,Display& display,Global& flow,
                        GpuSpan& analysis,GpuSpan& pred,CUevent alignedRead){
    constexpr double step=1./320.;
    Timer timer;Stats stats;Pump pump(cap,state);
    bool active=false,have=false,admitted=false;
    int current=0,out=0,alignIndex=0;
    double next=0,stamp=0,prepared=0,gap=0,focusAfter=0,lead=.00045;
    unsigned long long repeats=0,predictions=0,missed=0,real=0;
    double reportAt=0;
    auto stopped=[&]{return bool(state.stop)||!state.focus||pump.failed;};
    auto waitUntil=[&](double t){while(!stopped()&&secondsNow()<t)timer.idle(t,pump.wake.value);};
    auto advance=[&](double now){
        next+=step;
        if(next<=now){auto n=static_cast<unsigned long long>((now-next)/step)+1;next+=n*step;missed+=n;stats.data.cancelled+=n;}
    };
    auto collect=[&]{
        if(pred.pending&&pred.ready()){
            double cost=pred.take();
            lead=std::clamp(.85*lead+.15*(cost+.00010),.00020,.00150);
        }
        if(analysis.pending&&analysis.ready()){
            analysis.pending=false;
            if(flow.valid>=2){
                int edge=std::max(std::abs(flow.result[0]),std::abs(flow.result[1]));
                flow.recover=!flow.result[4]||(edge>=28&&edge<=32);
                if(!flow.result[4])++stats.data.rejected;else if(!edge)++stats.data.still;
            }
        }
    };
    auto prepare=[&]{
        if(!have||analysis.pending||prepared==stamp||stopped())return;
        double dt=stamp-prepared;
        bool continuous=prepared>=focusAfter&&prepared>0&&dt>.0005&&dt<=.100;
        if(!continuous)flow.recover=false;
        gap=continuous?dt:0.;
        flow.prepare(cap.color[current],continuous,dt);analysis.finish(flow.stream);prepared=stamp;
    };
    SetThreadPriority(GetCurrentThread(),THREAD_PRIORITY_ABOVE_NORMAL);
    pump.start();state.phase=3;state.native=0;
    while(!state.stop){
        if(pump.failed)throw std::runtime_error(pump.error);
        if(!state.focus){active=false;state.heartbeat=0;WaitForSingleObject(pump.wake.value,10);continue;}
        if(!active){
            active=true;have=false;prepared=gap=stamp=0;focusAfter=secondsNow();next=focusAfter;
            stats=Stats{};stats.since=focusAfter;stats.baseDrops=pump.mailbox.replaced.load();
            reportAt=focusAfter;repeats=predictions=missed=real=0;
        }
        collect();
        if(!have&&!pump.mailbox.pending()){WaitForSingleObject(pump.wake.value,8);continue;}
        if(!have)next=secondsNow();
        waitUntil(next-lead);
        if(stopped())continue;
        if(!admitted){
            DWORD rc=WaitForSingleObject(display.available.value,0);
            if(rc==WAIT_TIMEOUT){
                waitUntil(next);
                if(stopped())continue;
                rc=WaitForSingleObject(display.available.value,0);
                if(rc==WAIT_TIMEOUT){++missed;++stats.data.cancelled;advance(secondsNow());continue;}
            }
            if(rc!=WAIT_OBJECT_0)throw std::runtime_error("DXGI frame wait failed");
            admitted=true;
        }
        collect();
        if(pump.mailbox.pending()){
            check(cuEventRecord(pump.reusable[current],flow.stream));
            current=pump.mailbox.take(current);stamp=pump.stamp[current];have=true;
            if(stamp<focusAfter){have=false;continue;}
            check(cuStreamWaitEvent(flow.direct,cap.ready[current],0));
            auto* src=&display.raw[current];
            if(display.needsAlign){
                src=&display.aligned[alignIndex];alignIndex^=1;
                flow.repack(cap.color[current],src->map(flow.direct));
                check(cuEventRecord(alignedRead,flow.direct));
            }
            src->release(flow.direct);
            waitUntil(next);
            // Finish ownership handoff even if focus changed while the slot was being prepared.
            double submitted=0;bool ok=display.present(*src,submitted);
            admitted=false;
            if(display.needsAlign)check(cuStreamWaitEvent(flow.stream,alignedRead,0));
            else src->map(flow.stream);
            if(ok){++real;++stats.data.real;stats.submit.add(submitted-stamp);}
            else ++missed;
            collect();prepare();
        }else if(have){
            // Missing motion never cancels a slot. The fallback is the last native
            // image, copied with the existing alignRows CUDA kernel on the work stream.
            // If GPU work is unfinished, do not read mutable analysis state or reuse its timing event.
            float amount=0;
            const double age=std::max(0.,next-stamp);
            bool usable=!analysis.pending&&prepared==stamp&&flow.valid>=2&&gap>0&&age<=.100&&flow.result[4]&&(flow.result[0]||flow.result[1]);
            if(usable)amount=float(std::min(1.5,age/gap));
            if(pred.pending){
                // Avoid overwriting an outstanding CUDA event; report this missed slot explicitly.
                ++missed;++stats.data.cancelled;waitUntil(next);advance(secondsNow());continue;
            }
            auto& dst=display.generated[out];auto ptr=dst.map(flow.stream);
            pred.start(flow.stream);
            if(amount>0)flow.generate(cap.color[current],ptr,amount);
            else{
                void* args[]={&cap.color[current],&flow.stride,&ptr,&flow.pitch,&flow.w,&flow.h};
                flow.launch(flow.align,args);
            }
            pred.finish(flow.stream);
            dst.release(flow.stream);
            waitUntil(next);
            double submitted=0;bool ok=display.present(dst,submitted);
            admitted=false;out^=1;
            if(ok){++stats.data.extra;if(amount>0)++predictions;else ++repeats;}
            else ++missed;
            collect();prepare();
        }
        state.heartbeat=GetTickCount64();advance(secondsNow());
        if(secondsNow()-reportAt>=1.){
            char line[256];sprintf_s(line,"FG 320 slots: real=%llu predicted=%llu repeated=%llu missed=%llu (cumulative)\n",real,predictions,repeats,missed);
            OutputDebugStringA(line);reportAt=secondsNow();
        }
        stats.update(state,secondsNow(),pump.mailbox.replaced.load());
    }
    if(active)stats.update(state,secondsNow(),pump.mailbox.replaced.load(),true);
}
