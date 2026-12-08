# Release status and roadmap

This is the initial PiStream source distribution. The installation and test workflows are provided for Linux qualification. The development machine used here was macOS ARM64. It did not have PyGObject, GStreamer, Debian packaging tools or registry connectivity for installing uncached npm/PyPI dependencies.

| Phase | Implementation | Checks performed locally | Remaining validation |
|---|---|---|---|
| Media | `backend/pistream/media.py`, `transport.py` and `backend/tests/test_loopback.py` implement and exercise the intended SRT audio/video path | Python compilation, worker dependency probe, listener/caller configuration tests | Run clear and encrypted Linux loopback, including reconnect and decoded timestamps |
| Control and hardware | `main.py`, `config.py`, `store.py`, `stream.py`, `system.py` and `desktop.py` implement API, state, configuration, Linux device discovery and monitoring | Python syntax compilation | Run pytest with the pinned environment. Verify V4L2, ALSA, KMS and GTK on hardware |
| Dashboard | `frontend/src/` provides the setup wizard and each dashboard page, with API and WebSocket integration | TypeScript checked using cached type packages. Presentation checks passed | Install pinned frontend dependencies, run the Vite build and Vitest, then run Playwright against FastAPI and GStreamer |
| Tailscale and discovery | `tailscale.py`, `discovery.py`, the root helper and socket unit implement explicit operations, mDNS and peer discovery | Root helper argument-validation contract passed | Test package installation, account enrollment, sign-in link, scoped discovery and direct/relay behavior on a real tailnet |
| Reliability and security | Administrator pairing and sessions, scoped discovery, worker recovery, dedicated service account and bounded status/logs | Native helper validation and compile checks | Exercise API authentication and recovery tests under Linux. Complete real reboot, network interruption, HDMI disconnect and format-change tests |
| Packaging | `packaging/`, `scripts/` and the GitHub Actions workflow build and test native ARM64/AMD64 packages | Installer and service-script shell syntax passed. Source archive integrity checked | Build and install both package architectures, execute CI and record hardware qualification |

## Run the current phases

From a supported Linux checkout:

```sh
python3 -m unittest discover -s tests -v
./scripts/install-test-dependencies.sh
npm --prefix frontend install
npm --prefix frontend run build
make dev
PYTHONPATH=backend .venv/bin/python -m pistream.media --probe
PYTHONPATH=backend .venv/bin/python -m pytest -q backend/tests/test_loopback.py
make test
npm --prefix frontend exec -- playwright install chromium
PISTREAM_PYTHON="$PWD/.venv/bin/python" npm --prefix frontend run test:e2e
./packaging/build-deb.sh
```

## Known limitations

- The source targets Debian 12/13, Raspberry Pi OS Lite 64-bit Bookworm/Trixie, and Ubuntu 24.04 with GStreamer 1.22 or later. Windows and macOS can manage PiStream in a browser.
- Automatic network selection binds one private IPv4 interface. Manual use is limited to a directly connected private LAN, an online Tailscale IPv4 peer or local loopback. Tailnet discovery queries port 8080 and this device’s configured dashboard port.
- Discovery reports at most 48 online tailnet peers per refresh, up to 64 mDNS announcements and up to 128 remembered devices.
- SRT bitrate and connection metrics are available where the GStreamer plugin exposes them. Receiver-side video bitrate is currently unavailable. Audio/video timestamp gaps do not measure end-to-end presentation sync.
- The receive worker monitors loss of decoded video and can restart the pipeline. Seamless input format changes and specific hardware codec combinations are pending qualification. The idle screen is shown between retry attempts.
- ALSA device naming and permissions depend on Linux drivers. GTK fullscreen requires an accessible user desktop. KMS fullscreen requires an available DRM device and compatible connector, mode and plane.
- One administrator, one configured stream, and one configured source or destination per device. Browser playback, automatic update and multi-stream workflows are future work.

## Next release milestones

1. Qualify the package, real SRT loopback and dashboard on Linux CI.
2. Run the physical checklist for Raspberry Pi 4, Raspberry Pi 5 and x86-64. Record successful capture and playback combinations.
3. Measure real latency, A/V sync and throughput on LAN, direct tailnet and relayed tailnet links.
4. Design support for multiple receivers and browser preview after qualifying the initial SRT appliance.
