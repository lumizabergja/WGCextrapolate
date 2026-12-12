# FG Global V9 | Windows x64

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
  Zoom changes may reduce prediction accuracy.
* League uses planar scrolling.
  Pick the match window, not the launcher. Try local brightness off first.
* General works best with side scrollers and top-down games.
* 3D custom uses the horizontal field of view (50 to 130 degrees). Try it for first- or third-person games
  where turning the camera dominates motion. It cannot account for parallax.

## Automatic HUD protection

Enabled by default for every camera profile. Stop with F8 before changing
the checkbox. Use the same scene and camera pan with it off to compare.
Off skips the protection buffers and both mask passes. No fixed HUD or
cursor rectangles are used. This does not independently draw the OS cursor.

For each accepted pair, compare brightness at the same position against
the camera-aligned position. Accumulate confidence, smooth the edges and
use the mask for all predictions. Check both the destination and source
to reduce displaced copies. Rejected cuts clear history. A frame gap
resets history on the next valid pair. The mask costs two bytes per pixel
and additional GPU work. Animated or translucent overlays, moving cursors,
low contrast and objects moving with the camera can confuse detection.
No semantic detection of game objects or independent motion prediction.

## What is predicted

CUDA always checks 289 quarter-resolution candidates with 256 samples each,
then 99 native-resolution candidates with 512 samples each. These cover the
coarse estimate, the last accepted shift and zero motion. The search stays
within +/-32 pixels per axis. No exhaustive search, NVOFA or alternate engine.
Weak matches can repeat the current frame. This can miss sudden motion or
fine repetitive textures. The reduced comparison count excludes downsampling,
GPU launches, rendering and HUD protection. Latency has not been measured. Perspective
profiles rotate camera rays for both matching and sampling. Flat profiles use
translation and can optionally extend consistent three-frame brightness trends.
No dense optical flow, NVOFA, game injection, input simulation or mouse-based
prediction. Camera direction changes must appear in capture before FG sees them.
Mask boundaries may show seams. Large turns, cuts and low confidence can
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
