# Installation and user guide

We recommend Raspberry Pi OS Lite 64-bit for a dedicated Raspberry Pi. For an x86 mini PC, use Debian 12/13 or Ubuntu 24.04. Use a V4L2-compatible USB HDMI capture device on the transmitter. Plug the TV into the receiver's HDMI output. For an accessible dashboard, connect both appliances to a management LAN or your tailnet.

1. Follow [the README](../README.md) to install the native package on both devices and open their dashboards. Create a unique administrator account on each with the local setup code.
2. Set the transmitter to **Transmitter** and select HDMI capture or the synthetic test pattern. Select the device and audio entry explicitly if automatic matching finds no pair. Select a mode that the capture card actually exposes.
3. For LAN viewing select the appropriate LAN interface under **Listen on**. For tailnet viewing select the Tailscale IPv4 interface after enrolling. **Automatic** prefers Tailscale when available, then a private LAN interface. The listener serves one IPv4 interface at a time.
4. Use the 1080p30 preset or choose 720p30 if the capture device, codec or network cannot sustain the default. Start transmission. **Input preview** on Overview and the setup test shows the transmitter's HDMI input or test pattern, even when no receiver has connected.
5. Select **Receiver** on the other device. Choose a discovered transmitter, or enter the transmitter’s LAN IP, Tailscale IP, or MagicDNS hostname and UDP port. Select the display and ALSA audio output for local playback, or choose **Browser preview (video only)** as the renderer to watch without a display attached to the Pi. With both Renderer and Display set to **Automatic**, PiStream falls back to the browser preview when it detects no display. Set both devices to the same SRT passphrase if you enable encryption, then select **Connect**. The **Received video** panel on Overview and the receiver’s setup test shows the preview.
6. Enable **Resume streaming at startup** in Settings if both appliances should restore their configured actions across reboots. Stopping a stream during the current session does not change this preference.
7. Adjust volume or mute and select **Save settings** to apply the audio change live. For other running pipeline changes, stop the stream, save settings and start again.

Under **Network**, select **Install Tailscale**, confirm, and watch for completion. Select **Authenticate**, confirm, and open the displayed Tailscale sign-in URL. After enrollment, verify the assigned IPv4, MagicDNS name and peer list. A prior Tailscale installation with non-default settings may require its existing preferences to be reconciled by the system administrator. The dashboard never resets existing flags automatically.

Under **Diagnostics**, view GStreamer, hardware and transport data, or export a JSON report. Settings can export and restore a JSON configuration backup. Backups omit the administrator account, SRT passphrase and setup state. **Factory reset** resets PiStream locally and issues a new one-time administrator setup code. It does not sign the operating system out of Tailscale.

Changing the dashboard port takes effect at service restart. If an explicit port is set in `/etc/pistream/pistream.env`, it takes precedence over the dashboard value. Open the new address after restart.

For desktop playback, run PiStream as your logged-in desktop user with access to your X11 or Wayland session and choose **Desktop**. Stop the system instance first if it owns the same ports or display. The desktop process uses a separate writable data directory, for example:

```sh
sudo systemctl stop pistream.service
PISTREAM_STATIC=/opt/pistream/frontend PYTHONPATH=/opt/pistream/backend \
  /opt/pistream/venv/bin/python -m pistream --data "$HOME/.pistream-desktop"
```

The desktop dashboard binds to loopback by default. The root Tailscale helper is available only to its configured socket group.
