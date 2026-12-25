#!/bin/sh
# Packs everything into one file for the phone.
set -e
cd "$(dirname "$0")"
python3 -B tests/test_app.py
mkdir -p dist
find src -name __pycache__ -prune -exec rm -r {} +
python3 -m zipapp src -o dist/ani-gui.pyz -p "/usr/bin/env python3" -c
ls -l dist/ani-gui.pyz
