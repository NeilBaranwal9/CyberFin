#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

echo "[CyberFin V2] Bootstrapping DB and model artifacts..."
python3 scripts/bootstrap.py

cleanup() {
    if [[ -n "${BACKEND_PID:-}" ]] && kill -0 "$BACKEND_PID" 2>/dev/null; then
        kill "$BACKEND_PID" 2>/dev/null || true
    fi
}
trap cleanup EXIT INT TERM

if [[ "${1:-}" == "--backend-only" ]]; then
    exec python3 -m uvicorn backend:app --host 0.0.0.0 --port 8000
elif [[ "${1:-}" == "--dashboard-only" ]]; then
    exec streamlit run dashboard_enhanced.py --server.port 8501
fi

echo "[CyberFin V2] Starting FastAPI backend on http://localhost:8000 ..."
python3 -m uvicorn backend:app --host 0.0.0.0 --port 8000 &
BACKEND_PID=$!

sleep 3
echo "[CyberFin V2] Starting Dark SOC Command Center on http://localhost:8501 ..."
streamlit run dashboard_enhanced.py --server.port 8501
