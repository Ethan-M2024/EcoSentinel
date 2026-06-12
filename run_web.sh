#!/bin/bash
# Launch the EcoSentinel web app (Leaflet frontend + FastAPI backend)
set -e
cd "$(dirname "$0")"
export PYTHONPATH="$(pwd)/src:$PYTHONPATH"
echo "🌍 EcoSentinel Web App"
echo "   App:      http://localhost:8000/app"
echo "   API docs: http://localhost:8000/docs"

uvicorn ecosentinel.api.main:app --host 0.0.0.0 --port 8000 &
SERVER_PID=$!

# Open the browser only once the server is actually responding
until curl -s -o /dev/null http://localhost:8000/health; do
  sleep 0.3
done
open "http://localhost:8000/app"

wait $SERVER_PID
