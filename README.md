# PiStream

PiStream sends HDMI video and audio between Linux devices on the same LAN or private Tailscale network. Set each device up as a transmitter or a receiver from its own web dashboard. The transmitter needs an HDMI capture device. Connect the receiver’s HDMI output directly to the display.

**Starting point for two Raspberry Pis:** use Raspberry Pi OS Lite 64-bit Bookworm or Trixie. Start with 1080p30 at 6 Mbps on a wired network. A Pi 5 can use software H.264 encoding. A Pi 4 can try its available V4L2 codec and fall back to software when the installed driver and plugin cannot run the requested pipeline. The supported platform matrix and validation status are in [Hardware and hands-on validation](docs/hardware.md).

## Install from a checkout

Use Debian 12 or 13, Raspberry Pi OS 64-bit Bookworm or Trixie, or Ubuntu 24.04 on AMD64 or ARM64. Sign in as a regular user with `sudo` access. A first install from source needs internet access to download build and runtime dependencies.

Run this from the root of the checkout.

```sh
sudo ./packaging/install.sh
```

The installer installs the frontend dependencies from `frontend/package-lock.json` with `npm ci` and runs `npm run build` as your regular user. It then builds and installs the Debian package. For the dashboard build, it uses Node.js 22.12 or newer and npm if available, or downloads a checksum-verified copy of Node.js 22 with npm and removes it afterward.

The installer reuses an existing matching package in `dist/` or an already built dashboard in `frontend/dist/`.

If you already have an architecture-matched `.deb`, you can install it directly with `apt`. The package includes the built dashboard.

```sh
sudo apt install ./pistream_0.1.0_arm64.deb
# On an AMD64 device, install pistream_0.1.0_amd64.deb instead.
```

The services are enabled at installation. Open `http://DEVICE_IP:8080/`. Read the one-time setup code on the device:

```sh
sudo cat /var/lib/pistream/setup-code
```

The dashboard walks through administrator setup, operating mode, hardware, network, source or server selection, stream quality, and testing. Tailscale is optional. Approve its installation and enrollment from the Network page when you are ready.

## Build a package on your Mac

Install Node.js 22.12 or newer with npm, Python 3 with pip, and `dpkg` (`brew install dpkg`). From the root of the checkout, run:

```sh
./build.sh
```

The script installs the frontend dependencies, builds the dashboard, and writes `dist/pistream_0.1.0_arm64.deb`. Copy that file to your 64-bit Raspberry Pi and install it with `apt` as shown above. The build script defaults to ARM64 on macOS and to the native Debian architecture on Linux. Set `PISTREAM_ARCH=amd64` to target an AMD64 device.

## Develop and verify

On supported Linux, including an Ubuntu VM without HDMI hardware:

```sh
./scripts/install-test-dependencies.sh
npm --prefix frontend install
npm --prefix frontend run build
make dev
```

Open `http://127.0.0.1:8080/` and use `cat .pistream/setup-code` for local development. Run `make frontend` in a second terminal to use Vite at `http://127.0.0.1:5173/`. For a headless test receiver, set `PISTREAM_DEMO=1`, select **Test output (no display)**, and use the synthetic sender described in the troubleshooting guide.

```sh
make test
npm --prefix frontend exec -- playwright install chromium
PISTREAM_PYTHON="$PWD/.venv/bin/python" npm --prefix frontend run test:e2e
./packaging/build-deb.sh
```

Python requirements are pinned in `backend/requirements.txt` and the dashboard versions are pinned in `frontend/package.json`. Native PyGObject and GStreamer come from the target OS. Installed packages use bundled Python wheels for Python 3.11–3.13 and serve a bundled Vite build.

## Operate and remove

```sh
systemctl status pistream.service
sudo journalctl -u pistream.service -f
sudo systemctl restart pistream.service
sudo ./packaging/uninstall.sh
```

Removing the package retains the database and configuration. Use `sudo ./packaging/uninstall.sh --purge` only to erase PiStream data as well. Tailscale is managed separately by its own native package and service.

## Documentation

- [Architecture and implementation phases](docs/implementation.md)
- [Installation and user guide](docs/user-guide.md)
- [API reference](docs/api.md)
- [Hardware and hands-on validation](docs/hardware.md)
- [Security and Tailscale access](docs/security.md)
- [Troubleshooting and synthetic SRT loopback](docs/troubleshooting.md)
- [Release status and roadmap](docs/release-status.md)

PiStream source uses the MIT license. GStreamer, codecs, Tailscale, fonts provided by the operating system, and other third-party dependencies retain their own terms.
