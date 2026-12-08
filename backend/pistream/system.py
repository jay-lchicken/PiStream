"""Read-only interface, capture, display and host monitoring."""
from __future__ import annotations

import asyncio
from ipaddress import ip_address, ip_interface, ip_network
import json
import os
from pathlib import Path
import re
import shutil
import socket
import sys
import time

import psutil


LAN = tuple(ip_network(value) for value in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16"))
TAIL = ip_network("100.64.0.0/10")


async def command(*argv, timeout=5):
    process = await asyncio.create_subprocess_exec(
        *argv, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        env={**os.environ, "LC_ALL": "C"},
    )
    try:
        out, _ = await asyncio.wait_for(process.communicate(), timeout)
        return process.returncode, out.decode(errors="replace")
    except (TimeoutError, asyncio.CancelledError):
        if process.returncode is None:
            process.kill()
            await process.wait()
        raise


def interfaces():
    results = []
    states = psutil.net_if_stats()
    for name, addresses in psutil.net_if_addrs().items():
        if name in states and not states[name].isup:
            continue
        for address in addresses:
            if address.family != socket.AF_INET:
                continue
            ip = ip_address(address.address)
            scope = ("local" if ip.is_loopback else "tailnet" if name == "tailscale0" and ip in TAIL
                     else "lan" if any(ip in network for network in LAN) else None)
            if scope and not ip.is_unspecified:
                results.append({"name": name, "address": str(ip), "scope": scope, "netmask": address.netmask})
    return results


def listener(config):
    choices = interfaces()
    name = config.network
    if name == "auto":
        for scope in ("tailnet", "lan", "local"):
            address = next((item for item in choices if item["scope"] == scope), None)
            if address:
                return address
    else:
        for item in choices:
            if name in (item["name"], item["address"]):
                return item
    raise ValueError("The selected listening interface is unavailable.")


def directly_connected(address):
    ip = ip_address(address)
    if ip.is_link_local:
        return False
    for nic in interfaces():
        if nic["scope"] == "lan" and nic["netmask"] and any(ip in network for network in LAN):
            if ip in ip_interface(f"{nic['address']}/{nic['netmask']}").network:
                return True
    return False


async def resolve_server(host, peer_addresses):
    if not host:
        raise ValueError("Enter a server address or select a discovered server.")
    try:
        results = await asyncio.wait_for(asyncio.get_running_loop().getaddrinfo(
            host, None, family=socket.AF_INET, type=socket.SOCK_DGRAM,
        ), 5)
    except (OSError, TimeoutError) as exc:
        raise ValueError("The server hostname could not be resolved.") from exc
    for result in results:
        value = result[4][0]
        if value == "127.0.0.1" or value in peer_addresses or directly_connected(value):
            return value
    raise ValueError("Choose a directly connected LAN address or an online Tailscale peer.")


def capture_modes(report):
    formats = {"MJPG": "mjpeg", "JPEG": "mjpeg", "H264": "h264", "YUYV": "YUY2",
               "NV12": "NV12", "UYVY": "UYVY", "YU12": "I420"}
    results = []
    fmt = size = None
    for line in report.splitlines():
        if match := re.search(r"\[\d+\]: '(.{4})'", line):
            fmt = formats.get(match[1])
            size = None
        elif match := re.search(r"Size: Discrete (\d+)x(\d+)", line):
            size = (int(match[1]), int(match[2]))
        elif fmt and size and (match := re.search(r"\((\d+(?:\.\d+)?) fps\)", line)):
            fps = float(match[1])
            if fps.is_integer():
                results.append({"format": fmt, "width": size[0], "height": size[1], "fps": int(fps)})
    return results


def read(path, default=""):
    try:
        return path.read_text().strip()
    except OSError:
        return default


def usb_parent(node):
    for path in Path(os.path.realpath(node)).parents:
        if (path / "idVendor").exists() and (path / "idProduct").exists():
            return path.name
    return None


async def video_inputs():
    if not shutil.which("v4l2-ctl"):
        return []
    symlinks = {entry.resolve(): str(entry) for entry in sorted(Path("/dev/v4l/by-id").glob("*"))}

    async def inspect(node):
        try:
            code, details = await command("v4l2-ctl", "--device", str(node), "--all", "--list-formats-ext", timeout=2)
        except (OSError, TimeoutError):
            return None
        if code or not re.search(r"Video Capture(?: Multiplanar)?\s*$", details, re.MULTILINE):
            return None
        sysfs = Path("/sys/class/video4linux") / node.name
        return {"id": symlinks.get(node, str(node)), "node": str(node),
                "name": read(sysfs / "name", node.name), "usb": usb_parent(sysfs),
                "modes": capture_modes(details)}
    devices = await asyncio.gather(*(inspect(node) for node in sorted(Path("/dev").glob("video[0-9]*"))[:64]))
    return sorted((device for device in devices if device), key=lambda d: not d["usb"])


def audio_devices(kind):
    suffix = "c" if kind == "input" else "p"
    devices = []
    for entry in sorted(Path("/sys/class/sound").glob(f"pcmC*D*{suffix}")):
        match = re.fullmatch(r"pcmC(\d+)D(\d+)[cp]", entry.name)
        if not match:
            continue
        card, device = match.groups()
        card_path = entry.parent / f"card{card}"
        name = read(card_path / "id", card)
        devices.append({"id": f"plughw:CARD={name},DEV={device}", "name": name, "usb": usb_parent(entry)})
    return devices


def displays():
    results = []
    for entry in sorted(Path("/sys/class/drm").glob("card*-*")):
        if read(entry / "status") != "connected":
            continue
        card = entry.name.split("-", 1)[0]
        connector = read(entry / "connector_id")
        results.append({"id": entry.name, "name": entry.name.split("-", 1)[1], "type": "kms",
                        "connector_id": int(connector) if connector.isdecimal() else None,
                        "drm_card": f"/dev/dri/{card}", "modes": read(entry / "modes").splitlines()})
    return results


async def desktop_displays():
    if not (os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY")):
        return []
    try:
        code, result = await command(sys.executable, "-m", "pistream.desktop", timeout=3)
        return json.loads(result) if code == 0 else []
    except (OSError, TimeoutError, ValueError):
        return []


def presets_for_modes(devices, target, presets, source, capture_format="auto", encoder="auto"):
    device = next((item for item in devices if target and target in (item["id"], item["node"])), None)
    if not target and devices:
        device = devices[0]
    selected_format = "h264" if encoder == "passthrough" or capture_format == "h264" else capture_format
    def supported_format(item):
        return item["format"] == selected_format if selected_format != "auto" else True
    modes = {(item["width"], item["height"], item["fps"]) for item in (device or {}).get("modes", [])
             if supported_format(item)}
    return [{"name": name, "width": width, "height": height, "fps": fps, "video_kbps": bitrate,
             "supported": source == "test" or (device is not None and (not (device or {}).get("modes") or (width, height, fps) in modes))}
            for name, (width, height, fps, bitrate) in presets.items()]


async def capabilities():
    try:
        _, out = await command(sys.executable, "-m", "pistream.media", "--probe", timeout=7)
        return json.loads(out)
    except (OSError, TimeoutError, ValueError):
        return {"encoders": [], "decoders": [], "elements": [], "error": "Media capability probe failed."}


class Metrics:
    def __init__(self):
        self.sample = None
        self.current = {}
        self.last = 0
        psutil.cpu_percent()

    def get(self):
        now = time.monotonic()
        if now - self.last < 0.9:
            return self.current
        net = psutil.net_io_counters()
        rate = temperature = None
        if net and self.sample:
            previous, before = self.sample
            rate = max(0, net.bytes_sent + net.bytes_recv - previous) * 8 / (now - before) / 1000
        if net:
            self.sample = (net.bytes_sent + net.bytes_recv, now)
        if hasattr(psutil, "sensors_temperatures"):
            sensors = psutil.sensors_temperatures()
            for name in ("cpu_thermal", "coretemp", "k10temp", "cpu-thermal"):
                if sensors.get(name):
                    temperature = sensors[name][0].current
                    break
        self.last = now
        self.current = {"cpu_percent": psutil.cpu_percent(), "memory_percent": psutil.virtual_memory().percent,
                        "temperature_c": temperature, "throughput_kbps": round(rate, 1) if rate is not None else None,
                        "uptime_seconds": int(time.time() - psutil.boot_time())}
        return self.current
