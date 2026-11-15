#!/bin/sh
cd "$(dirname "$0")"
if [ -x ".venv/bin/python" ]; then .venv/bin/python start.py "$@"; else python3 start.py "$@"; fi
