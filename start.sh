#!/bin/sh
# Start Areopagus on macOS or Linux. Usage: sh start.sh [check|test]
cd "$(dirname "$0")" || exit 1
PY="${PYTHON:-python3}"
command -v "$PY" >/dev/null 2>&1 || { echo "Python 3.10 or later was not found. Set PYTHON to its path."; exit 1; }
case "$1" in
  check) exec "$PY" -I -B -X utf8 team.py check ;;
  test)  exec "$PY" -I -B -X utf8 selftest.py ;;
  *)     exec "$PY" -I -B -X utf8 desk.py ;;
esac
