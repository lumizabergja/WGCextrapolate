# FG Global V13 | Windows x64

## Native Reflex + Boost (always on)

Official NVIDIA NVAPI SDK linked into FG. On Start, FG requests low latency and Boost on its own DX11 device with no NVAPI FPS cap. One Sleep call is made per admitted output frame before choosing or producing the output; cancelled predictions reuse admission. Markers describe FG preparation, draw and Present, not game input or simulation. Marker optimization disabled because the game timeline is unavailable. No UI toggle. Initialization, SetSleepMode or Sleep failures stop FG explicitly; marker failures are logged. Reflex-Status.txt records driver status and sleep duration on Stop. Driver overrides can prevent effective low-latency mode. Boost request is not a clock measurement. Reflex does not control the captured game. Driver sleep may affect pacing; compare to V12. Source builds require the pinned official NVAPI SDK in nvapi/ or NVAPI_PATH. CI cannot verify live Reflex.

## Run

1. Extract the whole archive to a new folder. Run FG.exe directly if included. For source-only archives, build.cmd requires Visual Studio C++ x64, CUDA supporting sm_120 and Python 3.
2. Use a windowed or borderless SDR game on the NVIDIA GPU. Select the
   match window, check the active profile and set the output target.
3. Press Start or F8. Stop with F8 before changing options or resolution.
   If the capture driver is waiting for a paused game, resume rendering
   so its current call can finish.

For a 320 Hz monitor, leave Dynamic target FPS at **320**. The app follows
the captured game rate automatically, including changes between 25 and
320 FPS. Leave automatic HUD protection on and local brightness off to
start. No fixed game FPS cap or multiplier is required. Choose your game
FPS separately. Higher sustainable real FPS gives the app fresher input.

The target applies to real and generated frames combined. Each new real
capture takes priority. Real frames can exceed a lower output target.
For example, steady 25 FPS with a 320 target needs 295 predictions per
second after warm-up. At 319 it needs one and at 320 it needs none. Those
are scheduling goals. GPU load, capture timing and Windows presentation
can reduce what reaches the screen.

Requires the NVIDIA driver, NvFBC64.dll, nvcuda.dll and working NvFBC PID
capture. Protected or unavailable capture stops. The app is external and
does not inject into the game or send input. No optical flow, NVOFA, alternate
search engine. The same global estimator expands its search window selectively. No toolkit or Python needed to run after a successful Windows build. Building requires Visual Studio C++ x64 tools, a CUDA toolkit supporting sm_120, and Python 3.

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
* CUDA analysis times preparation, camera estimation and optional HUD work.
  It excludes images prepared only as a reference. CUDA prediction measures
  the warp of a submitted synthetic frame. The copied report also includes
  the p95 GPU time of dropped predictions collected before stopping. CUDA
  events may include scheduling delays. These values measure separate stages.
* Gaps guarded counts real-frame intervals where a scheduled prediction
  was held near the estimated next capture. Drops counts launched predictions
  abandoned before presentation. Analysis skipped counts real images for
  which preparation was omitted to avoid backlog or excess work. Reference
  only counts images retained without a motion search when the game already
  fills the target. These counts are cumulative.
* Real and generated FPS count submissions in the latest reporting interval.
  They cannot confirm what reached the monitor. None of the timings measure
  the game's input processing, capture duration, screen scanout or network.

Check-GPU.cmd runs an optional CUDA-only check on CUDA device 0. It uses a
1920x1080 scroll and a 1280x960 perspective turn, with 8 warm-up pairs and
128 measured pairs each. It validates motion, luma, reduced images and a
HUD sample, then displays GPU timings. It does not open the capture driver.
It cannot confirm live game performance or compatibility.

## How V12 adapts

* For each capture the scheduler estimates the next arrival from recent
  gaps, discarding the shortest and longest once it has seven. It checks
  for sudden changes and ramps. Warping uses the actual pair interval.
* It spreads predictions over the estimated gap and carries fractional
  slots into future gaps. A real capture can interrupt a prediction.
  The guard around expected arrivals adapts to timing variation, host
  overhead and GPU time, including work discarded before presentation.
* At the output target, the app can retain the latest luma reference and
  skip camera search and HUD work. At higher rates or under a backlog it
  can defer analysis while retaining the previous luma reference. Motion uses the actual interval between the prepared images, and a long discontinuity still resets history.
