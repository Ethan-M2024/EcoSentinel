#!/bin/bash
# Quick-start: installs missing deps and launches the dashboard
set -e
cd "$(dirname "$0")"

echo "Installing missing dependencies..."
pip install streamlit-folium --quiet 2>/dev/null || true

echo "Initializing EcoSentinel..."
export PYTHONPATH="$(pwd)/src:$PYTHONPATH"

python3 -c "
import sys; sys.path.insert(0, 'src')
from ecosentinel.config import settings
from ecosentinel.database import init_schema
settings.ensure_dirs()
init_schema()
print('✓ Database ready')
"

echo "Launching dashboard at http://localhost:8501"
streamlit run src/ecosentinel/dashboard/app.py
