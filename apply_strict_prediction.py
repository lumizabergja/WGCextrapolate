from pathlib import Path

root = Path("FG/Source")
p = root / "neural_clock.h"
s = p.read_text()
anchor = "    void follow(double submitted){"
assert s.count(anchor) == 1
# Do not shift the output clock after a late present.
start = s.index(anchor)
end = s.index("    }", start) + len("    }")
s = s[:start] + s[end:]
p.write_text(s, newline="\n")

p = root / "neural_loop.h"
s = p.read_text()
def change(old, new):
    global s
    assert s.count(old) == 1, (old, s.count(old))
    s = s.replace(old, new)

change("unsigned long long realTotal=0,cachedTotal=0,fastTotal=0,repeatTotal=0,missedTotal=0;",
       "unsigned long long realTotal=0,cachedTotal=0,fastTotal=0,repeatTotal=0,missedTotal=0,unavailableTotal=0,horizonTotal=0;")
change("if(pump.mailbox.pending()){",
       "// Keep the current anchor until its GPU readers are finished. Do not reset valid motion just because a newer capture arrived.\n        if(pump.mailbox.pending()&&(!have||(readyAnalysis()&&readyEndpoint()))){")
change("if(ok){clock.follow(submitted);recordSubmit(submitted);++realTotal;",
       "if(ok){recordSubmit(submitted);++realTotal;")
start = s.index("            bool ready=readyAnalysis()&&flow.valid>=2&&gap>0;")
end = s.index("\n        }\n        double now=secondsNow();", start)
old = s[start:end]
assert "flow.repack(cap.color[current],ptr);" in old
assert "budget.predicting" in old
assert "renderScaled" in old
s = s[:start] + """            // Strict prediction: the only generated output path runs the motion
            // reconstruction kernel. Never copy an anchor or reuse a forecast.
            // Give analysis a short chance to finish, without waiting indefinitely.
            const double latestIssue=deadline-.00025;
            while(analysis.pending&&!analysis.ready()&&running()&&secondsNow()<latestIssue)
                timer.idle(std::min(latestIssue,secondsNow()+.00007),pump.wake.value);
            bool ready=readyAnalysis()&&flow.valid>=2&&gap>0;
            bool full=readyEndpoint()&&endpointValid;
            // Use the presented-anchor timebase; no saturated horizon counts as novel.
            float amount=ready?float((deadline-shownAt)/gap):0.f;
            if(ready&&renderMode<0)renderMode=full?1:0;
            // Stop rather than invent unbounded motion after a capture stall.
            bool validHorizon=std::isfinite(amount)&&amount>0.f&&amount<=2.f&&amount>lastAmount+1e-6f;
            if(ready&&validHorizon&&running()){
                auto& dst=display.generated[out];auto work=flow.direct;
                double issued=secondsNow();auto ptr=dst.map(work);pred.start(work);
                flow.neural->renderScaled(cap.color[current],ptr,amount,renderMode==1,work);
                dst.release(work);pred.finish(work);
                while(!pred.ready()){
                    if(pump.failed)throw std::runtime_error(pump.error);
                    timer.idle(secondsNow()+.00010,pump.wake.value);
                }
                double cost=pred.take(),finished=secondsNow(),submitted=0;
                budget.observe(cost,finished-issued,finished);renderTimes.add(cost);
                out^=1;
                if(admit(deadline))ok=display.present(dst,submitted);
                if(ok){
                    recordSubmit(submitted);++stats.data.extra;lastAmount=amount;
                    if(renderMode==1)++cachedTotal;else ++fastTotal;
                    stats.kernel.add(cost);
                }
            }else{
                if(!ready)++unavailableTotal;else ++horizonTotal;
                // No generated submission. Common missed-slot accounting below.
            }""" + s[end:]
change('Round1005-motion-pacing.log.txt','Round1005-strict-prediction.log.txt')
change('            fprintf(f,"Recent GPU p95 microseconds:', '            fprintf(f,"Unavailable motion slots: %llu\\nInvalid or stale horizon slots: %llu\\n",unavailableTotal,horizonTotal);\n            fprintf(f,"Recent GPU p95 microseconds:')
assert "clock.follow(" not in s
assert "budget.predicting(" not in s
assert "flow.repack(cap.color[current],ptr)" not in s
assert "++repeatTotal" not in s
assert s.count("flow.neural->renderScaled(")==1
p.write_text(s, newline="\n")
print("Strict-prediction source invariants PASS: no raw fallback, no cached-repeat submission, no prediction cooldown, fixed clock.")
