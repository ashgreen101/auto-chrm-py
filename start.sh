#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

on_error() {
  echo
  echo "[ERROR] Launcher failed."
  read -r -p "Press Enter to exit..." || true
  exit 1
}
trap on_error ERR

echo "========================================"
echo "Auto Chrome Runtime Launcher"
echo "========================================"
echo

PYTHON_EXE=""
for candidate in python3 python; do
  if command -v "$candidate" >/dev/null 2>&1; then
    if "$candidate" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)' >/dev/null 2>&1; then
      PYTHON_EXE="$candidate"
      break
    fi
  fi
done

if [[ -z "$PYTHON_EXE" ]]; then
  echo "[ERROR] Python 3.11+ not found."
  echo "Install Python 3.11+ and try again."
  read -r -p "Press Enter to exit..." || true
  exit 1
fi

VENV_DIR="venv"
VENV_PYTHON="$VENV_DIR/bin/python"

if [[ -x "$VENV_PYTHON" ]]; then
  if ! "$VENV_PYTHON" --version >/dev/null 2>&1; then
    echo "[WARN] Broken virtual environment detected. Recreating..."
    rm -rf "$VENV_DIR"
  fi
fi

if [[ ! -x "$VENV_PYTHON" ]]; then
  echo "[INFO] Creating virtual environment..."
  "$PYTHON_EXE" -m venv "$VENV_DIR"
fi

if [[ -f "requirements.txt" ]]; then
  echo "[INFO] Installing dependencies..."
  "$VENV_PYTHON" -m pip install --upgrade pip
  "$VENV_PYTHON" -m pip install -r requirements.txt
fi

echo "[INFO] Starting application..."
set +e
"$VENV_PYTHON" main.py
status=$?
set -e
if [[ $status -ne 0 ]]; then
  echo
  echo "[ERROR] Application exited with an error."
  read -r -p "Press Enter to exit..." || true
  exit "$status"
fi
