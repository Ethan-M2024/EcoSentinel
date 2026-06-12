#!/bin/bash
# Headless Watchtower check — run from cron/launchd so monitors fire
# even when the app isn't open. Example crontab (checks every 6 hours):
#   0 */6 * * * /path/to/EcoSentinel/run_watchtower_check.sh >> /tmp/ecosentinel_watch.log 2>&1
set -e
cd "$(dirname "$0")"
export PYTHONPATH="$(pwd)/src:$PYTHONPATH"
python3 -c "
from ecosentinel.monitoring.watchtower import check_due_monitors, list_monitors
from datetime import datetime
print(f'[{datetime.now().isoformat()}] checking {len(list_monitors())} monitor(s)')
for r in check_due_monitors():
    print(' ', r)
"
