#!/bin/sh
set -eu

PROJECT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cd "$PROJECT_DIR"

if [ -n "${PYTHON:-}" ]; then
    HARNESS_PYTHON=$PYTHON
elif [ -x "$PROJECT_DIR/.venv/bin/python" ]; then
    HARNESS_PYTHON="$PROJECT_DIR/.venv/bin/python"
else
    HARNESS_PYTHON=python3
fi

"$HARNESS_PYTHON" scripts/harness.py report
exec "$HARNESS_PYTHON" scripts/harness.py doctor
