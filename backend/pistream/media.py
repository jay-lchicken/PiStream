"""GStreamer worker. The API supplies settings over stdin, never as process arguments."""
from __future__ import annotations

from base64 import b64encode
import json
import os
import queue
import signal
import sys
import threading
import time
from contextlib import nullcontext

from .transport import SRT


ENCODERS = ("v4l2h264enc", "vah264enc", "vah264lpenc", "vaapih264enc", "nvh264enc", "x264enc", "openh264enc")
DECODERS = ("v4l2slh264dec", "v4l2h264dec", "vah264dec", "vaapih264dec", "nvh264dec", "avdec_h264", "openh264dec")
PREVIEW_ELEMENTS = ("videorate", "videoscale", "jpegenc", "appsink")


class TransportError(RuntimeError):
    """A network failure that changing codecs cannot fix."""


def gstreamer():
    import gi

    gi.require_version("Gst", "1.0")
    from gi.repository import Gst

    Gst.init(None)
    return Gst


def available(gst, names):
    return [name for name in names if gst.ElementFactory.find(name)]


def emit(**event):
    print(json.dumps(event), flush=True)


def set_if_present(element, prop, value):
    if element.find_property(prop):
        element.set_property(prop, value)


def video_dimensions(caps):
    if caps is None or not caps.get_size():
        return None, None
    structure = caps.get_structure(0)
    # Some gst-python releases return a context manager for borrowed structures.
    with (structure if hasattr(structure, "__enter__") else nullcontext(structure)) as fmt:
        has_width, width = fmt.get_int("width")
        has_height, height = fmt.get_int("height")
        return width if has_width else None, height if has_height else None


def video_output(config):
    mode = config["render"]
    if mode in {"browser", "fake"}:
        return "fakesink name=screen sync=true async=false"
    if mode == "desktop":
        return "gtksink name=screen sync=true async=false"
    return "kmssink name=screen sync=true async=false force-modesetting=true"


def with_video_preview(gst, output, *, passthrough=False, required=False):
    if len(available(gst, PREVIEW_ELEMENTS)) != len(PREVIEW_ELEMENTS):
        if required:
            raise RuntimeError("Browser preview needs the GStreamer base and good plugins.")
        return output
    decode_preview = ""
    queue_depth = 1
    if passthrough:
        decoder = next(iter(available(gst, ("avdec_h264", "openh264dec"))), None)
        if decoder is None:
            return output
        decode_preview = f"h264parse ! {decoder} ! "
        queue_depth = 15
    return (
        f"tee name=video_split video_split. ! queue ! {output} "
        f"video_split. ! queue max-size-buffers={queue_depth} max-size-bytes=0 max-size-time=0 leaky=downstream "
        f"! {decode_preview}videorate drop-only=true max-rate=4 ! videoscale add-borders=true ! videoconvert "
        "! video/x-raw,format=I420,width=480,height=270,pixel-aspect-ratio=1/1 ! jpegenc quality=60 "
        "! appsink name=preview max-buffers=1 drop=true sync=false async=false wait-on-eos=false"
    )


