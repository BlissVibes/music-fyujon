#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

echo "=== Music Fyujon Standalone Studio ==="

PY_BIN=""
for cand in python3.10 python3.11 python3.12 python3; do
  if command -v "$cand" >/dev/null 2>&1; then
    PY_BIN="$cand"
    break
  fi
done

if [ -z "$PY_BIN" ]; then
  echo "ERROR: Python 3.10-3.12 not found."
  exit 1
fi

if ! command -v ffmpeg >/dev/null 2>&1; then
  echo "WARNING: ffmpeg not found on PATH. Install ffmpeg (e.g. brew install ffmpeg / sudo apt install ffmpeg)."
fi

VENV_PY="$ROOT/.venv/bin/python"
if [ ! -x "$VENV_PY" ]; then
  echo "[1/3] Creating virtual environment (.venv)..."
  "$PY_BIN" -m venv "$ROOT/.venv"
  "$VENV_PY" -m pip install --upgrade pip

  if command -v nvidia-smi >/dev/null 2>&1 && nvidia-smi >/dev/null 2>&1; then
    echo "[2/3] NVIDIA GPU detected — installing CUDA PyTorch (cu124)..."
    "$VENV_PY" -m pip install torch torchaudio --index-url https://download.pytorch.org/whl/cu124
  else
    echo "[2/3] Installing PyTorch..."
    "$VENV_PY" -m pip install torch torchaudio
  fi

  echo "[3/3] Installing Music Fyujon requirements..."
  "$VENV_PY" -m pip install -r "$ROOT/requirements.txt"
fi

mkdir -p "$ROOT/projects" "$ROOT/benchmarks" "$ROOT/logs"

FYUJON_PORT="${FYUJON_PORT:-17420}"
echo "Starting Music Fyujon Studio at http://127.0.0.1:${FYUJON_PORT} ..."
(
  sleep 2
  if command -v xdg-open >/dev/null 2>&1; then
    xdg-open "http://127.0.0.1:${FYUJON_PORT}" >/dev/null 2>&1 || true
  elif command -v open >/dev/null 2>&1; then
    open "http://127.0.0.1:${FYUJON_PORT}" >/dev/null 2>&1 || true
  fi
) &

exec "$VENV_PY" -m uvicorn src.api:app --host 127.0.0.1 --port "$FYUJON_PORT"
