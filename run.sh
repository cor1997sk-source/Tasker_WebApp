#!/usr/bin/env sh
# Start the Task Tracker on Linux/macOS. Extra args are passed through, e.g. ./run.sh --port 9000
cd "$(dirname "$0")" || exit 1
exec python3 server.py "$@"