def build(gst, config, codec):
    role = config["role"]
    output = video_output(config)
    audio = config["audio_enabled"]
    if role == "idle":
        pattern = "black" if config["idle_screen"] == "black" else "smpte"
        pipeline = gst.parse_launch(f"videotestsrc is-live=true pattern={pattern} ! videoconvert ! {output}")
    elif role == "server":
        if config["source"] == "test":
            source = "videotestsrc is-live=true pattern=ball name=capture"
        else:
            source = "v4l2src name=capture"
        width, height, fps = (config[key] for key in ("width", "height", "fps"))
        capture_format = config["capture_format"]
        if codec == "passthrough":
            fmt = "video/x-h264"
        elif capture_format == "mjpeg":
            fmt = "image/jpeg"
        else:
            fmt = "video/x-raw"
            if capture_format in {"YUY2", "NV12", "UYVY", "I420"}:
                fmt += f",format={capture_format}"
        video = f"{source} ! {fmt},width={width},height={height},framerate={fps}/1"
        mux_input = "identity name=video_frames ! queue ! mux."
        if codec == "passthrough":
            video += " ! h264parse config-interval=-1"
        else:
            if capture_format == "mjpeg":
                video += " ! jpegdec"
            raw = "NV12" if codec.startswith(("va", "v4l2", "nv")) else "I420"
            mux_input = (f"videoconvert ! video/x-raw,format={raw} ! {codec} name=codec "
                         f"! h264parse config-interval=-1 ! {mux_input}")
        video += f" ! {with_video_preview(gst, mux_input, passthrough=codec == 'passthrough')}"
        aac = next(iter(available(gst, ("voaacenc", "avenc_aac", "fdkaacenc"))), None)
        if audio and not aac:
            raise RuntimeError("Install a GStreamer AAC encoder (voaacenc or avenc_aac).")
        pipeline_text = (
            "mpegtsmux name=mux alignment=7 pat-interval=4500 pmt-interval=4500 "
            "! srtsink name=transport wait-for-connection=false sync=false async=false "
            f"{video}"
        )
        if audio:
            source = "audiotestsrc is-live=true wave=sine freq=440 volume=0.1" if config["source"] == "test" else "alsasrc name=audio_input"
            pipeline_text += (
                f" {source} ! queue ! audioconvert ! audioresample ! audio/x-raw,rate=48000,channels=2"
                f" ! {aac} name=aac bitrate={config['audio_kbps'] * 1000} ! aacparse"
                " ! identity name=audio_frames ! queue ! mux."
            )
        pipeline = gst.parse_launch(pipeline_text)
        capture = pipeline.get_by_name("capture")
        if config["source"] != "test":
            capture.set_property("device", config["video_device"])
            if audio:
                pipeline.get_by_name("audio_input").set_property("device", config["audio_input"])
        encoder = pipeline.get_by_name("codec")
        if encoder:
            bitrate = config["video_kbps"]
            if codec == "x264enc":
                gst.util_set_object_arg(encoder, "speed-preset", "ultrafast")
                gst.util_set_object_arg(encoder, "tune", "zerolatency")
                encoder.set_property("bitrate", bitrate)
                encoder.set_property("key-int-max", fps)
            elif codec == "v4l2h264enc":
                encoder.set_property("extra-controls", gst.Structure.new_from_string(
                    f"controls,video_bitrate=(int){bitrate * 1000},h264_i_frame_period=(int){fps}"
                ))
            else:
                encoder.set_property("bitrate", bitrate * 1000 if codec == "openh264enc" else bitrate)
                set_if_present(encoder, "gop-size", fps)
                set_if_present(encoder, "gop-length", fps)
                set_if_present(encoder, "keyframe-period", fps)
                set_if_present(encoder, "key-int-max", fps)
    else:
        sink = ("fakesink sync=true async=false" if config["render"] in {"browser", "fake"}
                else "alsasink name=audio_output sync=true async=false")
        output = with_video_preview(gst, output, required=config["render"] == "browser")
        pipeline_text = (
            "srtsrc name=transport ! tsdemux name=demux latency=0 "
            f"demux. ! video/x-h264 ! queue ! h264parse ! {codec} ! videoconvert "
            f"! identity name=video_frames ! {output} "
            "demux. ! audio/mpeg ! queue ! aacparse"
        )
        if audio:
            aac = next(iter(available(gst, ("avdec_aac", "faad", "fdkaacdec"))), None)
            if not aac:
                raise RuntimeError("Install a GStreamer AAC decoder (avdec_aac or faad).")
            pipeline_text += f" ! {aac} ! audioconvert ! audioresample ! volume name=volume ! identity name=audio_frames ! {sink}"
        else:
            pipeline_text += " ! fakesink sync=false async=false"
        pipeline = gst.parse_launch(pipeline_text)
        alsa = pipeline.get_by_name("audio_output")
        if alsa:
            alsa.set_property("device", config["audio_output"])
        volume = pipeline.get_by_name("volume")
        if volume:
            volume.set_property("volume", config["volume"] / 100)
            volume.set_property("mute", config["muted"])
    screen = pipeline.get_by_name("screen")
    if screen:
        set_if_present(screen, "force-aspect-ratio", True)
        if config.get("connector_id") is not None and config["render"] == "kms":
            screen.set_property("connector-id", config["connector_id"])
            if config.get("drm_card"):
                fd = os.open(config["drm_card"], os.O_RDWR | os.O_CLOEXEC)
                try:
                    screen.set_property("fd", fd)
                except (TypeError, AttributeError):
                    os.close(fd)
                    raise RuntimeError("This GStreamer release cannot select a DRM card explicitly.")
                pipeline._drm_fd = fd
    if role != "idle":
        SRT.configure(gst, pipeline.get_by_name("transport"), config)
    return pipeline


