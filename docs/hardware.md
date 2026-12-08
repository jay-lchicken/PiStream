# Hardware and hands-on validation

| Platform | Operating system | Media path to verify |
|---|---|---|
| Raspberry Pi 4 | Raspberry Pi OS Lite 64-bit Bookworm/Trixie | UVC HDMI input, USB ALSA audio, V4L2 H.264 where available, KMS HDMI display and audio |
| Raspberry Pi 5 | Raspberry Pi OS Lite 64-bit Bookworm/Trixie | UVC input, software x264/H.264 decode or capture-device H.264 passthrough, KMS HDMI and ALSA |
| ARM64 SBC | Debian 12/13 or Ubuntu 24.04 | Software codecs, board-specific V4L2 and DRM drivers |
| Intel/AMD x86-64 | Debian 12/13 or Ubuntu 24.04 | VA encoding/decoding where installed, software fallback, KMS or GTK desktop |
| NVIDIA x86-64 | Same Linux matrix | NVIDIA codecs when drivers and matching GStreamer plugins provide them, software fallback |

Pi 5 lacks the Pi 4’s dedicated H.264 encoder. PiStream considers installed plugin candidates and verifies activation by bringing up a real pipeline. Installed plugins alone do not indicate hardware availability. Up to 4K30 is a configuration target and depends on capture hardware, bus bandwidth, processing and rendering. Integer FPS is supported. V4L2 devices that report only stepwise modes or fractional NTSC rates require hardware-specific negotiation outside this release’s preset detection.

Use a USB capture card that exposes a real V4L2 capture interface and an ALSA audio device. USB audio pairs by the sysfs USB parent when possible. A GPU or Raspberry Pi HDMI output port cannot serve as an HDMI capture input. Copy-protected HDMI content can fail to capture.

## Physical acceptance procedure

Run this checklist on each target platform and record OS release, GStreamer version, capture model, target quality, active codecs and observed results.

1. Install the correct Debian package. Reboot and confirm the dashboard and non-root service start.
2. Connect a source producing unprotected HDMI with a visual flash and coincident audio cue. Verify device discovery and modes. Use a basic pattern or a stopwatch first if no sync reference is available.
3. Transmit at 720p30 over Ethernet, then 1080p30. On a receiver test the physical display, mute, volume and HDMI audio. Observe ten minutes of stability and record system load and actual measured rates.
4. Unplug and reconnect capture; then interrupt and restore network connectivity. Check recovery in the dashboard and at the TV. Repeat with audio disabled and with an input format change.
5. Repeat with hardware codec selection and with software fallbacks recorded. Test a control-plane login on a second device during playback.
6. Check Tailscale enrollment from a fresh install, MagicDNS manual connection, tailnet discovery, and relay/direct reporting. Test matching and mismatching optional SRT passphrases.
7. Measure A/V sync with the cue captured at the source and receiver. The diagnostics timestamp gap is useful for locating pipeline timing issues but is not a physical lip-sync measurement.
8. Try a receiver reboot with resume enabled. Verify saved configuration, the correct display, and return of video and audio without a new browser action.

Reference: [Raspberry Pi H.264 performance white paper](https://pip-assets.raspberrypi.com/categories/685-app-notes-guides-whitepapers/documents/RP-010033-WP-1-H.264%20encoding%20performance%20on%20Raspberry%20Pi%205_series%20computers.pdf).
