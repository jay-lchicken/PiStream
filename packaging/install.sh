#!/bin/sh
set -eu

build_frontend() (
    run_as=${SUDO_USER:-root}
    if [ "$run_as" = root ]; then
        echo "Run sudo ./packaging/install.sh from a regular user account to build the dashboard." >&2
        exit 1
    fi

    node_bin=
    if ! sudo -H -u "$run_as" -- node -e '
        const [major, minor] = process.versions.node.split(".").map(Number);
        process.exit(major > 22 || (major === 22 && minor >= 12) ? 0 : 1);
    ' >/dev/null 2>&1 || ! sudo -H -u "$run_as" -- npm --version >/dev/null 2>&1; then
        node_version=22.23.5
        # SHA-256 checksums from https://nodejs.org/en/blog/release/v22.23.5
        case "$arch" in
            amd64) node_arch=x64; node_sha256=cdeb8670a0c81f51b4dc4ac61919f9b1ad917b304bf8221eb939570663d240f8 ;;
            arm64) node_arch=arm64; node_sha256=2babb9eb5264860d540849f4b064a6fbdebcdc323657d9d382ce23d313fd5e09 ;;
        esac
        apt-get install -y --no-install-recommends ca-certificates curl xz-utils
        node_dir=$(mktemp -d /tmp/pistream-node.XXXXXXXXXX)
        trap 'rm -rf -- "$node_dir"' EXIT
        node_release="node-v${node_version}-linux-${node_arch}"
        node_archive="$node_dir/$node_release.tar.xz"
        printf 'Downloading Node.js %s with npm for the dashboard build.\n' "$node_version"
        curl --disable --fail --silent --show-error --location --proto '=https' --retry 3 \
            --output "$node_archive" "https://nodejs.org/dist/v${node_version}/$node_release.tar.xz"
        if ! printf '%s  %s\n' "$node_sha256" "$node_archive" | sha256sum --check --status; then
            echo "Node.js download failed checksum verification." >&2
            exit 1
        fi
        tar -xJf "$node_archive" -C "$node_dir" --no-same-owner
        chmod 0755 "$node_dir"
        node_bin="$node_dir/$node_release/bin"
    fi

    sudo -H -u "$run_as" -- sh -c '
        export PATH="${2:+$2:}$PATH"
        cd "$1" && npm ci --include=dev --include=optional && npm run build
    ' sh "$root/frontend" "$node_bin"
)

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
    apt-get update
    if [ ! -f "${PISTREAM_FRONTEND_DIST:-"$root/frontend/dist"}/index.html" ]; then
        build_frontend
    fi
    apt-get install -y --no-install-recommends python3-pip dpkg
    "$root/packaging/build-deb.sh"
fi
apt-get install -y "$package"
port=$(runuser -u pistream -- env PYTHONPATH=/opt/pistream/backend /opt/pistream/venv/bin/python -c 'from pistream.store import Store; print(Store("/var/lib/pistream").config().dashboard_port)')
ip=$(hostname -I | awk '{print $1}')
printf 'Dashboard: http://%s:%s\n' "${ip:-127.0.0.1}" "$port"
printf 'First-time setup code: sudo cat /var/lib/pistream/setup-code\n'
