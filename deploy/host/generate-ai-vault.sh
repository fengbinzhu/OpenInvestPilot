#!/bin/bash
set -eu
umask 077
if [ "$#" -ne 0 ]; then
  printf '%s\n' '此脚本不接受参数。' >&2
  exit 2
fi
exec /pan1/web/venv/bin/python -IB /pan1/web/tools/ai_tools.py generate
