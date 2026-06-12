#!/bin/bash
set -e
cd "$(dirname "$0")"
export PYTHONPATH="$(pwd)/src:$PYTHONPATH"
echo "Starting EcoSentinel API at http://localhost:8000/docs"
uvicorn ecosentinel.api.main:app --host 0.0.0.0 --port 8000 --reload
