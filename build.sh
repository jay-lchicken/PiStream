#!/bin/sh
set -eu

root=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)

if [ "$(uname -s)" = Darwin ]; then
    export PISTREAM_ARCH=${PISTREAM_ARCH:-arm64}
fi

command -v dpkg-deb >/dev/null 2>&1 || {
    echo "Install dpkg to build the Debian package. On macOS, run brew install dpkg." >&2
    exit 1
}

(
    cd "$root/frontend"
    npm ci --include=dev --include=optional
    npm run build
)
exec "$root/packaging/build-deb.sh"
