"""Single-process server entry point; deployment uses systemd for restarts."""
import argparse
import logging
import os
import sys

import uvicorn

from .main import create_app
from .store import Store


def main():
    parser = argparse.ArgumentParser(description="PiStream dashboard and media supervisor")
    parser.add_argument("command", nargs="?", choices=("serve", "setup-code"), default="serve")
    parser.add_argument("--host", default=os.getenv("PISTREAM_BIND", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ["PISTREAM_PORT"]) if "PISTREAM_PORT" in os.environ else None)
    parser.add_argument("--data", default=os.getenv("PISTREAM_DATA", ".pistream"))
    args = parser.parse_args()
    store = Store(args.data)
    if args.command == "setup-code":
        if store.identity()["username"]:
            parser.exit(1, "The administrator account is already set up.\n")
        sys.stdout.write(store.pairing_file.read_text())
        return
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    port = args.port or store.config().dashboard_port
    uvicorn.run(create_app(data_dir=args.data, active_port=port), host=args.host, port=port,
                workers=1, forwarded_allow_ips=os.getenv("PISTREAM_TRUSTED_PROXY", "127.0.0.1"),
                ws_max_size=8192, ws_max_queue=4, access_log=False)


if __name__ == "__main__":
    main()
