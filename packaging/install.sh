#!/bin/sh
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
[ "$(id -u)" -eq 0 ] || { echo "Run with sudo." >&2; exit 1; }
[ "$(uname -s)" = Linux ] && [ -r /etc/os-release ] || { echo "Install PiStream on supported Linux." >&2; exit 1; }
. /etc/os-release
case "${ID:-}:${VERSION_CODENAME:-}" in
    debian:bookworm|debian:trixie|raspbian:bookworm|raspbian:trixie|ubuntu:noble) ;;
    *) echo "Install on Debian 12/13, Raspberry Pi OS Bookworm/Trixie 64-bit, or Ubuntu 24.04." >&2; exit 1 ;;
esac
arch=$(dpkg --print-architecture)
case "$arch" in amd64|arm64) ;; *) echo "Use AMD64 or ARM64 Linux." >&2; exit 1 ;; esac
version=$(sed -n 's/^VERSION = "\([^"]*\)"/\1/p' "$root/backend/pistream/__init__.py")
package="$root/dist/pistream_${version}_${arch}.deb"
if [ ! -f "$package" ]; then
    if [ ! -f "${PISTREAM_FRONTEND_DIST:-"$root/frontend/dist"}/index.html" ]; then
        run_as=${SUDO_USER:-root}
        if [ "$run_as" = root ]; then
            echo "Build frontend/dist as your regular user with npm install && npm run build inside frontend/." >&2
            exit 1
        fi
        sudo -u "$run_as" -- sh -c 'cd "$1" && npm install && npm run build' sh "$root/frontend"
    fi
    apt-get update
    apt-get install -y --no-install-recommends python3-pip dpkg
    "$root/packaging/build-deb.sh"
fi
apt-get install -y "$package"
port=$(runuser -u pistream -- env PYTHONPATH=/opt/pistream/backend /opt/pistream/venv/bin/python -c 'from pistream.store import Store; print(Store("/var/lib/pistream").config().dashboard_port)')
ip=$(hostname -I | awk '{print $1}')
printf 'Dashboard: http://%s:%s\n' "${ip:-127.0.0.1}" "$port"
printf 'First-time setup code: sudo cat /var/lib/pistream/setup-code\n'