* Normal motion search uses the original 17x17 coarse / 99 fine candidates. After rejection or near the original range boundary, the next pair can use a 33x33 coarse / 171 fine window spanning up to ±128 pixels. Successful large shifts guide the next normal search. Repeated failure alternates normal and wide search to limit work.
* The integer match is refined using neighboring costs where available (Q8 fractional offsets). Perspective predictions use the existing bounded 1.5-interval host horizon rather than freezing at one interval. This does not reconstruct newly exposed pixels or independent object motion.
* A completed CUDA analysis publishes its result via a small pinned-memory snapshot. Rejected or stationary pairs are counted separately; with local brightness off, no unchanged synthetic frame is submitted for those pairs. Stationary output therefore may report a lower generated FPS; the monitor can repeat its last image.
* DXGI admission checks no longer wait for up to 8 ms in one call. A miss polls again after a short interruptible timer wait. The actual DXGI Present call and CUDA-D3D interop calls can still block.
* Native-resolution presentation, NvFBC capture, profiles, optional local brightness and automatic HUD protection remain. No new artificial buffering, optical flow, NVOFA, AI or input injection.

## V12 validation and limitations

CPU tests passed on Linux (g++ C++20): existing motion/HUD emulation, 15 expanded-search translation cases, subpixel helper checks, metrics unit tests and the unchanged pacing simulation across 87,616 steady input/target combinations and 296 jitter traces. The pacing CSV describes the scheduler model, not the new Windows/DXGI admission loop. Check the Windows build workflow for MSVC/NVCC compile and build-time tests. CUDA kernel execution, actual GPU latency and game compatibility remain unverified. Wider search may cost more on rejected pairs; this version is not a measured latency improvement over V11. No independent velocity/acceleration model or new HUD algorithm is implemented. The existing HUD mask remains integer-aligned while output motion can be fractional. Global motion cannot recover hidden surfaces or independent object movement.

The Copy timings output adds rejected motion pairs, stationary pairs, wide searches and DXGI admission poll misses (not necessarily missed display slots). Compare against V11 at the same game FPS and settings. Local brightness is experimental and may still submit unchanged pixels.

## Reading Pacing-Simulation.csv

The Windows build runs a deterministic CPU test of every integer input and
target pair from 25 through 320. It also checks changes between all rates,
ramps, pauses, and a 4 ms prediction cost under load. The CSV gives the
extra tests for the 320 target, one row for each nominal game rate.

* Steady columns cover 10 seconds after one second of warm-up. Gaps are
  between simulated submissions, including real frames, in microseconds.
* Jitter columns use 60 times the nominal game rate in capture intervals.
  Each interval has a random offset between -1.5 and +1.5 ms, seed 1937.
  Within 400 us counts predictions submitted less than 0.4 ms before
  the next capture. Cancelled counts predictions abandoned before display.
* The CSV simulation assumes a 0.20 ms prediction cost, timely wake-ups,
  immediate access to the swap chain and no capture loss. It cannot
  measure your GPU, game performance, image quality or input latency.

## Limits

At 25 real FPS, new frames arrive about 40 ms apart. The predictor estimates
one camera motion from real frames. New input must first appear in capture.
A sudden FPS drop may leave an unfilled gap until the slower cadence is
observed. Predictions stop at the earlier of 50 ms or 1.5 times the last
real interval. Independent motion, newly exposed areas, parallax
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

## V14 experimental raster beam racing

The checkbox is off by default: unchecked preserves V13 pacing. Enable before Start. Use a fixed-refresh borderless game on the target monitor and disable VRR for initial testing. This mode queries the current scanline via public D3DKMT APIs and schedules full-frame tearing presents toward four active-scanout bands per refresh, reducing to two bands if the measured workload exceeds the budget. At 320 Hz the nominal output target is 1280 (or 640) presents/s, not guaranteed displayed frames. Real captures retain priority. No changes to V13 capture, CUDA prediction, HUD protection or Reflex/Boost. This does NOT render directly into a front buffer, implement per-slice mouse input, or verify Independent Flip. DWM may discard or compose intermediate presents; use PresentMon and a high-speed camera to validate actual scanout and latency. Read Beam-Status.txt after Stop for probe status, aligned plans and submitted predictions. If tearing or raster queries are unavailable the normal target is used. Fixed-refresh and a stationary output are required for meaningful testing. The scanline timing estimate is approximate; no hardware testing has been performed.
