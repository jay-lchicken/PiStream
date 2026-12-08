"""FastAPI control plane and integrated React hosting."""
from __future__ import annotations

import asyncio
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from ipaddress import ip_address
import os
from pathlib import Path
import time
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import Field, ValidationError

from . import VERSION, system
from .config import InputModel, PRESETS, Settings
from .discovery import Discovery
from .store import SESSION_AGE, Store
from .stream import Journal, Stream
from .tailscale import Tailscale

API = "/api/v1"
COOKIE = "pistream_session"
USERNAME = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_.-]{1,40}$")]
PASSWORD = Annotated[str, Field(min_length=12, max_length=128)]


class Credentials(InputModel):
    username: USERNAME
    password: Annotated[str, Field(min_length=1, max_length=128)]


class Bootstrap(InputModel):
    name: str = Field("PiStream", min_length=1, max_length=48)
    username: USERNAME
    password: PASSWORD
    code: Annotated[str, Field(min_length=1, max_length=64)]


class PasswordChange(InputModel):
    current: Annotated[str, Field(min_length=1, max_length=128)]
    password: PASSWORD


class Confirmation(InputModel):
    confirm: Literal[True]


class TailAction(Confirmation):
    key: str = Field("", pattern=r"^(?:tskey-auth-[A-Za-z0-9-]{8,180})?$")
    hostname: str = Field("", pattern=r"^(?:[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)?$")


class Reset(InputModel):
    confirm: Literal["RESET"]


class Connect(InputModel):
    host: str | None = Field(None, max_length=254)
    port: int | None = Field(None, ge=1024, le=65535)


def error(message, status):
    return JSONResponse({"error": message}, status_code=status)


def same_origin(headers, *, required=False):
    origin = headers.get("origin")
    if not origin:
        return not required
    try:
        url = urlsplit(origin)
        return url.scheme in ("http", "https") and url.netloc.lower() == headers.get("host", "").lower()
    except ValueError:
        return False


