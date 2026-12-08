"""Root socket helper. Operation names and executable arguments are fixed here."""
import asyncio
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

TAILSCALE = "/usr/bin/tailscale"
SYSTEMCTL = "/usr/bin/systemctl"
ENV = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C", "DEBIAN_FRONTEND": "noninteractive"}
ACTIONS = {"install", "start", "login", "disconnect", "logout", "hostname"}
OS_MAP = {("debian", "bookworm"), ("debian", "trixie"), ("ubuntu", "noble")}


def send(**fields):
    print(json.dumps(fields), flush=True)


def run(*args, timeout=120):
    subprocess.run(args, check=True, timeout=timeout, env=ENV, stdin=subprocess.DEVNULL,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def install():
    if not Path(TAILSCALE).exists():
        release = {}
        for line in Path("/etc/os-release").read_text().splitlines():
            if "=" in line:
                label, value = line.split("=", 1)
                release[label] = value.strip('"' + "'")
        family, codename = release.get("ID"), release.get("VERSION_CODENAME")
        if family == "raspbian":
            family = "debian"
        if (family, codename) not in OS_MAP:
            raise ValueError("This Linux release is outside the supported installation matrix.")
        base = f"https://pkgs.tailscale.com/stable/{family}"
        target = Path("/usr/share/keyrings/tailscale-archive-keyring.gpg")
        sources = Path("/etc/apt/sources.list.d/tailscale.list")
        send(progress="Configuring the official Tailscale package repository.")
        if not sources.exists():
            with tempfile.TemporaryDirectory() as tmp:
                key = Path(tmp) / "tailscale.gpg"
                run("/usr/bin/curl", "--fail", "--silent", "--show-error", "--location",
                    "--proto", "=https", "--proto-redir", "=https", "--max-time", "25",
                    "--output", str(key), f"{base}/{codename}.noarmor.gpg", timeout=35)
                run("/usr/bin/install", "-m", "0644", str(key), str(target))
                sources.write_text(f"deb [signed-by={target}] {base} {codename} main\n")
        send(progress="Refreshing the package index.")
        run("/usr/bin/apt-get", "-o", "Acquire::Retries=2", "update", timeout=200)
        send(progress="Installing the Tailscale package.")
        run("/usr/bin/apt-get", "-y", "install", "--no-install-recommends", "tailscale", timeout=300)
    send(progress="Starting the Tailscale service.")
    run(SYSTEMCTL, "enable", "--now", "tailscaled")


async def enroll(key):
    with tempfile.TemporaryDirectory() as directory:
        args = [TAILSCALE, "up", "--json", "--timeout=6m"]
        if key:
            path = Path(directory) / "key"
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w") as secret:
                secret.write(key)
            args.append(f"--auth-key=file:{path}")
        process = await asyncio.create_subprocess_exec(*args, env=ENV, stdin=asyncio.subprocess.DEVNULL,
                         stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        try:
            async with asyncio.timeout(380):
                while line := await process.stdout.readline():
                    if not key:
                        match = re.search(rb'https://login\.tailscale\.com/[A-Za-z0-9/_?&=%#.-]+', line)
                        if match:
                            send(auth_url=match[0].decode("ascii"))
                if await process.wait():
                    raise RuntimeError("Tailscale enrollment failed. Check the service, account, and existing Tailscale preferences.")
        finally:
            if process.returncode is None:
                process.kill()
                await process.wait()


def validate(payload):
    if not isinstance(payload, dict) or set(payload) != {"action", "key", "hostname"}:
        raise ValueError("Invalid request.")
    action, key, hostname = (payload[field] for field in ("action", "key", "hostname"))
    if not all(isinstance(value, str) for value in (action, key, hostname)) or action not in ACTIONS:
        raise ValueError("Unknown Tailscale operation.")
    if key and (action != "login" or not re.fullmatch(r"tskey-auth-[A-Za-z0-9-]{8,180}", key)):
        raise ValueError("Invalid enrollment key.")
    if hostname and (action != "hostname" or not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", hostname)):
        raise ValueError("Invalid hostname.")
    if action == "hostname" and not hostname:
        raise ValueError("A hostname is required.")
    return action, key, hostname


def main():
    try:
        line = sys.stdin.buffer.readline(1025)
        if not line.endswith(b"\n") or len(line) > 1024:
            raise ValueError("Invalid request length.")
        try:
            payload = json.loads(line)
        except (ValueError, UnicodeError):
            raise ValueError("Invalid request.") from None
        action, key, hostname = validate(payload)
        if action == "install":
            install()
        elif action == "start":
            run(SYSTEMCTL, "enable", "--now", "tailscaled")
        elif action == "login":
            asyncio.run(enroll(key))
        elif action == "hostname":
            run(TAILSCALE, "set", "--hostname=" + hostname)
        elif action == "disconnect":
            run(TAILSCALE, "down")
        elif action == "logout":
            run(TAILSCALE, "logout")
        send(complete=True)
    except (ValueError, RuntimeError) as failure:
        try:
            send(error=str(failure))
        except BrokenPipeError:
            pass
        return 1
    except (OSError, subprocess.SubprocessError, TimeoutError):
        try:
            send(error="The Tailscale operation failed. Check the package manager or tailscaled service on this device.")
        except BrokenPipeError:
            pass
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
