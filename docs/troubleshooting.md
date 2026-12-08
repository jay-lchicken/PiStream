# Troubleshooting and synthetic media

## Check Linux devices and plugins

```sh
v4l2-ctl --list-devices
v4l2-ctl --device /dev/video0 --list-formats-ext
arecord -l
aplay -l
gst-inspect-1.0 srtsink
gst-inspect-1.0 x264enc
gst-inspect-1.0 kmssink
sudo journalctl -u pistream.service -f
```

If automatic audio matching fails, select the input explicitly or disable audio for video-only streaming. For missing KMS output, check that the TV is connected, the service account belongs to video/render, and another compositor does not hold DRM master. For an X11 or Wayland session use the desktop launch method in the user guide. If you can see the server but the stream is unavailable, check its state and that its SRT interface matches the network the receiver is using.

If the TCP dashboard loads but SRT fails, check the configured UDP port and interface, the network grant or firewall, and the passphrase on both devices. Raise SRT latency for links with greater round-trip delay or frequent loss, and reduce video bitrate if the network or CPU is saturated. Tailscale relay paths can vary in throughput and latency.

## Standalone SRT loopback

On Linux, run the sender and receiver in separate terminals on the same device. These commands exercise native SRT without a capture card or display.

Sender:

```sh
gst-launch-1.0 -e mpegtsmux name=mux alignment=7 ! \
  srtsink uri='srt://127.0.0.1:9000?mode=listener&latency=120' localaddress=127.0.0.1 localport=9000 wait-for-connection=false sync=false \
  videotestsrc is-live=true pattern=ball ! video/x-raw,width=640,height=360,framerate=25/1 ! \
    videoconvert ! x264enc tune=zerolatency speed-preset=ultrafast key-int-max=25 ! h264parse config-interval=-1 ! queue ! mux. \
  audiotestsrc is-live=true wave=sine ! audioconvert ! audioresample ! audio/x-raw,rate=48000,channels=2 ! \
    voaacenc bitrate=128000 ! aacparse ! queue ! mux.
```

Receiver:

```sh
gst-launch-1.0 -v srtsrc uri='srt://127.0.0.1:9000?mode=caller&latency=120' ! tsdemux name=d latency=0 \
    d. ! video/x-h264 ! queue ! h264parse ! avdec_h264 ! fakesink sync=true async=false \
    d. ! audio/mpeg ! queue ! aacparse ! avdec_aac ! fakesink sync=true async=false
```

To test the application worker through FastAPI on the same host, start the backend in demo mode and set the transmitter source to synthetic. The Linux integration tests exercise the packaged worker’s clear and encrypted SRT loopback, audio and video decode, and reconnection without a physical display.

References: [GStreamer SRT sink](https://gstreamer.freedesktop.org/documentation/srt/srtsink.html), [SRT source](https://gstreamer.freedesktop.org/documentation/srt/srtsrc.html), [DRM/KMS sink](https://gstreamer.freedesktop.org/documentation/kms/index.html).
