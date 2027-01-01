#!/bin/bash
set -eu
umask 077
exec /pan1/web/venv/bin/python -IB /pan1/web/tools/mail_tools.py test "$@"
