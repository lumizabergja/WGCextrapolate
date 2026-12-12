# FG Global V6 | Windows x64

Extract and run FG.exe. Use a windowed or borderless SDR game on the NVIDIA
GPU. Select the game window, check the active profile and press Start or F8.
Use F8 to stop before switching mode or resolution. If capture blocks while
a game is paused, resume rendering so the driver can finish. Start at 320 FPS
on a 320 Hz display. The target is for predictions. Fresh frames take priority.

## Profile selection

Auto matches window titles containing Counter-Strike 2 or League of Legends
and otherwise uses General. Auto assumes 4:3 stretched for CS2. It cannot
detect the game's aspect or camera settings. Manual selections override it.

* CS2 4:3 stretched assumes 90 degrees horizontal before stretching.
  Use for 1280x960 or 1440x1080 stretched. Native widescreen assumes the
  same vertical view with the horizontal view expanded to the capture aspect.
  Both preserve fixed center and HUD zones. Zoom and custom HUDs may mismatch.
* League uses planar scrolling and fixed cursor and default HUD regions.
  Pick the match window, not the launcher. Try local brightness off first.
* General works best with side scrollers and top-down games. It preserves
  a region at the OS cursor without imposing League's HUD layout.
* 3D custom uses the horizontal field of view (50 to 130 degrees) and
  preserves a small center region. Try it for first- or third-person games
  where turning the camera dominates motion. It cannot account for parallax.

## What is predicted

CUDA compares two real images at 512 sampled locations, selecting one camera
transform over a +/-32 pixel center displacement search per axis. Perspective
profiles rotate camera rays for both matching and sampling. Flat profiles use
translation and can optionally extend consistent three-frame brightness trends.
No dense optical flow, NVOFA, game injection, input simulation or mouse-based
prediction. Camera direction changes must appear in capture before FG sees them.
The fixed masks may produce seams. Large turns, cuts and low confidence can
repeat the latest picture. Stationary camera output can be duplicate images.
Individual objects, UI changes and game events cannot be predicted separately.

Needs driver support for NvFBC CUDA PID capture, NvFBC64.dll and nvcuda.dll.
Unsupported or protected capture stops. There is no fallback. Try a practice
session first. Capture compatibility and latency are unverified. Grab to submit
excludes capture, pending GPU work and scanout. It is not mouse latency.

## Build

Use build.cmd from an x64 Visual Studio developer prompt with CUDA 12.9,
Windows SDK and Python 3. CPU tests exercise synthetic rotations, translations,
cuts, masked regions, local brightness and scheduling. No GPU required to build.
