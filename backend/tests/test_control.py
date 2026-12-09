import asyncio
from contextlib import contextmanager
import time

from fastapi.testclient import TestClient
from pydantic import ValidationError
import pytest

from pistream.config import Settings
from pistream.main import create_app
from pistream.stream import Journal, Stream
from pistream.system import capture_modes, presets_for_modes
from pistream.tailscale import parse_status


@contextmanager
def appliance(tmp_path, monkeypatch):
    from pistream.discovery import Discovery

    monkeypatch.setattr(Discovery, "refresh", lambda self: None)
    app = create_app(data_dir=tmp_path, demo=True)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        yield app, client


def onboard(app, client):
    result = client.post("/api/v1/session/bootstrap", headers={"X-PiStream": "1"}, json={
        "username": "admin", "password": "test-only-passphrase",
        "code": app.state.store.pairing_file.read_text().strip(),
    })
    assert result.status_code == 200, result.text
    assert "HttpOnly" in result.headers["set-cookie"]
    assert "samesite=strict" in result.headers["set-cookie"]


def test_api_and_setup(tmp_path, monkeypatch):
    with appliance(tmp_path, monkeypatch) as (app, client):
        assert client.post("/api/v1/tailscale/install", headers={"X-PiStream": "1"}, json={"confirm": True}).status_code == 401
        assert client.get("/api/v1/session").json()["needs_admin"]
        assert client.get("/api/v1/config").status_code == 401
        onboard(app, client)
        assert not app.state.store.pairing_file.exists()
        assert client.get("/api/v1/openapi.json").status_code == 200
        assert client.patch("/api/v1/config", json={"name": "Attic"}).status_code == 403
        assert client.patch("/api/v1/config", headers={"X-PiStream": "1", "Origin": "https://example.test"}, json={"name": "Attic"}).status_code == 403
        assert client.patch("/api/v1/config", headers={"X-PiStream": "1"}, json={"name": "A" * 33000}).status_code == 413
        valid = client.patch("/api/v1/config", headers={"X-PiStream": "1"}, json={
            "name": "Attic", "source": "test", "setup_step": 5, "passphrase": "demo-only-123456",
        })
        assert valid.status_code == 200, valid.text
        assert valid.json()["has_passphrase"] and "passphrase" not in valid.json()
        assert "demo-only" not in client.get("/api/v1/config/backup").text
        assert client.get("/api/v1/config").json()["setup_step"] == 5
        assert client.get("/api/v1/status").json()["device"] == "Attic"
        with client.websocket_connect("/ws/events", headers={"origin": "http://127.0.0.1"}) as websocket:
            assert websocket.receive_json()["device"] == "Attic"
        assert client.post("/api/v1/config/reset", headers={"X-PiStream": "1"}, json={"confirm": "reset"}).status_code == 422


def test_received_video_preview_requires_session_and_expires(tmp_path, monkeypatch):
    with appliance(tmp_path, monkeypatch) as (app, client):
        stream = app.state.stream
        stream.state = "STREAMING"
        stream.preview = (time.monotonic(), "cGljdHVyZQ==")
        url = "/api/v1/stream/preview"
        assert client.get(url).status_code == 401
        onboard(app, client)
        response = client.get(url)
        assert response.headers["cache-control"] == "no-store"
        assert response.json() == {"jpeg": "cGljdHVyZQ=="}
        stream.preview = (time.monotonic() - 3, "cGljdHVyZQ==")
        assert client.get(url).json() == {"jpeg": None}
        stream.preview = (time.monotonic(), "cGljdHVyZQ==")
        assert client.post("/api/v1/stream/stop", headers={"X-PiStream": "1"}).status_code == 200
        assert client.get(url).json() == {"jpeg": None}


def test_revocation_and_restore(tmp_path, monkeypatch):
    with appliance(tmp_path, monkeypatch) as (app, client):
        onboard(app, client)
        header = {"X-PiStream": "1"}
        original = client.cookies.get("pistream_session")
        assert client.post("/api/v1/config/restore", headers=header, json={"format": 1, "settings": {
            "name": "Receiver", "role": "client", "remote_host": "server.test.ts.net",
        }}).status_code == 200
        assert client.post("/api/v1/session/password", headers=header, json={
            "current": "test-only-passphrase", "password": "new-test-passphrase",
        }).status_code == 200
        assert not app.state.store.session_valid(original)
        assert client.post("/api/v1/config/reset", headers=header, json={"confirm": "RESET"}).status_code == 200
        assert client.get("/api/v1/session").json()["needs_admin"]
        assert app.state.store.config().name == "PiStream"


