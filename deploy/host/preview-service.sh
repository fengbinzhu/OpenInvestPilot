#!/bin/bash
set -euo pipefail
umask 077
source /pan1/web/tools/preview-env.sh
case "$1" in
  api)
    export OIP_CHART_DIR="$W/cache/preview-charts"
    exec "$W/venv/bin/python" -IB "$W/tools/ai_tools.py" preview-api >>"$OIP_LOG_DIR/api-console.log" 2>&1 ;;
  worker)
    exec "$W/venv/bin/python" -IB "$W/tools/ai_tools.py" preview-worker >>"$OIP_LOG_DIR/worker-console.log" 2>&1 ;;
  daily)
    export OIP_CHART_DIR="$W/cache/preview-charts"
    exec python -m oip.daily watch >>"$OIP_LOG_DIR/daily-console.log" 2>&1 ;;
  *) exit 2 ;;
esac
