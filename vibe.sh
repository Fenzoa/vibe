#!/usr/bin/env bash
# Start Vibe from wherever this folder lives.
#   ./vibe.sh            normal run
#   ./vibe.sh --dry-run  test mode: nothing on your desktop is changed
# The first run sets up the Python environment (needs the apt packages in README.md).
set -euo pipefail
here="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
cd "$here"

if [ ! -x .venv/bin/python ]; then
  echo "First run: setting up the Python environment in $here/.venv"
  python3 -m venv --system-site-packages .venv
  .venv/bin/pip install --quiet -r requirements.txt
fi

exec .venv/bin/python -m vibe "$@"