def desktop_window(pipeline, config):
    import gi

    gi.require_version("Gtk", "3.0")
    from gi.repository import Gdk, Gtk

    ready, _ = Gtk.init_check()
    if not ready:
        raise RuntimeError("No accessible desktop session. Use DRM/KMS or launch within the desktop session.")
    window = Gtk.Window(title="PiStream")
    window.add(pipeline.get_by_name("screen").get_property("widget"))
    display = Gdk.Display.get_default()
    monitor = config.get("monitor_index")
    if monitor is not None and monitor < display.get_n_monitors():
        window.fullscreen_on_monitor(Gdk.Screen.get_default(), monitor)
    else:
        window.fullscreen()
    window.connect("delete-event", lambda *_: os.kill(os.getpid(), signal.SIGTERM) or True)
    window.show_all()
    return Gtk, window


def stream(gst, config, codec, stopped, commands):
    pipeline = build(gst, config, codec)
    counts = {"video": 0, "audio": 0, "bytes": 0}
    clients = set()
    received = 0
    last_audio_pts = last_video_pts = None

    def count_buffer(pad, info, kind):
        nonlocal last_audio_pts, last_video_pts
        buffer = info.get_buffer()
        if buffer:
            counts[kind] += 1
            if kind == "video":
                counts["bytes"] += buffer.get_size()
            if buffer.pts != gst.CLOCK_TIME_NONE:
                if kind == "video":
                    last_video_pts = buffer.pts
                else:
                    last_audio_pts = buffer.pts
        return gst.PadProbeReturn.OK

    def count_network(_pad, _info):
        nonlocal received
        received += 1
        return gst.PadProbeReturn.OK

    def peer_key(address):
        return (address.get_address().to_string(), address.get_port())

    transport = pipeline.get_by_name("transport")
    preview = pipeline.get_by_name("preview")
    desktop = None
    started = last_sample = last_frame = time.monotonic()
    previous_frames = previous_bytes = 0
    ready_sent = False
    try:
        if config["render"] == "desktop" and config["role"] != "server":
            desktop = desktop_window(pipeline, config)
        for kind in ("video", "audio"):
            element = pipeline.get_by_name(f"{kind}_frames")
            if element:
                element.get_static_pad("src").add_probe(gst.PadProbeType.BUFFER, count_buffer, kind)
        if config["role"] == "server":
            transport.connect("caller-added", lambda _, _socket, address: clients.add(peer_key(address)))
            transport.connect("caller-removed", lambda _, _socket, address: clients.discard(peer_key(address)))
        elif config["role"] == "client":
            transport.get_static_pad("src").add_probe(gst.PadProbeType.BUFFER, count_network)
        if pipeline.set_state(gst.State.PLAYING) == gst.StateChangeReturn.FAILURE:
            raise RuntimeError("GStreamer could not start the pipeline. Check the selected devices and codec.")
        bus = pipeline.get_bus()
        while not stopped.is_set():
            if desktop:
                gtk = desktop[0]
                while gtk.events_pending():
                    gtk.main_iteration_do(False)
            message = bus.timed_pop_filtered(100 * gst.MSECOND, gst.MessageType.ERROR | gst.MessageType.EOS)
            if message:
                if message.type == gst.MessageType.ERROR:
                    error, _debug = message.parse_error()
                    name = message.src.get_name()
                    if name == "transport":
                        raise TransportError(f"SRT: {error.message}")
                    raise RuntimeError(f"{name}: {error.message}")
                raise TransportError("The media source ended.")
            while not commands.empty():
                update = commands.get_nowait()
                volume = pipeline.get_by_name("volume")
                if volume and "volume" in update:
                    volume.set_property("volume", update["volume"] / 100)
                    volume.set_property("mute", update["muted"])
            now = time.monotonic()
            frames = counts["video"]
            if frames and not ready_sent:
                emit(event="ready", codec=codec)
                ready_sent = True
            if preview is not None and ready_sent:
                sample = preview.emit("try-pull-sample", 0)
                if sample is not None:
                    buffer = sample.get_buffer()
                    size = buffer.get_size()
                    if 0 < size <= 128 * 1024:
                        emit(event="preview", jpeg=b64encode(buffer.extract_dup(0, size)).decode("ascii"))
            if config["role"] == "idle" or now - last_sample < 1:
                continue
            if frames != previous_frames:
                last_frame = now
            watchdog = max(8, 4 * config["latency_ms"] / 1000)
            if now - max(started, last_frame) > watchdog:
                if config["role"] == "client" and not received:
                    raise TransportError("No SRT packets arrived. Check the sender and network connection.")
                if config["role"] == "server" and config["source"] == "capture":
                    raise TransportError("No video frames arrived. Check the HDMI input.")
                raise RuntimeError("No decoded video frames arrived.")
            dt = now - last_sample
            stats = {}
            structure = transport.get_property("stats")
            if structure:
                for index in range(structure.n_fields()):
                    key = structure.nth_field_name(index)
                    if key == "callers":
                        continue
                    try:
                        value = structure.get_value(key)
                    except (TypeError, ValueError):
                        continue
                    if isinstance(value, (int, float, bool)):
                        stats[key] = value
            video = pipeline.get_by_name("video_frames")
            caps = video.get_static_pad("src").get_current_caps()
            width, height = video_dimensions(caps)
            emit(event="stats", video_frames=frames, audio_buffers=counts["audio"],
                 fps=round((frames - previous_frames) / dt, 1),
                 video_kbps=round((counts["bytes"] - previous_bytes) * 8 / dt / 1000, 1)
                 if config["role"] == "server" else None,
                 width=width, height=height,
                 clients=len(clients) if config["role"] == "server" else None, transport=stats,
                 av_pts_delta_ms=round((last_video_pts - last_audio_pts) / gst.MSECOND, 1)
                 if last_video_pts is not None and last_audio_pts is not None else None)
            previous_frames, previous_bytes, last_sample = frames, counts["bytes"], now
    finally:
        pipeline.set_state(gst.State.NULL)
        if hasattr(pipeline, "_drm_fd"):
            os.close(pipeline._drm_fd)
        if desktop:
            desktop[1].destroy()


