# Implementation and verification plan

1. Build a PyGObject worker for MPEG-TS over SRT. Exercise synthetic video and AAC audio through an independent listener and receiver before physical capture and playback.
2. Add a FastAPI control plane with SQLite, device inspection and a supervised worker lifecycle.
3. Add the React dashboard, first-run flow, authenticated controls and live events.
4. Add mDNS and scoped Tailscale peer discovery. Isolate privileged Tailscale operations behind a fixed-operation helper.
5. Test input validation, credential handling, retries and fresh installation. Publish native package builds for the supported Linux targets.

The development host is macOS arm64. Linux uses V4L2, ALSA, DRM and systemd. Driver, hardware, account enrollment and boot validation require Linux. The software fallback is x264 and libav H.264. The desktop alternative is a fullscreen GTK 3/GStreamer window in the user's Wayland or X11 session.

## Runtime boundaries

FastAPI serves the compiled React app, checks administrator sessions and owns SQLite state. It runs one application process. The async supervisor launches and monitors a child media process. It exchanges JSON over private pipes and restarts failed pipelines using bounded exponential backoff. An SRT transport adapter sets connection properties without exposing passphrases in process arguments.

The transmitter uses V4L2 and optional ALSA input, or GStreamer test sources. H.264 and AAC pass through the MPEG-TS mux to an SRT listener. The receiver uses an SRT caller, MPEG-TS demux, H.264/AAC decoding and synchronized video and ALSA output. Device and plugin inspection executes separately from the long-lived pipelines. The supervisor waits for actual video before declaring a stream active.

Local mDNS advertisements and Tailscale peer graphs feed the same discovery view. Tailscale administration uses a permission-restricted Unix socket and a one-job systemd helper. The dashboard server remains unprivileged.
