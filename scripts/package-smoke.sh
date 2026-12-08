#!/bin/sh
set -eu
package=$1
dpkg-deb --contents "$package" | awk '{print $NF}' | awk '
    /\/opt\/pistream\/frontend\/index.html$/ { html=1 }
    /\/usr\/lib\/systemd\/system\/pistream.service$/ { service=1 }
    /\/opt\/pistream\/wheels\/313\/.+\.whl$/ { wheels=1 }
    END {exit !(html && service && wheels)}
'
sudo apt-get install -y "$package"
trap 'sudo dpkg --purge pistream' EXIT
sudo systemctl is-active --quiet pistream.service pistream-tailscale.socket
for attempt in 1 2 3 4 5 6 7 8 9 10; do
    if curl -fsS http://127.0.0.1:8080/api/v1/health; then break; fi
    sleep 2
done
curl -fsS http://127.0.0.1:8080/api/v1/health
sudo ls -l /var/lib/pistream/setup-code
test "$(sudo systemctl show -p User --value pistream.service)" = pistream
sudo systemctl restart pistream.service
sudo apt-get remove -y pistream
sudo test -f /var/lib/pistream/pistream.sqlite3
