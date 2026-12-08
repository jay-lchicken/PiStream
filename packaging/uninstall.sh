#!/bin/sh
set -eu
[ "$(id -u)" -eq 0 ] || { echo "Run with sudo." >&2; exit 1; }
case "${1:-}" in
    "") apt-get remove pistream ;;
    --purge) apt-get purge pistream ;;
    *) echo "Usage: $0 [--purge]" >&2; exit 2 ;;
esac
