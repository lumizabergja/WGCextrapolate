from pathlib import Path
root = Path("FG/Source")

def edit(name, replacements):
    p = root / name
    s = p.read_text()
    for old,new in replacements:
        assert s.count(old)==1, (name,old,s.count(old))
        s=s.replace(old,new)
    p.write_text(s,newline="\n")

# A waitable swap chain can have a phase different from our fixed clock.
# Keep the fixed clock, admit at most one submission per slot, and use more
# of the slot for admission rather than discarding a slightly late ticket.
edit("neural_clock.h", [
    ("step=1./320., grace=.00120", "step=1./320., grace=.00250"),
    ("std::max(lead,tail),.00025,.00270", "std::max(lead,tail),.00080,.00270")
])

p=root/"neural_loop.h"
s=p.read_text()
def change(old,new):
    global s
    assert s.count(old)==1,(old,s.count(old))
    s=s.replace(old,new)

change("    Timer timer;Stats stats;Pump pump(cap,state);int current=0,out=0,alignIndex=0;",
       """    Timer timer;Stats stats;Pump pump(cap,state);int current=0,out=0,alignIndex=0;
    // Independent completion events for the two generated surfaces.
    GpuSpan alternatePred;alternatePred.init(true);
    GpuSpan* renders[2]={&pred,&alternatePred};""")
change("    Distribution analysisTimes,endpointTimes,renderTimes,spacingTimes;",
       """    Distribution analysisTimes,endpointTimes,renderTimes,spacingTimes,presentTimes;
    unsigned long long lateAdmission=0,admissionTimeout=0,presentRejected=0,clockSkipped=0,renderBusy=0,focusInterrupted=0;
    double activeSeconds=0,activeSince=0;""")
change("    auto admit=[&](double deadline){",
       """    auto collect=[&](int index){
        auto& work=*renders[index];
        if(work.pending&&work.ready()){
            double cost=work.take();renderTimes.add(cost);stats.kernel.add(cost);
            budget.observe(cost,cost,secondsNow());
        }
    };
    auto freeSurface=[&](int index){
        collect(index);
        auto& picture=display.generated[index];
        auto completed=picture.fence->GetCompletedValue();
        if(completed==UINT64_MAX)hr(display.dev->GetDeviceRemovedReason());
        return !renders[index]->pending&&completed>=picture.lastRead;
    };
    auto admit=[&](double deadline){""")
change("        waitUntil(deadline);\n        while(running()&&!clock.expired(secondsNow())){",
       """        // Do not bunch a late submission and the next nominal slot together.
        waitUntil(std::max(deadline,lastSubmit+.00240));
        if(!running()){++focusInterrupted;return false;}
        if(clock.expired(secondsNow())){++lateAdmission;return false;}
        while(running()&&!clock.expired(secondsNow())){""")
change("        return false;\n    };\n    flow.neural->enableLearning();",
       """        if(running())++admissionTimeout;else ++focusInterrupted;
        return false;
    };
    auto submit=[&](Surface& picture,double deadline,double& submitted){
        if(!admit(deadline))return false;
        double begin=secondsNow();
        bool ok=display.present(picture,submitted);
        presentTimes.add(secondsNow()-begin);
        if(!ok)++presentRejected;
        return ok;
    };
    flow.neural->enableLearning();""")
change("if(!state.focus){flow.neural->discardForecast();active=false;",
       "if(!state.focus){if(active)activeSeconds+=secondsNow()-activeSince;flow.neural->discardForecast();active=false;")
change("if(!active){active=true;have=false;",
       "if(!active){active=true;activeSince=secondsNow();have=false;")
change("        bool ok=false;\n",
       "        collect(0);collect(1);\n        bool ok=false;\n")
change("            check(cuEventRecord(pump.reusable[current],flow.stream));current=pump.mailbox.take(current);",
       """            // An asynchronous reconstruction may still read the old raw
            // anchor. The capture producer cannot reuse it until BOTH streams
            // have completed their prior reads.
            check(cuEventRecord(anchorReady,flow.direct));
            check(cuStreamWaitEvent(flow.stream,anchorReady,0));
            check(cuEventRecord(pump.reusable[current],flow.stream));current=pump.mailbox.take(current);""")
