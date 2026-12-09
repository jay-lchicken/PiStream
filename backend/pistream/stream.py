"""Asynchronous media supervisor. Only the worker imports GStreamer."""
from __future__ import annotations

import asyncio
from collections import deque
from datetime import datetime, timezone
import json
import logging
import os
import sys
import time

from . import system

LOG = logging.getLogger("pistream")


class Journal:
    def __init__(self):
        self.entries = deque(maxlen=180)

    def add(self, level, message):
        item = {"time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "level": level, "message": message}
        self.entries.append(item)
        LOG.log(logging.WARNING if level in {"error", "warning"} else logging.INFO, json.dumps(item))


class Stream:
    def __init__(self, journal, peers, *, demo=False):
        self.journal = journal
        self.peers = peers
        self.demo = demo
        self.task = None
        self.process = None
        self.config = None
        self.state = "IDLE"
        self.error = None
        self.codec = None
        self.binding = None
        self.stats = {}
        self.preview = None
        self.lock = asyncio.Lock()

    def status(self):
        return {"state": self.state, "error": self.error, "codec": self.codec,
                "binding": self.binding, "role": self.config.role if self.config else None,
                "srt_port": self.config.srt_port if self.config and self.config.role == "server" else None}

    def latest_preview(self):
        if self.state == "STREAMING" and self.preview is not None:
            sampled, jpeg = self.preview
            if time.monotonic() - sampled < 2:
                return jpeg
        return None

    async def start(self, config):
        async with self.lock:
            if self.task and not self.task.done():
                raise RuntimeError("Stop the current stream before starting another.")
            if config.role == "client" and not config.remote_host:
                raise ValueError("Select a server or enter its address.")
            if config.render == "fake" and not self.demo:
                raise ValueError("Headless test output requires PISTREAM_DEMO=1.")
            self.config = config
            self.stats = {}
            self.preview = None
            self.codec = self.error = self.binding = None
            self.state = "STARTING" if config.role == "server" else "CONNECTING"
            self.task = asyncio.create_task(self.run())
            self.journal.add("info", f"Started {config.role} media supervisor.")

    async def stop(self):
        async with self.lock:
            if self.task and not self.task.done():
                self.state = "STOPPING"
                self.task.cancel()
                try:
                    await self.task
                except asyncio.CancelledError:
                    pass
            self.task = self.config = None
            self.state = "IDLE"
            self.stats = {}
            self.preview = None
            self.codec = self.error = self.binding = None

    async def set_volume(self, volume, muted):
        if not self.config or self.config.role != "client":
            return
        self.config = self.config.model_copy(update={"volume": volume, "muted": muted})
        if self.process and self.process.stdin and not self.process.stdin.is_closing():
            try:
                self.process.stdin.write((json.dumps({"volume": volume, "muted": muted}) + "\n").encode())
                await self.process.stdin.drain()
            except (BrokenPipeError, ConnectionResetError):
                pass

    async def output(self, config):
        render = config.render
        if render == "auto":
            render = "desktop" if os.getenv("DISPLAY") or os.getenv("WAYLAND_DISPLAY") else "kms"
        if render in {"browser", "fake"}:
            return {"render": render}
        choices = await system.desktop_displays() if render == "desktop" else system.displays()
        if config.render == "auto" and config.display == "auto" and not choices:
            return {"render": "browser"}
        selected = next((item for item in choices if item["id"] == config.display), None)
        if config.display != "auto" and not selected:
            raise ValueError("The selected display is unavailable.")
        if render == "kms" and not choices:
            raise ValueError("A connected DRM/KMS display was not detected. Connect a display or select Browser preview.")
        return {"render": render, **(selected or {})}

    async def worker_config(self, config):
        args = config.model_dump()
        if config.role == "client":
            args.update(await self.output(config))
            args["target_ip"] = await system.resolve_server(config.remote_host, await self.peers())
            return args
        self.binding = system.listener(config)
        if config.network == "auto" and self.binding["scope"] == "local" and not self.demo:
            raise ValueError("Waiting for a LAN or Tailscale IPv4 address.")
        args["listen_ip"] = self.binding["address"]
        if config.source == "test":
            args["capture_format"] = "auto"
            return args
        devices = await system.video_inputs()
        device = next((d for d in devices if config.video_device in (d["id"], d["node"])), None)
        if not config.video_device and devices:
            device = devices[0]
        if not device:
            raise ValueError("Attach the selected HDMI capture device or choose the test pattern.")
        args["video_device"] = device["id"]
        modes = [mode["format"] for mode in device["modes"] if
                 (mode["width"], mode["height"], mode["fps"]) == (config.width, config.height, config.fps)]
        requested = "h264" if config.encoder == "passthrough" else config.capture_format
        if requested == "auto":
            requested = next((name for name in ("YUY2", "NV12", "UYVY", "I420", "mjpeg", "h264") if name in modes), "auto")
        if device["modes"] and (not modes or requested not in modes):
            raise ValueError("The capture device does not advertise this format, resolution and frame rate.")
        args["capture_format"] = requested
        if requested == "h264":
            args["encoder"] = "passthrough"
        if config.audio_enabled:
            audio = system.audio_devices("input")
            if config.audio_input == "auto":
                matched = next((item for item in audio if device["usb"] and item["usb"] == device["usb"]), None)
                if not matched:
                    raise ValueError("No matching HDMI audio device was found. Select an ALSA input or disable audio.")
                args["audio_input"] = matched["id"]
        return args

    async def open_worker(self, config):
        process = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "pistream.media",
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            limit=256 * 1024,  # Allow a base64-encoded preview frame on one line.
            env={**os.environ, "GST_DEBUG": "0"},
        )
        try:
            process.stdin.write((json.dumps(config) + "\n").encode())
            await process.stdin.drain()
        except BaseException:
            await self.close_worker(process)
            raise
        return process

    @staticmethod
    async def close_worker(process):
        if not process or process.returncode is not None:
            return
        try:
            process.terminate()
        except ProcessLookupError:
            return
        try:
            await asyncio.wait_for(process.wait(), timeout=3)
        except TimeoutError:
            if process.returncode is None:
                process.kill()
            await process.wait()

    async def retry(self, seconds, ready, config):
        if config.role != "client" or config.idle_screen == "off" or config.render in {"browser", "fake"}:
            await asyncio.sleep(seconds)
            return
        idle = None
        try:
            output = await self.output(config)
            if output["render"] != "browser":
                idle = await self.open_worker({**config.model_dump(), **output, "role": "idle"})
        except (OSError, ValueError):
            pass
        try:
            await asyncio.sleep(min(seconds, config.retry_seconds) if ready else seconds)
        finally:
            await self.close_worker(idle)

    async def run(self):
        failures = 0
        while self.config:
            config = self.config
            fatal = False
            ready = 0
            try:
                args = await self.worker_config(config)
                self.process = await self.open_worker(args)
                while line := await asyncio.wait_for(self.process.stdout.readline(), 50):
                    event = json.loads(line)
                    kind = event.pop("event")
                    if kind == "ready":
                        ready = time.monotonic()
                        self.state = "STREAMING"
                        self.codec = event["codec"]
                        self.error = None
                        self.journal.add("info", f"Media is active using {self.codec}.")
                    elif kind == "stats" and self.state == "STREAMING":
                        if config.role == "server" and self.binding["address"] not in {
                            item["address"] for item in system.interfaces()
                        }:
                            raise RuntimeError("The streaming interface address changed. Rebinding.")
                        self.stats = event
                    elif kind == "preview" and self.state == "STREAMING":
                        self.preview = (time.monotonic(), event["jpeg"])
                    elif kind == "warning":
                        self.journal.add("warning", event["message"])
                    elif kind == "error":
                        fatal = event.get("fatal", False)
                        raise RuntimeError(event["message"])
                raise RuntimeError("The GStreamer worker exited.")
            except (OSError, ValueError, RuntimeError, TimeoutError) as exc:
                self.error = str(exc) or "The GStreamer worker stopped responding."
                self.journal.add("error", self.error)
            finally:
                self.preview = None
                await self.close_worker(self.process)
                self.process = None
            self.stats = {}
            self.codec = None
            if fatal or not config.reconnect:
                self.state = "ERROR"
                return
            self.state = ("RECONNECTING" if ready else
                          "WAITING_FOR_INPUT" if config.role == "server" else "WAITING_FOR_SERVER")
            failures = 0 if ready and time.monotonic() - ready > 15 else min(7, failures + 1)
            await self.retry(min(60, config.retry_seconds * 2 ** max(0, failures - 1)), ready, config)
