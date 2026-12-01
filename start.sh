#!/usr/bin/env sh
# Start DistroDeck on http://127.0.0.1:5003 and open it in the default browser
# Extra arguments are passed to the server, e.g.:  ./start.sh --interval 6 --host 0.0.0.0
cd "$(dirname "$0")" || exit 1

if command -v python3 >/dev/null 2>&1; then
  PY=python3
elif command -v python >/dev/null 2>&1; then
  PY=python
else
  echo "Python 3.9+ is required but was not found." >&2
  exit 1
fi

exec "$PY" backend/server.py --port 5003 --open "$@"