change("            if(admit(deadline))ok=display.present(*src,submitted);",
       "            ok=submit(*src,deadline,submitted);")
change("bool cont=have&&!broken&&stamp>=focusAfter&&gap>.0005&&gap<=.100&&(priorGap<=0||(gap/priorGap>=.40&&gap/priorGap<=2.50));",
       """bool cont=have&&!broken&&stamp>=focusAfter&&gap>.0005&&gap<=.100;
            // A changed capture interval is not by itself a discontinuity.
            // Keep the pairwise field, but only use the temporal endpoint on
            // reasonably similar intervals.
            bool cadence=priorGap<=0||(gap/priorGap>=.40&&gap/priorGap<=2.50);""")
change("if(flow.valid>=3&&gap>NeuralClock::step*1.02",
       "if(cadence&&flow.valid>=3&&gap>NeuralClock::step*1.02")
change("                auto& dst=display.generated[out];auto work=flow.direct;\n                double issued=secondsNow();auto ptr=dst.map(work);pred.start(work);",
       """                int index=out;
                if(!freeSurface(index))index^=1;
                if(freeSurface(index)){
                auto& dst=display.generated[index];auto work=flow.direct;
                auto& span=*renders[index];
                auto ptr=dst.map(work);span.start(work);""")
change("""                dst.release(work);pred.finish(work);
                while(!pred.ready()){
                    if(pump.failed)throw std::runtime_error(pump.error);
                    timer.idle(secondsNow()+.00010,pump.wake.value);
                }
                double cost=pred.take(),finished=secondsNow(),submitted=0;
                budget.observe(cost,finished-issued,finished);renderTimes.add(cost);
                out^=1;
                if(admit(deadline))ok=display.present(dst,submitted);""",
       """                dst.release(work);span.finish(work);
                // D3D12 waits on the CUDA-published fence before copying.
                // Do not block the CPU waiting for the same producer signal.
                // No surface is reused before both CUDA and D3D12 are done.
                double submitted=0;
                out=index^1;
                ok=submit(dst,deadline,submitted);""")
change("""                    stats.kernel.add(cost);
                }
            }else{""",
       """                }
                }else{++renderBusy;}
            }else{""")
change("missedTotal+=skipped+(!ok?1:0);","missedTotal+=skipped+(!ok?1:0);clockSkipped+=skipped;")
change("    if(active)stats.update(state,secondsNow(),pump.mailbox.replaced.load(),true);\n    flow.neural->saveLearning();",
       """    if(active){activeSeconds+=secondsNow()-activeSince;stats.update(state,secondsNow(),pump.mailbox.replaced.load(),true);}
    // Drain queued CUDA reads before destroying timing events/model buffers.
    check(cuCtxSynchronize());collect(0);collect(1);
    flow.neural->saveLearning();""")
change("Round1005-strict-prediction.log.txt","Round1005-async-pacing.log.txt")
change('            fprintf(f,"Recent GPU p95 microseconds:',
       '''            fprintf(f,"Active seconds: %.3f\\nAdmission late: %llu\\nAdmission timeout: %llu\\nPresent rejected: %llu\\nClock overrun skipped: %llu\\nBoth output surfaces busy: %llu\\nFocus interruptions: %llu\\n",activeSeconds,lateAdmission,admissionTimeout,presentRejected,clockSkipped,renderBusy,focusInterrupted);
            fprintf(f,"Recent Present CPU wall p50/p95 microseconds: %d / %d\\n",presentTimes.percentile(50),presentTimes.percentile(95));
            fprintf(f,"Recent GPU p95 microseconds:''')
assert "while(!pred.ready())" not in s
assert "flow.repack(cap.color[current],ptr)" not in s
assert "budget.predicting(" not in s
assert "++repeatTotal" not in s
assert "clock.follow(" not in s
assert s.count("flow.neural->renderScaled(")==1
p.write_text(s,newline="\n")
print("Async pacing source checks PASS: no raw repeats, fixed clock, dual render events, GPU ownership fences, detailed admission counters.")
