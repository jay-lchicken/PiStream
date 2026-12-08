#!/bin/sh
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
arch=${PISTREAM_ARCH:-$(dpkg --print-architecture)}
case "$arch" in
    amd64) wheel_arch=x86_64 ;;
    arm64) wheel_arch=aarch64 ;;
    *) echo "Supported package architectures are amd64 and arm64." >&2; exit 1 ;;
esac
version=$(sed -n 's/^VERSION = "\([^"]*\)"/\1/p' "$root/backend/pistream/__init__.py")
frontend=${PISTREAM_FRONTEND_DIST:-"$root/frontend/dist"}
test -f "$frontend/index.html" || { echo "Build frontend/dist or set PISTREAM_FRONTEND_DIST." >&2; exit 1; }
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
package=$work/package
install -d "$package/DEBIAN" "$package/opt/pistream/backend/pistream" "$package/opt/pistream/frontend" \
    "$package/opt/pistream/libexec" "$package/usr/lib/systemd/system" "$package/etc/pistream" \
    "$package/usr/share/doc/pistream" "$package/opt/pistream/wheels"
sed -e "s/@ARCH@/$arch/" -e "s/@VERSION@/$version/" "$root/packaging/debian/control" > "$package/DEBIAN/control"
for name in postinst prerm postrm; do install -m 0755 "$root/packaging/debian/$name" "$package/DEBIAN/$name"; done
printf '/etc/pistream/pistream.env\n' > "$package/DEBIAN/conffiles"
install -m 0644 "$root"/backend/pistream/*.py "$package/opt/pistream/backend/pistream/"
install -m 0644 "$root/backend/requirements.txt" "$package/opt/pistream/backend/requirements.txt"
cp -R "$frontend/." "$package/opt/pistream/frontend/"
install -m 0644 "$root/packaging/tailscale-helper.py" "$package/opt/pistream/libexec/tailscale-helper.py"
install -m 0644 "$root"/packaging/systemd/* "$package/usr/lib/systemd/system/"
install -m 0644 "$root/packaging/pistream.env" "$package/etc/pistream/pistream.env"
install -m 0644 "$root/LICENSE" "$package/usr/share/doc/pistream/copyright"
if [ -n "${PISTREAM_WHEELHOUSE:-}" ]; then
    cp -R "$PISTREAM_WHEELHOUSE/." "$package/opt/pistream/wheels/"
else
    for abi in 311 312 313; do
        "${PISTREAM_BUILD_PYTHON:-python3}" -m pip download --disable-pip-version-check --only-binary=:all: \
            --platform "manylinux2014_$wheel_arch" --platform "manylinux_2_17_$wheel_arch" \
            --platform "manylinux_2_28_$wheel_arch" --implementation cp --python-version "$abi" --abi "cp$abi" \
            --requirement "$root/backend/requirements.txt" --dest "$package/opt/pistream/wheels/$abi"
    done
fi
for abi in 311 312 313; do test -d "$package/opt/pistream/wheels/$abi"; done
out=${PISTREAM_PACKAGE_DIR:-"$root/dist"}
mkdir -p "$out"
dpkg-deb --root-owner-group --build "$package" "$out/pistream_${version}_${arch}.deb"
