<p align="center"><img src="Drift.png" width="84" alt="DRIFT logo"></p>
<h1 align="center">DRIFT · FPV Studio</h1>
<p align="center"><strong>Give spectators a smoother view of your flight.</strong><br>
An open-source video studio for Windows, made by <strong>Oded Terner</strong>.</p>

<p align="center">
<a href="https://github.com/gravity-ot/DRIFT/releases"><img alt="Windows x64 public beta" src="https://img.shields.io/badge/Windows_x64-4.0_beta-48dbac?style=flat-square"></a>
<a href="LICENSE"><img alt="License GPLv3" src="https://img.shields.io/badge/license-GPLv3-283e47?style=flat-square"></a>
<a href="docs/BUILD.md"><img alt="Python 3.12" src="https://img.shields.io/badge/Python-3.12-3776ab?style=flat-square"></a>
</p>

DRIFT receives video from compatible DJI digital FPV goggles, stabilizes it on a PC and sends a separate spectator view to a TV, browser or livestream. Keep recording the flight while the audience watches an instant replay. After landing, trim the best pass and export it as a new MP4.

**[Windows downloads](https://github.com/gravity-ot/DRIFT/releases) · [DRIFT Wiki](https://github.com/gravity-ot/DRIFT/wiki) · [Connection guide](docs/CONNECT.md) · [Full manual](START%20HERE.txt) · [Run from source](docs/BUILD.md) · [Report an issue](https://github.com/gravity-ot/DRIFT/issues/new/choose)**

![DRIFT monitor with six studio modes, stabilization controls, recording and fullscreen output](docs/monitor.png)

> [!IMPORTANT]
> **Fly using your goggles.** DRIFT is for spectators and recording. The processed feed can lag, freeze or disconnect. DRIFT has no aircraft control functions.

## Your first session

1. On a Windows 10 or 11 x64 PC, download **DRIFT-4.0-Windows-x64.zip** from the [release assets](https://github.com/gravity-ot/DRIFT/releases). Choose the named installer ZIP. GitHub's automatic source archives are for developers.
2. Extract it and run **DRIFT-4.0-Setup.exe**. Allow about 650 MB of free space. Setup downloads roughly 205 MB of pinned dependencies and checks their hashes. The beta is unsigned. Only run a copy you trust.
3. Open **DRIFT Studio 4** and click **Try demo**. Press **Compare** to see the original on the left and the processed view on the right. The audience sees only the programme output.
4. Select **Stop feed → Connect goggles**, or drop a local clip onto the monitor. Use **Smooth TV** as a starting point for spectators.
5. Connect the TV by HDMI, set Windows to **Extend**, select the TV display and press **F11**. For wireless viewing, use **Output → Start TV link** on a trusted network.

Local playback, recording and editing work offline after setup. No DRIFT account is needed.

## Compatible video sources

| Input | Connection | What to expect |
|---|---|---|
| DJI Goggles 3 | DJI OTG, USB data cable | Requires a working DJI USB network adapter and LiveView sharing. |
| DJI Goggles 3 with TinkerGlass | Screen Cast over USB or Wi-Fi | Keep DJI OTG off. Choose clean camera frames or H.264 live view with the received overlays. Requires the separate compatible mod. |
| DJI FPV Goggles V2 | USB, experimental | Requires a linked air unit and WinUSB on the Vision / Bulk video interface (MI_03). |
| Local video | Drag and drop or Open clip | MP4, MOV, M4V, MKV and AVI, subject to codec support. |
| Built-in demo | No hardware | Test the monitor, filters and outputs with a moving chart. |

The aircraft must already display video in the goggles. Output support depends on the goggles, firmware and video mode. **DJI FPV Goggles V2 and DJI Goggles 2 are different products.** Direct inputs for Goggles 2, Integra and N3 are not included. See the [connection guide](docs/CONNECT.md) for clean-feed resolution, USB setup and troubleshooting.

## What DRIFT does

| Workspace | Controls and capabilities |
|---|---|
| **Monitor** | Original bypass, before/after split, detachable monitor, fullscreen programme display, input rate, displayed FPS, processing delay, stabilization correction, CPU and GPU meters. |
| **Picture** | Frame-based stabilization, smoothing, fixed or dynamic crop, fast-turn following, horizon leveling and recentering. Save profiles, load a 3D `.cube` LUT, tune colour, sharpening and noise reduction, import lens profiles or calibrate with a checkerboard. |
| **Enhance** | Auto, 540p, 720p, 1080p or native processing. Live AI, comparison crops, exposure and white balance, deblocking, prop-edge crop, motion blur, motion-following portrait crop, frame pacing, look-ahead, optional auto optimization and lightweight playback copies. |
| **Recording** | Manual or optional automatic start on the first live frame. Record processed MP4 and optionally a separate unfiltered, re-encoded backup. Choose H.264 or H.265, bitrate, target FPS, date folders, microphone and gain. Auto checks NVIDIA, Intel and AMD encoders with CPU fallback. |
| **Replay** | Arm a rolling buffer. Replay 5, 10, 15 or 30 seconds at 1×, 0.75×, 0.5× or 0.25×. Save up to 30 seconds even when a full recording was off. Buffer length depends on available frames and memory. |
| **Clip editor** | Browse recordings and replays, step frame by frame, trim in/out points, change speed from 0.25× to 4×, set audio volume from 0 to 200%, crop to 9:16 and preview AI on a single frame. Export a separate MP4 without overwriting the source. |
| **Broadcast** | Switch between the drone, a second camera, a timed intro or a standby card. Cut or fade, send H.264 over RTMP/RTMPS, and use a phone as a private-network remote. |
| **Output** | HDMI fullscreen, H.264 browser TV link with JPEG fallback, QR pairing links and virtual-camera output through an installed OBS Virtual Camera or Unity Capture driver. Add a text or PNG watermark with corner and opacity controls. |
| **Delays & System** | Inspect per-stage timings, presentation gaps and dropped frames. Benchmark filters and copy diagnostics. Configure preferences, shortcuts, theme, hardware decoding, OpenCL, OTG auto-start and reconnect. |

## Choose a mode

| Mode | Requested look-ahead | Good starting point for |
|---|---:|---|
| **Strong** · default | 240 ms | Heavy vibration with room for a fixed crop |
| **Smooth TV** | 150 ms | A TV audience and more field of view |
| **Cinematic** | 280 ms | Slow turns, a warmer look and automatic exposure |
| **Broadcast** | 150 ms | Changing lighting and automatic white balance |
| **Performance** | 0 ms | Lighter processing with stabilization |
| **Direct** | 0 ms | Checking the source without stabilization |

Look-ahead is one part of latency. Live pacing adds about two frames at 30 fps. Radio transmission, decoding, encoding, browser buffering and the display add more. **Delays** measures work on the PC. Compare actual output FPS and presentation gaps before increasing the processing resolution.

### AI and resolution

**Restore** enhances the existing image at its current dimensions. **Fast** and **Detail** can enlarge eligible inputs up to 1080p by 2× per dimension. **Detail** uses FSRCNN and can be slow. Larger inputs fall back to Restore. The editor and live monitor have independent AI settings. AI can invent detail, and it cannot recover the camera's original onboard recording from a lower-resolution downlink.

Stabilization estimates motion from pictures without camera gyro data. It needs crop room and visible features. Fast rolls, sky, rolling shutter and severe blur can limit correction. For uneven output, start with **Direct**, compare **Performance** at 720p, leave AI off and check **Delays** before enabling more effects.

## Shortcuts

| Action | Shortcut | Action | Shortcut |
|---|---|---|---|
| Fullscreen / exit | F11 / Esc | Record | Ctrl + R |
| Replay / return live | Ctrl + Space | Save replay | Ctrl + S |
| Recenter | Ctrl + H | Clip editor | Ctrl + E |
| Drone / camera B | Ctrl + 1 / Ctrl + 2 | Standby / intro | Ctrl + B / Ctrl + I |

Reassign these under **System → Customize shortcuts**.

## Sharing and privacy

Recording, microphone capture and network sharing start off. Use TV links, TinkerGlass network mode and the phone remote only on trusted private networks. Anyone with an active link on the network may be able to watch or operate the corresponding controls. Stop sharing to expire links. Keep stream keys and QR codes out of screenshots. Read the [security notes](SECURITY.md).

## Development

For the source version use Python 3.12 x64. The [build guide](docs/BUILD.md) covers the virtual environment, icon preparation, tests, native acceleration and Windows packaging. See [how DRIFT processes video](docs/ARCHITECTURE.md) and [how to contribute](CONTRIBUTING.md).

This is a public beta. Automated checks exercise the demo, presets, AI image sizing, frame cadence and package validation. Physical goggles, Windows drivers, GPU codecs and TV browsers still need hardware-specific checks. Hardware reports are welcome.

## Credits and license

**Made by Oded Terner.** Original DRIFT code is licensed under the [GNU General Public License version 3 only](LICENSE) (`GPL-3.0-only`). Third-party components retain their respective licenses. See the [notices](licenses/NOTICE.txt) and [Goggles Bridge license](app/Bridge-LICENSE.txt).

Thanks to [DJI Goggles Bridge](https://github.com/Evols/dji-goggles-bridge/tree/v0.2.0), [TinkerGlass](https://tinkerglass.org/mods/), [Gyroflow lens profiles](https://github.com/gyroflow/lens_profiles), [FSRCNN](https://github.com/Saafke/FSRCNN_Tensorflow), [Lucide](https://lucide.dev/) and [Inter](https://rsms.me/inter/). DRIFT is an independent project with no DJI or TinkerGlass affiliation.
