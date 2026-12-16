#!/usr/bin/env bash
# Start Market Hardware on Linux/macOS: first installation on a fresh clone, or restart.
# Usage (from the repository root): bash demarrer.sh [--ia]
set -euo pipefail
cd "$(dirname "$0")"

fail() { echo "ERROR: $*" >&2; exit 1; }

command -v docker >/dev/null 2>&1 || fail "Docker is not installed. Install Docker (Desktop or Engine) and rerun."
docker info >/dev/null 2>&1 || fail "Docker is not running (or this user cannot reach it). Start Docker and rerun."
docker compose version >/dev/null 2>&1 || fail "The 'docker compose' plugin (v2.20+) is missing."

# Host Python runs the provisioning scripts (database roles, PIM and MinIO accounts).
if [ ! -x .venv/bin/python ]; then
  echo "Creating the Python environment (.venv)..."
  PY=""
  for candidate in python3.12 python3.13 python3; do
    if command -v "$candidate" >/dev/null 2>&1 \
       && "$candidate" -c 'import sys; sys.exit(sys.version_info < (3, 12))'; then
      PY="$candidate"; break
    fi
  done
  [ -n "$PY" ] || fail "Python 3.12+ is required (e.g. sudo apt install python3.12 python3.12-venv)."
  "$PY" -m venv .venv || fail "Could not create .venv (on Debian/Ubuntu: sudo apt install python3.12-venv)."
fi

echo "Installing Python dependencies (fast when already installed)..."
.venv/bin/python -m pip install --disable-pip-version-check -q -r requirements-dev.txt \
  -r services/catalog-service/requirements.txt -r libs/market-common/requirements.txt

exec .venv/bin/python scripts/bootstrap.py "$@"
