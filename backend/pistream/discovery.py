"""PiStream service advertising and bounded lookups of LAN services and tailnet peers."""
from __future__ import annotations

import asyncio
from ipaddress import ip_address
import json
import re
import socket
import time
import uuid

from zeroconf import IPVersion, ServiceInfo, ServiceStateChange
from zeroconf.asyncio import AsyncServiceBrowser, AsyncServiceInfo, AsyncZeroconf

from . import VERSION
from .system import directly_connected, interfaces

SERVICE = "_pistream._tcp.local."
PATH = "/api/v1/device/info"


async def fetch(address, port):
    """Pin the destination, skip proxies and redirects, and bound the whole response."""
    writer = None
    try:
        async with asyncio.timeout(1.5):
            reader, writer = await asyncio.open_connection(address, port, family=socket.AF_INET, limit=8192)
            writer.write(f"GET {PATH} HTTP/1.1\r\nHost: {address}:{port}\r\nConnection: close\r\n\r\n".encode())
            await writer.drain()
            header = (await reader.readuntil(b"\r\n\r\n")).decode("latin-1")
            lines = header.split("\r\n")
            if lines[0].split()[1] != "200":
                return None
            headers = dict(line.split(":", 1) for line in lines[1:] if ":" in line)
            length = int(next((value for key, value in headers.items() if key.lower() == "content-length"), 0))
            if not 0 < length <= 4096:
                return None
            payload = json.loads(await reader.readexactly(length))
            if not isinstance(payload, dict) or payload.get("product") != "PiStream":
                return None
            identity = str(uuid.UUID(payload["id"]))
            if payload["role"] not in ("server", "client") or not isinstance(payload["name"], str):
                return None
            binding = payload.get("stream_address")
            stream_port = payload.get("stream_port")
            stream_port = stream_port if type(stream_port) is int and 1024 <= stream_port <= 65535 else None
            dns = payload.get("hostname")
            return {"id": identity, "name": payload["name"][:48], "role": payload["role"], "online": True,
                    "address": address, "dashboard_port": port, "stream_port": stream_port,
                    "available": bool(payload.get("available") and binding == address and stream_port),
                    "hostname": dns[:253] if isinstance(dns, str) else ""}
    except (OSError, ValueError, LookupError, TimeoutError, TypeError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
        return None
    finally:
        if writer:
            writer.close()


class Discovery:
    def __init__(self, store, tailscale, port, journal):
        self.store = store
        self.tailscale = tailscale
        self.port = port
        self.journal = journal
        self.zc = None
        self.browser = None
        self.service = None
        self.local = {}
        self.results = {}
        self.task = None
        self.last_scan = 0
        self.interface_signature = None
        self.advertisement_signature = None
        with self.store.db() as db:
            row = db.execute("SELECT body FROM discovery WHERE scope='servers'").fetchone()
        if row:
            self.results = {key: {**item, "online": False, "available": False} for key, item in json.loads(row[0]).items()}

    def info(self, stream):
        config = self.store.config()
        binding = stream.binding or {}
        addresses = interfaces()
        return {"product": "PiStream", "version": VERSION, "id": self.store.identity()["uuid"],
                "name": config.name, "hostname": socket.gethostname(), "role": config.role, "online": True,
                "local_ip": next((item["address"] for item in addresses if item["scope"] == "lan"), None),
                "tailscale_ip": next((item["address"] for item in addresses if item["scope"] == "tailnet"), None),
                "available": config.role == "server" and stream.state == "STREAMING",
                "stream_address": binding.get("address"), "stream_port": stream.status()["srt_port"]}

    async def advertise(self):
        addresses = tuple(sorted({item["address"] for item in interfaces() if item["scope"] == "lan"}))
        if addresses != self.interface_signature:
            await self.close_mdns()
            if addresses:
                self.zc = AsyncZeroconf(interfaces=list(addresses), ip_version=IPVersion.V4Only)
                self.browser = AsyncServiceBrowser(self.zc.zeroconf, [SERVICE], handlers=[self.on_mdns])
            self.interface_signature = addresses
        if not self.zc:
            return
        identity = self.store.identity()["uuid"]
        config = self.store.config()
        signature = (config.name, config.role)
        if self.service and self.advertisement_signature == signature:
            return
        host = re.sub(r"[^A-Za-z0-9-]", "-", socket.gethostname().split(".", 1)[0]).strip("-")[:54]
        info = ServiceInfo(SERVICE, f"pistream-{identity}.{SERVICE}",
                           server=f"{host or 'pistream-' + identity[:8]}.local.",
                           addresses=[socket.inet_aton(address) for address in addresses],
                           port=self.port, properties={"name": config.name, "role": config.role, "version": VERSION})
        if self.service:
            await self.zc.async_update_service(info)
        else:
            await self.zc.async_register_service(info)
        self.service = info
        self.advertisement_signature = signature

    def on_mdns(self, zeroconf, service_type, name, state_change):
        if state_change == ServiceStateChange.Removed:
            self.local.pop(name, None)
        elif len(self.local) < 64 or name in self.local:
            self.local[name] = time.monotonic()

    async def on_lan(self, name):
        info = AsyncServiceInfo(SERVICE, name)
        if await info.async_request(self.zc.zeroconf, 900) and 1024 <= info.port <= 65535:
            for address in info.parsed_addresses(IPVersion.V4Only)[:4]:
                if directly_connected(address):
                    result = await fetch(address, info.port)
                    if result:
                        return {**result, "network": "LAN"}
        return None

    async def on_tailnet(self, address):
        # Discovery probes only the PiStream HTTP endpoint on known peer IPs.
        for port in dict.fromkeys((8080, self.port)):
            result = await fetch(address, port)
            if result:
                return {**result, "network": "Tailscale"}
        return None

    async def scan(self):
        self.last_scan = time.monotonic()
        try:
            await self.advertise()
        except (OSError, RuntimeError) as exc:
            self.journal.add("warning", f"Local discovery failed: {type(exc).__name__}.")
        peers = sorted(await self.tailscale.peers(), key=ip_address)[:48]
        slots = asyncio.Semaphore(12)

        async def lookup(method, argument):
            async with slots:
                try:
                    return await method(argument)
                except (OSError, ValueError, TimeoutError):
                    return None

        jobs = [lookup(self.on_tailnet, address) for address in peers]
        if self.zc:
            jobs += [lookup(self.on_lan, name) for name in list(self.local)]
        results = await asyncio.gather(*jobs)
        own = self.store.identity()["uuid"]
        old = {key: {**item, "online": False, "available": False} for key, item in self.results.items()}
        seen = {}
        for item in results:
            if not item or item["id"] == own:
                continue
            existing = seen.get(item["id"])
            if not existing or (item["available"] and not existing["available"]):
                seen[item["id"]] = item
        self.results = dict(list((seen | {key: item for key, item in old.items() if key not in seen}).items())[:128])
        with self.store.db() as db:
            db.execute("INSERT OR REPLACE INTO discovery VALUES ('servers', ?)", (json.dumps(self.results),))

    def refresh(self):
        if (not self.task or self.task.done()) and time.monotonic() - self.last_scan >= 5:
            self.task = asyncio.create_task(self.scan())

    def status(self):
        return {"scanning": bool(self.task and not self.task.done()),
                "devices": sorted(self.results.values(), key=lambda item: (not item["available"], item["name"].casefold()))}

    async def close_mdns(self):
        if self.browser:
            await self.browser.async_cancel()
        if self.zc:
            if self.service:
                await self.zc.async_unregister_service(self.service)
            await self.zc.async_close()
        self.service = self.zc = self.browser = None
        self.local.clear()

    async def close(self):
        if self.task and not self.task.done():
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
        await self.close_mdns()
