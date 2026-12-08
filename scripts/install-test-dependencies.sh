#!/bin/sh
set -eu
sudo apt-get update
sudo apt-get install -y python3-venv python3-gi python3-gst-1.0 gir1.2-gstreamer-1.0 gir1.2-gtk-3.0 \
    gstreamer1.0-tools gstreamer1.0-plugins-base gstreamer1.0-plugins-good \
    gstreamer1.0-plugins-bad gstreamer1.0-plugins-ugly gstreamer1.0-libav \
    gstreamer1.0-alsa gstreamer1.0-gtk3 v4l-utils alsa-utils
/usr/bin/python3 -m venv --system-site-packages .venv
.venv/bin/python -m pip install -r backend/requirements-test.txt