class Guard:
    """Limit API writes and require an explicit same-origin application header."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path = scope.get("path", "")
        api = path.startswith("/api/")
        if api and scope["method"] not in {"GET", "HEAD", "OPTIONS"}:
            headers = {key.decode("latin-1"): value.decode("latin-1") for key, value in scope["headers"]}
            if headers.get("x-pistream") != "1" or not same_origin(headers):
                await error("This operation requires a same-origin PiStream request.", 403)(scope, receive, send)
                return
            body = bytearray()
            while True:
                message = await receive()
                if message["type"] == "http.disconnect":
                    return
                body.extend(message.get("body", b""))
                if len(body) > 32768:
                    await error("The request exceeds 32 KiB.", 413)(scope, receive, send)
                    return
                if not message.get("more_body"):
                    break

            async def receive_body():
                nonlocal body
                if body is not None:
                    content, body = bytes(body), None
                    return {"type": "http.request", "body": content, "more_body": False}
                return await receive()
            guarded_receive = receive_body
        else:
            guarded_receive = receive

        async def headers_send(message):
            if message["type"] == "http.response.start":
                message["headers"] = list(message["headers"]) + [
                    (b"x-content-type-options", b"nosniff"), (b"x-frame-options", b"DENY"),
                    (b"referrer-policy", b"no-referrer"),
                    (b"content-security-policy", b"default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self' ws: wss:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
                ]
                if api:
                    message["headers"].append((b"cache-control", b"no-store"))
            await send(message)
        await self.app(scope, guarded_receive, headers_send)


class Attempts:
    def __init__(self):
        self.recent = defaultdict(deque)
        self.global_recent = deque()
        self.limit = asyncio.Semaphore(2)

    def consume(self, host):
        now = time.monotonic()
        for key, queue in list(self.recent.items()):
            while queue and queue[0] < now - 60:
                queue.popleft()
            if not queue:
                del self.recent[key]
        while self.global_recent and self.global_recent[0] < now - 60:
            self.global_recent.popleft()
        if len(self.global_recent) >= 30 or len(self.recent.get(host, ())) >= 8:
            raise HTTPException(429, "Too many attempts. Try again in one minute.")
        self.recent[host].append(now)
        self.global_recent.append(now)


def create_app(*, data_dir=None, static_dir=None, active_port=None, demo=None):
    data_dir = data_dir or os.getenv("PISTREAM_DATA", ".pistream")
    active_port = active_port or int(os.getenv("PISTREAM_PORT", "8080"))
    demo = os.getenv("PISTREAM_DEMO") == "1" if demo is None else demo
    store = Store(data_dir)
    journal = Journal()
    tail = Tailscale(journal)
    stream = Stream(journal, tail.peers, demo=demo)
    discovery = Discovery(store, tail, active_port, journal)
    metrics = system.Metrics()
    attempts = Attempts()

    @asynccontextmanager
    async def lifespan(_app):
        async def refresh():
            while True:
                discovery.refresh()
                await asyncio.sleep(45)
        network_job = asyncio.create_task(refresh())
        config = store.config()
        if config.setup_done and config.resume and (config.role == "server" or config.remote_host):
            try:
                await stream.start(config)
            except (ValueError, RuntimeError) as exc:
                journal.add("warning", str(exc))
        try:
            yield
        finally:
            network_job.cancel()
            await asyncio.gather(network_job, return_exceptions=True)
            await stream.stop()
            await discovery.close()
            await tail.close()

    app = FastAPI(title="PiStream", version=VERSION, docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.add_middleware(Guard)

    @app.exception_handler(HTTPException)
    async def http_error(_request, exc):
        return error(exc.detail, exc.status_code)

    @app.exception_handler(RequestValidationError)
    @app.exception_handler(ValidationError)
    async def validation_error(_request, exc):
        details = [{"field": ".".join(map(str, item["loc"])), "message": item["msg"]} for item in exc.errors()]
        return JSONResponse({"error": "Check the submitted settings.", "fields": details}, status_code=422)

    @app.exception_handler(ValueError)
    async def invalid(_request, exc):
        return error(str(exc), 400)

    @app.exception_handler(RuntimeError)
    async def conflict(_request, exc):
        return error(str(exc), 409)

    def auth(request: Request):
        token = request.cookies.get(COOKIE)
        if not store.session_valid(token):
            raise HTTPException(401, "Sign in to PiStream.")
        return token

    def respond_session(request, response):
        token = store.create_session()
        response.set_cookie(COOKIE, token, httponly=True, samesite="strict", max_age=SESSION_AGE,
                            secure=request.url.scheme == "https", path="/")
        return {"authenticated": True}

    def consume(request):
        attempts.consume(request.client.host if request.client else "unknown")

    @app.get(f"{API}/health")
    async def health():
        return {"status": "ok"}

    @app.get(f"{API}/session")
    async def session(request: Request):
        valid = store.session_valid(request.cookies.get(COOKIE))
        identity = store.identity()
        return {"authenticated": valid, "needs_admin": not identity["username"],
                "username": identity["username"] if valid else None}

    @app.post(f"{API}/session/bootstrap")
    async def bootstrap(body: Bootstrap, request: Request, response: Response):
        consume(request)
        device_name = Settings(name=body.name).name
        async with attempts.limit:
            valid = await asyncio.to_thread(store.bootstrap, body.code, body.username, body.password)
        if not valid:
            raise HTTPException(403, "The setup code is invalid or has already been used.")
        store.update_config({"name": device_name, "setup_step": 1})
        return respond_session(request, response)

    @app.post(f"{API}/session/login")
    async def login(body: Credentials, request: Request, response: Response):
        consume(request)
        async with attempts.limit:
            valid = await asyncio.to_thread(store.verify, body.username, body.password)
        if not valid:
            raise HTTPException(401, "Incorrect username or password.")
        return respond_session(request, response)

    @app.post(f"{API}/session/logout")
    async def logout(response: Response, token=Depends(auth)):
        store.revoke(token)
        response.delete_cookie(COOKIE, path="/")
        return {"authenticated": False}

    @app.post(f"{API}/session/password")
    async def password(body: PasswordChange, request: Request, response: Response, _=Depends(auth)):
        consume(request)
        async with attempts.limit:
            if not await asyncio.to_thread(store.verify, store.identity()["username"], body.current):
                raise HTTPException(403, "Incorrect current password.")
            await asyncio.to_thread(store.change_password, body.password)
        return respond_session(request, response)

    @app.get(f"{API}/device/info")
    async def info(request: Request):
        host = request.client.host if request.client else ""
        try:
            address = ip_address(host)
        except ValueError:
            raise HTTPException(403, "Device discovery is restricted to local and tailnet connections.") from None
        if not (address.is_loopback or system.directly_connected(host) or host in await tail.peers()):
            raise HTTPException(403, "Device discovery is restricted to local and tailnet connections.")
        return discovery.info(stream)

    def snapshot():
        config = store.config()
        data = stream.status()
        return {"device": config.name, "role": config.role, "version": VERSION, "port": active_port, "demo": demo,
                "stream": data, "stats": stream.stats, "metrics": metrics.get(),
                "tailscale": (tail.cached or {}).get("state"), "tail_job": tail.progress.copy(),
                "warnings": [entry for entry in journal.entries if entry["level"] != "info"][-5:]}

    @app.get(f"{API}/status", dependencies=[Depends(auth)])
    async def status():
        await tail.status()
        return snapshot()

    @app.get(f"{API}/openapi.json", dependencies=[Depends(auth)])
    async def openapi():
        return app.openapi()

    @app.get(f"{API}/devices/inputs", dependencies=[Depends(auth)])
    async def inputs():
        config = store.config()
        videos = await system.video_inputs()
        return {"video": videos, "audio": system.audio_devices("input"), "synthetic": True,
                "presets": system.presets_for_modes(videos, config.video_device, PRESETS, config.source,
                                                    config.capture_format, config.encoder)}

    @app.get(f"{API}/devices/outputs", dependencies=[Depends(auth)])
    async def outputs():
        return {"displays": [*system.displays(), *await system.desktop_displays()], "audio": system.audio_devices("output")}

    @app.get(f"{API}/devices/capabilities", dependencies=[Depends(auth)])
    async def capabilities():
        return await system.capabilities()

    @app.get(f"{API}/discovery", dependencies=[Depends(auth)])
    async def devices():
        return discovery.status()

    @app.post(f"{API}/discovery/scan", status_code=202, dependencies=[Depends(auth)])
    async def scan():
        discovery.refresh()
        return discovery.status()

    @app.get(f"{API}/config", dependencies=[Depends(auth)])
    async def get_config():
        return store.config().public()

    @app.patch(f"{API}/config", dependencies=[Depends(auth)])
    async def patch_config(body: dict):
        if stream.state not in ("IDLE", "ERROR") and "role" in body and body["role"] != stream.config.role:
            raise RuntimeError("Stop the current stream before changing its operating mode.")
        config = store.update_config(body)
        await stream.set_volume(config.volume, config.muted)
        return config.public()

    @app.get(f"{API}/config/backup", dependencies=[Depends(auth)])
    async def backup():
        return {"format": 1, "settings": store.config().model_dump(exclude={"passphrase", "setup_step", "setup_done"})}

    @app.post(f"{API}/config/restore", dependencies=[Depends(auth)])
    async def restore(body: dict):
        if body.get("format") != 1 or not isinstance(body.get("settings"), dict):
            raise ValueError("Select a PiStream configuration backup.")
        settings = dict(body["settings"])
        for field in ("passphrase", "setup_step", "setup_done"):
            settings.pop(field, None)
        Settings.model_validate(settings)
        await stream.stop()
        return store.update_config(settings).public()

    @app.post(f"{API}/config/reset", dependencies=[Depends(auth)])
    async def reset(_body: Reset, response: Response):
        await stream.stop()
        store.reset()
        discovery.results.clear()
        response.delete_cookie(COOKIE, path="/")
        return {"reset": True}

    @app.post(f"{API}/stream/start", status_code=202, dependencies=[Depends(auth)])
    async def start():
        config = store.config()
        if config.role != "server":
            raise ValueError("Select server mode to transmit.")
        await stream.start(config)
        return stream.status()

    @app.post(f"{API}/stream/connect", status_code=202, dependencies=[Depends(auth)])
    async def connect(body: Connect):
        config = store.config()
        if config.role != "client":
            raise ValueError("Select client mode to connect.")
        update = {}
        if body.host is not None:
            update["remote_host"] = body.host
        if body.port is not None:
            update["remote_port"] = body.port
        config = Settings.model_validate({**config.model_dump(), **update})
        await stream.start(config)
        if update:
            store.update_config(update)
        return stream.status()

    @app.post(f"{API}/stream/stop", dependencies=[Depends(auth)])
    @app.post(f"{API}/stream/disconnect", dependencies=[Depends(auth)])
    async def stop():
        await stream.stop()
        return stream.status()

    @app.get(f"{API}/stream/status", dependencies=[Depends(auth)])
    async def stream_status():
        return stream.status()

    @app.get(f"{API}/stream/stats", dependencies=[Depends(auth)])
    async def stats():
        return stream.stats

    @app.get(f"{API}/stream/preview", dependencies=[Depends(auth)])
    async def preview():
        return {"jpeg": stream.latest_preview()}

    @app.get(f"{API}/tailscale/status", dependencies=[Depends(auth)])
    async def tail_status():
        return await tail.status()

    @app.post(f"{API}/tailscale/{{action}}", status_code=202, dependencies=[Depends(auth)])
    async def tail_action(action: Literal["install", "start", "login", "disconnect", "logout", "hostname"], body: TailAction):
        if body.key and action != "login":
            raise ValueError("Use an authentication key only for enrollment.")
        if action == "hostname" and not body.hostname:
            raise ValueError("Enter a valid hostname.")
        return await tail.launch(action, key=body.key, hostname=body.hostname)

    @app.get(f"{API}/tailscale/diagnostics", dependencies=[Depends(auth)])
    async def tail_diagnose(peer: Annotated[str | None, Field(max_length=15)] = None):
        return await tail.diagnose(peer)

    @app.get(f"{API}/system/network", dependencies=[Depends(auth)])
    async def network():
        return {"interfaces": system.interfaces()}

    @app.get(f"{API}/system/metrics", dependencies=[Depends(auth)])
    async def system_metrics():
        return metrics.get()

    @app.get(f"{API}/system/logs", dependencies=[Depends(auth)])
    async def logs():
        return list(journal.entries)

    @app.get(f"{API}/diagnostics", dependencies=[Depends(auth)])
    async def diagnostics():
        capability, video, desktop = await asyncio.gather(system.capabilities(), system.video_inputs(), system.desktop_displays())
        return {"status": snapshot(), "capabilities": capability, "video_inputs": video,
                "audio_inputs": system.audio_devices("input"), "audio_outputs": system.audio_devices("output"),
                "displays": [*system.displays(), *desktop], "interfaces": system.interfaces(),
                "logs": list(journal.entries)}

    @app.websocket("/ws/events")
    async def events(ws: WebSocket):
        token = ws.cookies.get(COOKIE)
        if not same_origin(ws.headers, required=True) or not store.session_valid(token):
            await ws.close(code=1008)
            return
        await ws.accept()
        original = ""
        try:
            while store.session_valid(token):
                data = snapshot()
                fingerprint = repr(data)
                if fingerprint != original:
                    await asyncio.wait_for(ws.send_json(data), 5)
                    original = fingerprint
                try:
                    message = await asyncio.wait_for(ws.receive(), 1)
                    if message["type"] == "websocket.disconnect":
                        return
                except TimeoutError:
                    continue
            await ws.close(code=1008)
        except (WebSocketDisconnect, RuntimeError, TimeoutError):
            return

    public = Path(static_dir or os.getenv("PISTREAM_STATIC", "frontend/dist"))
    if (public / "index.html").is_file():
        app.mount("/", StaticFiles(directory=public, html=True), name="dashboard")
    else:
        @app.get("/")
        async def no_dashboard():
            return error("Build the frontend with npm run build, or install the prebuilt package.", 503)

    app.state.store, app.state.stream, app.state.tailscale, app.state.discovery = store, stream, tail, discovery
    return app
