# How a frame reaches the audience

DRIFT has a local monitor and a separate programme output. **Compare** affects the operator's monitor. The audience can watch a replay or camera B while flight recording continues from the primary input.

| Stage | Source files | Responsibility |
|---|---|---|
| Input | [bridge](../app/dji_goggles_bridge.py), [G3](../app/goggles_3.py), [V2](../app/goggles_v2.py), [Screen Cast](../app/cast.py) | Receive the selected transport, validate records and decode the video. |
| Processing | [video](../app/video.py), [vision](../app/vision.py), [optics](../app/optics.py), [native kernels](../app/fast.c) | Select the working resolution, estimate motion, transform and grade the picture, optionally run local AI models. |
| Timing | [pacing](../app/pacing.py) | Choose a steady video cadence and keep the presentation queue bounded. |
| Monitor | [main](../app/drift.py), [interface](../app/design.py), [studio](../app/studio.py) | Manage presets, routing, diagnostics, screen selection and hotkeys. |
| Output | [broadcast](../app/broadcast.py), [TV link](../app/tvlink.py), [remote](../app/remote.py) | Handle rolling replays, branding, virtual camera, browser output and remote controls. |
| Files and streams | [media](../app/media.py), [clip editor](../app/editor.py) | Manage encoder processes, microphone audio, local recording, RTMP output, trims and new exports. |

## Timing and quality

A camera can send frames in bursts. Live pacing holds a short queue to absorb some of that variation. A local file has a different clock. DRIFT selects a cadence using timestamps before expensive conversions. A 50 fps recording with the 30 fps ceiling can run at 25 fps for even spacing.

Stabilization trades time and crop room for motion correction. Look-ahead lets the tracker use future frames. Setting zoom to zero removes correction room. The Delays panel reports shared passes together and shows presentation wait separately. Parallel encoder times cannot be added to obtain glass-to-glass latency.

Use a short clip with a visible high-contrast edge to compare the same motion across presets. Record source dimensions, processing size, output route and presentation gaps. Check **Original** and **Direct** before concluding that a particular effect caused a stall.