@pytest.mark.parametrize("bad", [
    {"remote_host": "http://127.0.0.1"},
    {"video_device": "/dev/../etc/passwd"},
    {"srt_port": 22},
    {"width": 1279},
    {"passphrase": "a" * 80},
    {"audio_input": "plughw:CARD=USB;safe"},
    {"source": "test", "encoder": "passthrough"},
])
def test_invalid_configuration(bad):
    with pytest.raises(ValidationError):
        Settings.model_validate(bad)


def test_capture_capabilities():
    modes = capture_modes("""[0]: 'MJPG'
        Size: Discrete 1280x720
            Interval: Discrete 0.033s (30.000 fps)
        Size: Discrete 1920x1080
            Interval: Discrete 0.017s (59.940 fps)""")
    choices = presets_for_modes([{"id": "/dev/video1", "node": "/dev/video1", "modes": modes}],
                               "/dev/video1", {"HD": (1280, 720, 30, 2500), "FHD": (1920, 1080, 60, 6000)}, "capture")
    assert [item["supported"] for item in choices] == [True, False]


def test_tailscale_status():
    status = parse_status({"BackendState": "Running", "Self": {"TailscaleIPs": ["100.64.0.2", "fd00::1"]},
                           "Peer": {"peer": {"Online": True, "Active": True, "HostName": "pi", "Relay": "sin",
                                             "TailscaleIPs": ["100.64.1.23"]}}})
    assert status["ip"] == "100.64.0.2"
    assert status["peers"][0]["connection"] == "relay"


def test_scoped_tailscale_enrollment(tmp_path, monkeypatch):
    from pistream.tailscale import Tailscale

    async def exercise():
        async def handle(reader, writer):
            line = await reader.readline()
            assert b'"action": "login"' in line
            writer.write(b'{"auth_url":"https://login.tailscale.com/a/test"}\n{"complete":true}\n')
            await writer.drain()
            writer.close()

        socket = tmp_path / "tailscale.sock"
        server = await asyncio.start_unix_server(handle, socket)
        monkeypatch.setenv("PISTREAM_TAILSCALE_SOCKET", str(socket))
        tail = Tailscale(Journal())
        async with server:
            assert (await tail.launch("login"))["state"] == "running"
            await tail.job
        assert tail.progress["state"] == "complete"
        assert tail.progress["auth_url"] is None

    asyncio.run(exercise())


def test_scoped_discovery_validation():
    from pistream.system import resolve_server

    with pytest.raises(ValueError, match="directly connected LAN"):
        asyncio.run(resolve_server("169.254.169.254", set()))
    assert asyncio.run(resolve_server("127.0.0.1", set())) == "127.0.0.1"


def test_receiver_output_with_and_without_an_hdmi_display(monkeypatch):
    from pistream import system

    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.setattr(system, "displays", lambda: [])
    stream = Stream(Journal(), None)
    config = Settings(role="client")
    assert asyncio.run(stream.output(config)) == {"render": "browser"}
    with pytest.raises(ValueError, match="Browser preview"):
        asyncio.run(stream.output(config.model_copy(update={"render": "kms"})))

    display = {"id": "HDMI-A-1", "connector_id": 12}
    monkeypatch.setattr(system, "displays", lambda: [display])
    assert asyncio.run(stream.output(config)) == {"render": "kms"}
    assert asyncio.run(stream.output(config.model_copy(update={"display": display["id"]}))) == {
        "render": "kms", **display,
    }
    assert asyncio.run(stream.output(Settings(role="client", render="browser"))) == {"render": "browser"}


def test_supervisor_retries_and_stops(monkeypatch):
    async def peers():
        return set()

    async def exercise():
        stream = Stream(Journal(), peers, demo=True)
        retry_started = asyncio.Event()

        async def fail(_config):
            raise ValueError("Capture disconnected")

        async def retry(*_args):
            retry_started.set()
            await asyncio.Future()

        monkeypatch.setattr(stream, "worker_config", fail)
        monkeypatch.setattr(stream, "retry", retry)
        await stream.start(Settings())
        await asyncio.wait_for(retry_started.wait(), 3)
        assert stream.status()["state"] == "WAITING_FOR_INPUT"
        with pytest.raises(RuntimeError):
            await stream.start(Settings())
        await stream.stop()
        assert stream.status()["state"] == "IDLE"

    asyncio.run(exercise())
