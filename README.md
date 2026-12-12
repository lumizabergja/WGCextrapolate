# FG Global V10 | Windows x64

## Run

1. Extract the whole archive to a new folder. Run FG.exe directly.
2. Use a windowed or borderless SDR game on the NVIDIA GPU. Select the
   match window, check the active profile and set the output target.
3. Press Start or F8. Stop with F8 before changing options or resolution.
   If the capture driver is waiting for a paused game, resume rendering
   so its current call can finish.

For 320 Hz, start with a stable 160 game FPS and a 320 FPS target. Leave
automatic HUD protection enabled and experimental local brightness off.
Use a practice session to compare with V9. Game FPS is set in the game.
The target controls prediction pacing. Real frames can exceed the target.

Requires the NVIDIA driver, NvFBC64.dll, nvcuda.dll and working NvFBC PID
capture. Protected or unavailable capture stops. The app is external and
does not inject into the game or send input. No optical flow, NVOFA, alternate
search engine or exhaustive fallback. No toolkit or Python needed to run.

## Profiles

Auto matches the window title. It assumes 4:3 stretched for Counter-Strike 2,
chooses top-down scrolling for League of Legends and General otherwise.
Manual choices override Auto.

* CS2 4:3 stretched assumes a horizontal field of view of 90 degrees before
  stretching. Use it for 1280x960 or 1440x1080 stretched.
* CS2 native uses the same vertical view expanded to the capture aspect.
  Choose it manually for widescreen CS2. Zoom can change the mapping.
* League and General predict planar translation. Select the League match
  window instead of the launcher. Optional local brightness extends a
  consistent three-frame luminance trend. It only applies to these profiles.
* 3D custom uses a horizontal field of view of 50 to 130 degrees. Try it
  in games where turning the camera dominates the image motion.

## Timings

After a few seconds, stop with F8 and click Copy timings. Only the button
writes to the clipboard. No gameplay or mouse data is recorded to disk.
For an A/B test, use the same resolution, graphics settings, FPS caps,
HUD options, route and camera turns. Compare several runs after warm-up.
Use an external high-speed camera for an input-to-visible-response test.

The status rows report microseconds. p50 is the median. p95 is the value
at or below which 95% of the samples fell. Each series retains its latest
512 measurements. A dash means that series has no completed sample yet.

* Grab to Present measures CPU time from the capture thread's timestamp
  just after the grab to just before the real frame's Present call.
  Through Present extends that measurement until the call returns.
  V9's Grab to submit mean ended before drawing and is not directly comparable.
* CUDA analysis times preparation, camera estimation and optional HUD work.
  CUDA prediction measures the warp of a submitted synthetic frame. CUDA
  event intervals may include scheduling delays. These are separate stages
  and do not add up to end-to-end latency.
* Gaps guarded counts real-frame intervals where a scheduled prediction
  was held near the estimated next capture. Drops counts launched predictions
  abandoned before presentation. Analysis skipped counts real images for
  which preparation was omitted to avoid backlog. Those counts are cumulative.
* Real and generated FPS count submissions in the latest reporting interval.
  They cannot confirm what reached the monitor. None of the timings measure
  the game's input processing, capture duration, screen scanout or network.

Check-GPU.cmd runs an optional CUDA-only check on CUDA device 0. It uses a
1920x1080 scroll and a 1280x960 perspective turn, with 8 warm-up pairs and
128 measured pairs each. It validates motion, luma, reduced images and a
HUD sample, then displays GPU timings. It does not open the capture driver.
It cannot confirm live game performance or compatibility.

## Changes since V9

* A separate priority stream releases real captures for presentation.
  Luma conversion, downsampling and estimation now follow the real draw.
  The work stream fences a slot before returning it to capture.
* The predictor can discard an unfinished output while it is still mapped.
  The next real capture does not need to wait for the discarded prediction's
  output buffer. CUDA priorities cannot interrupt work already executing.
  The driver, interop and swap chain can still introduce waits.
* The scheduler uses a seven-interval median, recent jitter and observed
  GPU and host work to position predictions away from expected real grabs.
  When a game frame is late it can resume after a short guard window.
  If captures outrun the target or analysis is busy, V10 can skip work and
  rebuild history. A steady pair is required before predictions resume.
* Luma and 4x4 box averages share one kernel. HUD classification and
  edge smoothing share another, using separate old and new histories.
  The 289 coarse and 99 full-resolution candidates, camera projection,
  sampling and automatic HUD rules remain those of V9.

## Limits

The predictor estimates one camera motion from real frames. New input must
first appear in capture. Independent motion, newly exposed areas, parallax
and game events cannot be recovered. Search spans +/-32 pixels on each
axis. Rejected estimates and static scenes can yield duplicates. Automatic
protection compares screen and camera alignment. Moving cursors, translucent
overlays and rapidly changing UI can be misclassified. A higher submitted
FPS does not guarantee lower input latency.

## Rebuild

Use build.cmd in a Visual Studio x64 developer prompt with Windows SDK,
CUDA 12.9 and Python 3. It embeds native sm_120 and portable PTX in the
same CUDA module. Tests cover timing, CPU reference math, tiled mask edges,
synthetic motion and shader compilation. The optional GPU check requires
a CUDA-capable PC. The Windows build is not a hardware latency benchmark.
