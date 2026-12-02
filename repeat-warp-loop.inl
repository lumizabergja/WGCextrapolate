// Runs inside App::Worker after capture and mailbox initialization.
if (!d.presentWaitable || d.independentRawRecycle || !(d.useDirectRawColor || d.useDirectRawScale))
    throw std::runtime_error("Frame Warp requires the direct RAW capture ring and waitable presenter.");
wchar_t exe[MAX_PATH]{};
if (!GetModuleFileNameW(nullptr,exe,MAX_PATH))
    throw std::runtime_error("Frame Warp executable directory unavailable");
d.experimentalWarp.Init(d.device.Get(), d.queue.Get(), d.width, d.height,
                        std::filesystem::path(exe).parent_path());
MONITORINFOEXW monitor{};
monitor.cbSize=sizeof(monitor);
DEVMODEW mode{};
mode.dmSize=sizeof(mode);
if (!GetMonitorInfoW(MonitorFromWindow(outputWindow,MONITOR_DEFAULTTONEAREST),
                     reinterpret_cast<MONITORINFO*>(&monitor)) ||
    !EnumDisplaySettingsW(monitor.szDevice,ENUM_CURRENT_SETTINGS,&mode) ||
    mode.dmDisplayFrequency<2)
    throw std::runtime_error("Frame Warp could not determine the monitor refresh rate.");
d.experimentalWarp.SetRefresh(mode.dmDisplayFrequency);
const UINT targetHz=dynamicTargetFps_ ? std::min<UINT>(mode.dmDisplayFrequency,dynamicTargetFps_) : mode.dmDisplayFrequency;
const LONGLONG freq=d.qpcFrequency.QuadPart;
const LONGLONG targetStep=std::max<LONGLONG>(1,(freq+targetHz-1)/targetHz);
const UINT maxOutputs=multiplier_ ? multiplier_ : 6;
const float aspect=gGameAspectRatio>=0.5f ? gGameAspectRatio : float(d.sourceWidth)/d.sourceHeight;
d.v117Timer=CreateWaitableTimerExW(nullptr,nullptr,CREATE_WAITABLE_TIMER_HIGH_RESOLUTION,TIMER_ALL_ACCESS);
if (!d.v117Timer) throw std::runtime_error("Frame Warp pacing timer unavailable");
auto clockNow=[] { LARGE_INTEGER q{}; QueryPerformanceCounter(&q); return q.QuadPart; };
uint64_t sequence=0;
LONGLONG anchor=0,deadline=0,interval=0;
UINT used=0;
bool credit=false;
auto epoch=focusEpoch_.load();
while (!stop_ && IsWindow(target) && IsWindow(outputWindow)) {
    if (captureFailed.load(std::memory_order_acquire)) throw std::runtime_error(captureFailureMessage);
    if (recreateSwapchain_.exchange(false)) throw std::runtime_error("Output resized. Restart Frame Warp.");
    const auto currentEpoch=focusEpoch_.load();
    if (epoch!=currentEpoch || paused_ || !TargetForeground() || !foregroundActive_ || IsIconic(target)) {
        epoch=currentEpoch; anchor=deadline=interval=0; used=0;
        focus_compat::Enable(false);
        WaitForSingleObject(mailboxEvent,4);
        continue;
    }
    focus_compat::Enable(true);
    const auto now=clockNow();
    if (deadline>now) {
        LARGE_INTEGER delay{};
        delay.QuadPart=-std::max<LONGLONG>(1,(deadline-now)*10000000/freq);
        if (!SetWaitableTimer(d.v117Timer,&delay,0,nullptr,nullptr,FALSE))
            throw std::runtime_error("Frame Warp pacing timer failed");
        HANDLE waits[]={d.v117Timer,workerControlEvent_};
        WaitForMultipleObjects(2,waits,FALSE,16);
        continue;
    }
    if (!credit) {
        if (WaitForSingleObject(d.presentWaitable,4)!=WAIT_OBJECT_0) continue;
        credit=true;
    }
    const UINT frame=d.swapchain->GetCurrentBackBufferIndex();
    if (d.experimentalWarp.Pending(frame,d.frameFence->GetCompletedValue())) {
        WaitForSingleObject(workerControlEvent_,1);
        continue;
    }
    const int slot=claimLatestMailbox(sequence);
    const bool fresh=slot>=0;
    if (fresh) {
        auto& m=c.mailboxes[slot];
        if (m.focusGeneration!=epoch) {
            m.state.store(CaptureState::kFree,std::memory_order_release);
            c.NotifyRecycle();
            continue;
        }
        const auto timestamp=m.sourceTimestamp.QuadPart;
        if (anchor && timestamp>anchor) {
            const auto measurement=timestamp-anchor;
            if (measurement<=freq/5) interval=interval ? (3*interval+measurement)/4 : measurement;
        }
        anchor=timestamp; sequence=m.sequence.load(); used=0;
        HR(d.queue->Wait(d.colorReadyFence.Get(),m.cudaReadyValue),"Frame Warp RAW ready");
        ID3D12CommandList* copy[]={d.staticRawTransferLists[0][slot][frame].Get()};
        d.queue->ExecuteCommandLists(1,copy);
        const auto release=c.nextReleaseValue++;
        HR(d.queue->Signal(d.releaseFence.Get(),release),"Frame Warp RAW release");
        c.lastReleaseDone[slot].store(release,std::memory_order_release);
        m.state.store(CaptureState::kFree,std::memory_order_release);
        c.NotifyRecycle();
    } else if (!anchor || used>=maxOutputs) {
        deadline=0;
        WaitForSingleObject(mailboxEvent,4);
        continue;
    }
    const auto poseTime=UltraNativeFrameWarp::FramelessRequested() ? std::max<LONGLONG>(1,anchor) : std::max<LONGLONG>(1,anchor-LONGLONG(gV131PoseAgeMs*double(freq)/1000.0));
    const UINT64 done=d.nextAllocatorFenceValue++;
    d.experimentalWarp.Submit(d.queue.Get(),d.frameFence.Get(),done,frame,d.backBuffers[frame].Get(),
        d.cachedBackbufferRtvs[frame],poseTime,&SampleUltraNativeCamera,aspect,
        gCameraVerticalFovDegrees,gCameraHorizontalFovDegrees,fresh);
    const auto submitted=clockNow();
    HR(d.swapchain->Present(d.allowTearing?0:1,d.allowTearing?DXGI_PRESENT_ALLOW_TEARING:0),"Frame Warp Present");
    ++used;
    credit=false;
    const auto step=multiplier_ ? std::max(targetStep,interval/multiplier_) : targetStep;
    deadline=deadline && submitted-deadline<step ? deadline+step : submitted+step;
    if (fresh && needFreshFrame_.exchange(false) &&
        !PostMessageW(outputWindow,WM_APP_OUTPUT_VISIBILITY,TRUE,static_cast<LPARAM>(epoch)))
        needFreshFrame_.store(true);
}
