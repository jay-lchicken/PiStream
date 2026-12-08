"""Tailscale CLI adapter with bounded, asynchronous administrative jobs."""
from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import time

from .system import TAIL, command
from ipaddress import ip_address


def tail_addresses(values):
    for value in values or []:
        try:
            if ip_address(value) in TAIL:
                yield value
        except ValueError:
            continue


def parse_status(payload):
    local = payload.get("Self") or {}
    peers = []
    for key, peer in (payload.get("Peer") or {}).items():
        ip = next(tail_addresses(peer.get("TailscaleIPs")), None)
        if ip:
            peers.append({"id": key, "name": peer.get("HostName"), "hostname": (peer.get("DNSName") or "").rstrip("."),
                          "address": ip, "online": bool(peer.get("Online")), "active": bool(peer.get("Active")),
                          "connection": "direct" if peer.get("CurAddr") else "relay" if peer.get("Active") and peer.get("Relay") else None})
    return {"installed": True, "service_running": payload.get("BackendState") != "NoState",
            "state": payload.get("BackendState", "Unknown"), "ip": next(tail_addresses(local.get("TailscaleIPs")), None),
            "hostname": (local.get("DNSName") or "").rstrip("."), "tailnet": (payload.get("CurrentTailnet") or {}).get("Name"),
            "peers": sorted(peers, key=lambda item: (not item["online"], item["hostname"]))}


class Tailscale:
    def __init__(self, journal):
        self.journal = journal
        self.socket = os.environ.get("PISTREAM_TAILSCALE_SOCKET", "/run/pistream-tailscale.sock")
        self.job = None
        self.progress = {"state": "idle", "message": None, "auth_url": None}
        self.cached = None
        self.cached_at = 0
        self.lock = asyncio.Lock()

    async def status(self, *, fresh=False):
        async with self.lock:
            if fresh or not self.cached or time.monotonic() - self.cached_at > 4:
                self.cached = await self.read_status()
                self.cached_at = time.monotonic()
        return {**self.cached, "job": self.progress.copy()}

    @staticmethod
    async def read_status():
        if not shutil.which("tailscale"):
            return {"installed": False, "service_running": False, "state": "Unavailable", "peers": [],
                    "ip": None, "hostname": "", "tailnet": None}
        try:
            _, result = await command("tailscale", "status", "--json", timeout=3)
            return parse_status(json.loads(result))
        except (OSError, TimeoutError, ValueError):
            return {"installed": True, "service_running": False, "state": "Service unavailable", "peers": [],
                    "ip": None, "hostname": "", "tailnet": None}

    async def peers(self):
        status = await self.status()
        return {peer["address"] for peer in status["peers"] if peer["online"]}

    async def launch(self, action, *, key="", hostname=""):
        if self.job and not self.job.done():
            raise RuntimeError("A Tailscale operation is already in progress.")
        if not os.path.exists(self.socket):
            raise ValueError("Tailscale management requires the installed Linux service and privileged helper.")
        self.progress = {"state": "running", "message": f"Tailscale {action} in progress.", "auth_url": None}
        self.job = asyncio.create_task(self.run(action, key, hostname))
        return self.progress.copy()

    async def run(self, action, key, hostname):
        writer = None
        try:
            async with asyncio.timeout(640):
                reader, writer = await asyncio.open_unix_connection(self.socket, limit=8192)
                writer.write((json.dumps({"action": action, "key": key, "hostname": hostname}) + "\n").encode())
                await writer.drain()
                success = False
                while line := await reader.readline():
                    message = json.loads(line)
                    if message.get("auth_url"):
                        url = message["auth_url"]
                        if re.fullmatch(r"https://login\.tailscale\.com/[A-Za-z0-9/_?&=%#.-]+", url):
                            self.progress.update(state="authentication", message="Open the sign-in link to approve this device.",
                                                 auth_url=url)
                    if message.get("progress"):
                        self.progress["message"] = message["progress"]
                    if message.get("error"):
                        raise RuntimeError(message["error"])
                    if message.get("complete"):
                        success = True
                if not success:
                    raise RuntimeError(f"Tailscale {action} stopped before completion.")
            self.progress.update(state="complete", message=f"Tailscale {action} completed.", auth_url=None)
            self.journal.add("info", f"Tailscale {action} completed.")
        except (OSError, TimeoutError, RuntimeError, ValueError) as error:
            message = str(error) if isinstance(error, RuntimeError) else f"Tailscale {action} could not complete."
            self.progress.update(state="error", message=message, auth_url=None)
            self.journal.add("warning", message)
        finally:
            if writer:
                writer.close()
            self.cached_at = 0

    async def diagnose(self, peer=None):
        if not shutil.which("tailscale"):
            raise ValueError("Tailscale is unavailable.")
        if peer:
            if peer not in await self.peers():
                raise ValueError("Select an online Tailscale peer.")
            args = ("ping", "--c=1", "--timeout=5s", "--until-direct=false", peer)
        else:
            args = ("netcheck",)
        try:
            code, output = await command("tailscale", *args, timeout=15)
        except (OSError, TimeoutError) as exc:
            raise ValueError("Tailscale diagnostics timed out.") from exc
        return {"ok": code == 0, "output": output[:6000]}

    async def close(self):
        if self.job and not self.job.done():
            self.job.cancel()
            await asyncio.gather(self.job, return_exceptions=True)
