"""Validated configuration shared by the control plane and the media supervisor."""
from __future__ import annotations

import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .media import DECODERS, ENCODERS

PRESETS = {
    "Low bandwidth": (1280, 720, 30, 2500),
    "Smooth HD": (1280, 720, 60, 4000),
    "Full HD": (1920, 1080, 30, 6000),
    "Smooth Full HD": (1920, 1080, 60, 10000),
    "Ultra HD (experimental)": (3840, 2160, 30, 20000),
}


class InputModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Settings(InputModel):
    name: Annotated[str, Field(min_length=1, max_length=48)] = "PiStream"
    role: Literal["server", "client"] = "server"
    source: Literal["capture", "test"] = "capture"
    video_device: str = ""
    capture_format: Literal["auto", "mjpeg", "h264", "YUY2", "NV12", "UYVY", "I420"] = "auto"
    audio_input: str = "auto"
    audio_output: str = "default"
    audio_enabled: bool = True
    display: str = "auto"
    render: Literal["auto", "kms", "desktop", "browser", "fake"] = "auto"
    idle_screen: Literal["off", "black", "pattern"] = "black"
    volume: int = Field(100, ge=0, le=150)
    muted: bool = False
    width: int = Field(1920, ge=160, le=3840, multiple_of=2)
    height: int = Field(1080, ge=120, le=2160, multiple_of=2)
    fps: int = Field(30, ge=1, le=120)
    video_kbps: int = Field(6000, ge=250, le=50000)
    audio_kbps: int = Field(128, ge=32, le=256)
    encoder: str = "auto"
    decoder: str = "auto"
    network: str = "auto"
    srt_port: int = Field(9000, ge=1024, le=65535)
    latency_ms: int = Field(120, ge=20, le=8000)
    passphrase: str = ""
    remote_host: str = ""
    remote_port: int = Field(9000, ge=1024, le=65535)
    dashboard_port: int = Field(8080, ge=1024, le=65535)
    resume: bool = False
    reconnect: bool = True
    retry_seconds: int = Field(2, ge=1, le=30)
    theme: Literal["system", "light", "dark"] = "system"
    setup_step: int = Field(0, ge=0, le=8)
    setup_done: bool = False

    @field_validator("name")
    @classmethod
    def clean_name(cls, value):
        value = value.strip()
        if not value or not value.isprintable():
            raise ValueError("Enter a printable device name.")
        return value

    @field_validator("remote_host")
    @classmethod
    def clean_host(cls, value):
        value = value.strip().rstrip(".").lower()
        if value and not re.fullmatch(r"(?=.{1,253}$)[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*", value):
            raise ValueError("Enter an IPv4 address or a hostname without a URL or port.")
        return value

    @field_validator("video_device")
    @classmethod
    def clean_video(cls, value):
        if value and not re.fullmatch(r"/dev/video\d{1,4}|/dev/v4l/by-(?:id|path)/[A-Za-z0-9_.:+-]{1,256}", value):
            raise ValueError("Select a detected V4L2 capture device.")
        return value

    @field_validator("audio_input", "audio_output")
    @classmethod
    def clean_audio(cls, value):
        if not re.fullmatch(r"auto|default|(?:plug)?hw:(?:CARD=)?[A-Za-z0-9_]{1,40}(?:,(?:DEV=)?\d{1,3})?", value):
            raise ValueError("Select a detected ALSA device.")
        return value

    @field_validator("network", "display")
    @classmethod
    def clean_device(cls, value):
        if not re.fullmatch(r"[A-Za-z0-9_.:-]{1,48}", value):
            raise ValueError("Select a detected interface or display.")
        return value

    @field_validator("passphrase")
    @classmethod
    def clean_secret(cls, value):
        if value and (not 10 <= len(value) <= 79 or not value.isascii() or not value.isprintable()):
            raise ValueError("SRT passphrases must contain 10 to 79 printable ASCII characters.")
        return value

    @model_validator(mode="after")
    def validate_codecs(self):
        if self.encoder not in (*ENCODERS, "auto", "passthrough") or self.decoder not in (*DECODERS, "auto"):
            raise ValueError("Unknown codec selection.")
        if self.role == "server" and self.source == "test" and self.encoder == "passthrough":
            raise ValueError("H.264 passthrough requires a capture device.")
        return self

    def public(self):
        return {**self.model_dump(exclude={"passphrase"}), "has_passphrase": bool(self.passphrase)}