def main():
    if sys.argv[1:] == ["--probe"]:
        try:
            gst = gstreamer()
        except (ImportError, ValueError):
            emit(encoders=[], decoders=[], elements=[], error="Install system PyGObject and GStreamer introspection packages.")
            return 1
        emit(encoders=available(gst, ENCODERS), decoders=available(gst, DECODERS),
             elements=available(gst, ("srtsrc", "srtsink", "voaacenc", "avenc_aac", "kmssink", "gtksink", "alsasink", "v4l2src")),
             version=gst.version_string())
        return 0
    stopped = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stopped.set())
    signal.signal(signal.SIGINT, lambda *_: stopped.set())
    config = json.loads(sys.stdin.readline())
    commands = queue.Queue(maxsize=16)

    def read_commands():
        for line in sys.stdin:
            try:
                commands.put_nowait(json.loads(line))
            except (ValueError, queue.Full):
                continue
        stopped.set()

    threading.Thread(target=read_commands, daemon=True).start()
    try:
        gst = gstreamer()
    except (ImportError, ValueError):
        emit(event="error", message="GStreamer or PyGObject is missing. Install the native media dependencies.", fatal=True)
        return 1
    role = config["role"]
    choices = [None] if role == "idle" else [config["encoder"] if role == "server" else config["decoder"]]
    if choices == ["auto"]:
        choices = available(gst, ENCODERS if role == "server" else DECODERS)
    elif choices[0] not in (None, "passthrough") and not gst.ElementFactory.find(choices[0]):
        emit(event="error", message=f"The selected codec {choices[0]} is unavailable.", fatal=True)
        return 1
    if not choices:
        emit(event="error", message="No compatible H.264 codec plugin is installed.", fatal=True)
        return 1
    failure = ""
    for index, codec in enumerate(choices):
        try:
            stream(gst, config, codec, stopped, commands)
            return 0
        except Exception as error:
            failure = str(error).splitlines()[0][:350]
            for secret in (config.get("passphrase"),):
                if secret:
                    failure = failure.replace(secret, "[redacted]")
            if stopped.is_set():
                return 0
            if not isinstance(error, TransportError) and index + 1 < len(choices):
                emit(event="warning", message=f"{codec}: {failure}. Trying {choices[index + 1]}.")
            else:
                emit(event="error", message=failure)
                break
    return 1


if __name__ == "__main__":
    sys.exit(main())
