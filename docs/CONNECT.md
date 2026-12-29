# Connect a video source

[Back to DRIFT](../README.md) · [Full reference](../START%20HERE.txt)

Start with **Try demo**. If the demo is smooth and the camera is jerky, check the incoming rate, receiver and cable first. Confirm that the live camera appears in the goggles. Remove propellers and keep the air unit cooled for bench checks.

## DJI Goggles 3 with TinkerGlass

DRIFT implements the [v0.4.0 Screen Cast protocol](https://github.com/tinkerglass-org/tinkerglass/tree/v0.4.0/mods/screencast). You need a compatible installation on your goggles. **Leave DJI OTG off.** Close PC Display, the web viewer and any other receiver.

| Picture | USB | Wi-Fi | Overlay |
|---|---|---|---|
| Drone camera | Typically 720 × 540, up to 30 fps | Typically 360 × 270, up to 30 fps | Clean camera image |
| H.264 live view | Often 1920 × 1080 | Often 1920 × 1080 | Includes the received on-screen display |

These are examples for O3, subject to source mode and firmware. Check **Delays** for actual dimensions. A clean 4:3 picture may have side bars on a 16:9 TV. Upscaling does not remove text already embedded in the video.

### Cable

1. Use TinkerGlass USB mode and switch off its Network mod. Connect a data-capable USB cable to the PC.
2. In DRIFT open **Connect goggles → TinkerGlass Screen Cast → USB data cable**. Select the picture.
3. In the goggles open **More → tinkerglass → Mods → Screen Cast**. Enable it, then click **Connect** in DRIFT within 30 seconds.
4. If the dedicated video interface is unavailable, try Wi-Fi. DRIFT does not install drivers or mods.

### Wi-Fi

1. Turn off DJI Wi-Fi and PC Display. Start the TinkerGlass Network mod in Hotspot or Join mode. Change the default hotspot password. This video stream is unencrypted.
2. Connect the PC to the same network. Start Screen Cast on the goggles.
3. In DRIFT choose **Wi-Fi network** and enter the goggles' address. Hotspot commonly uses `192.168.4.1`, port `47800`. Join mode uses the address shown on the goggles.
4. Connect one viewer. Stop Screen Cast and Network when done.

## DJI Goggles 3 with DJI OTG

1. Stop TinkerGlass Screen Cast and PC Display. If OTG is greyed out, disable automatic mod startup and restart the goggles.
2. Connect a data cable. Under **Settings → About** enable **OTG Wired Connection to Computer**. Enable **Share Liveview to Mobile Device via Wi-Fi** in the goggles' quick menu. Menu names vary.
3. In DRIFT choose **Connect goggles → DJI OTG**. DRIFT checks the DJI Remote NDIS adapter. Only approve an address change if the selected interface is the DJI USB adapter. Never apply this setting to Wi-Fi or ordinary Ethernet.
4. If you see overlays on O3, try turning Camera View Recording off under advanced camera settings. Confirm the pilot still sees critical information. Restore the setting if the image goes blank.

## DJI FPV Goggles V2 · experimental

Check that the air unit is linked and you have live video. Close other viewers. Connect USB and choose **FPV Goggles V2 USB**. This path expects WinUSB on the **Vision / Bulk Interface (Interface 3 / MI_03)**. Leave storage and other interfaces alone. No OTG address setup applies to this path. See the [receiver project](https://github.com/Evols/dji-goggles-bridge) for compatibility details.

## Share with a TV

HDMI is the simplest way to avoid browser latency. Use Windows **Extend** and select the second display in DRIFT. On a trusted LAN, choose **Output → Start TV link** and open the link on the TV. If H.264 playback fails, try Compatibility mode. The TV feed is video only.

For a poor connection, try **Stop feed**, close any competing viewer and restart the source. See [troubleshooting and performance](../START%20HERE.txt) before changing system settings.
