"""Real test-pattern SRT, MPEG-TS and AAC with a headless GStreamer sink."""
import asyncio
from base64 import b64decode
import socket

import pytest

from pistream.config import Settings
from pistream.media import PREVIEW_ELEMENTS, available, gstreamer
from pistream.stream import Journal, Stream


@pytest.mark.parametrize("encrypted", [False, True])
def test_audio_video_and_recovery(encrypted):
    try:
        gst = gstreamer()
    except (ImportError, ValueError):
        pytest.skip("Native GStreamer and PyGObject are unavailable.")
    required = ("srtsrc", "srtsink", "mpegtsmux", "tsdemux", "x264enc", "avdec_h264", "avdec_aac", "voaacenc")
    if set(available(gst, required)) != set(required):
        pytest.skip("Install native SRT, codec and AAC GStreamer plugins.")
    has_preview = len(available(gst, PREVIEW_ELEMENTS)) == len(PREVIEW_ELEMENTS)

    async def peers():
        return set()

    async def wait_until(condition, sender, receiver, timeout=25):
        try:
            async with asyncio.timeout(timeout):
                while not condition():
                    await asyncio.sleep(.1)
        except TimeoutError:
            pytest.fail(f"Sender {sender.status()}, receiver {receiver.status()}, stats {receiver.stats}")

    async def exercise():
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        sender = Stream(Journal(), peers, demo=True)
        receiver = Stream(Journal(), peers, demo=True)
        passphrase = "test-only-srt-secret" if encrypted else ""
        source = Settings(source="test", network="127.0.0.1", srt_port=port, encoder="x264enc", width=640, height=360,
                          fps=25, video_kbps=1100, passphrase=passphrase)
        target = Settings(role="client", render="fake", decoder="avdec_h264", remote_host="127.0.0.1", remote_port=port,
                          retry_seconds=1, passphrase=passphrase)
        try:
            await sender.start(source)
            await wait_until(lambda: sender.state == "STREAMING", sender, receiver)
            if has_preview:
                await wait_until(sender.latest_preview, sender, receiver)
                assert b64decode(sender.latest_preview()).startswith(b"\xff\xd8\xff")
            await receiver.start(target)
            await wait_until(lambda: receiver.stats.get("audio_buffers", 0) > 20 and receiver.stats.get("video_frames", 0) > 20, sender, receiver)
            assert receiver.stats["width"] == 640
            assert receiver.stats["height"] == 360
            assert abs(receiver.stats["av_pts_delta_ms"]) < 2000
            assert sender.stats["clients"] == 1
            if has_preview:
                await wait_until(receiver.latest_preview, sender, receiver)
                assert b64decode(receiver.latest_preview()).startswith(b"\xff\xd8\xff")
            await sender.stop()
            await wait_until(lambda: receiver.state != "STREAMING", sender, receiver)
            await sender.start(source)
            await wait_until(lambda: receiver.stats.get("audio_buffers", 0) > 20, sender, receiver)
        finally:
            await asyncio.gather(sender.stop(), receiver.stop())

    asyncio.run(exercise())
