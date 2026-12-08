#!/bin/sh
set -eu

root=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)

build_frontend() (
    cd "$root/frontend"
    npm ci --include=dev --include=optional
    npm run build
)

mode=${1:-}
case "$mode" in
    --frontend-only) build_frontend; exit ;;
    --package-only|'') ;;
    *) echo "Usage: $0 [--frontend-only | --package-only]" >&2; exit 1 ;;
esac

if [ "$(uname -s)" = Darwin ]; then
    export PISTREAM_ARCH=${PISTREAM_ARCH:-arm64}
fi

command -v dpkg-deb >/dev/null 2>&1 || {
    echo "Install dpkg to build the Debian package. On macOS, run brew install dpkg." >&2
    exit 1
}

if [ "$mode" != --package-only ]; then
    build_frontend
fi
exec "$root/packaging/build-deb.sh"
