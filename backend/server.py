#!/usr/bin/env python3
"""DistroDeck server: serves the dashboard and runs checks on demand.

    python backend/server.py                     # http://127.0.0.1:8080
    python backend/server.py --port 9000 --interval 6   # auto-refresh every 6 h
    python backend/server.py --host 0.0.0.0      # expose on your LAN

API
    GET  /api/distros         current data (same as data/distros.json)
    GET  /api/status          refresh progress
    POST /api/refresh         body (optional): {"ids": ["ubuntu", "fedora"]}
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
import time
import webbrowser
from functools import partial
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from distrodeck import __version__  # noqa: E402
from distrodeck.runner import DATA_FILE, ROOT, load, now_iso, run  # noqa: E402
from distrodeck.sources import SOURCES  # noqa: E402


class Refresher:
    """Runs at most one refresh at a time in a background thread."""

    def __init__(self):
        self.lock = threading.Lock()
        self.state = {"running": False, "total": 0, "done": 0, "current": [], "started_at": None,
                      "finished_at": None, "last_error": None}

    def snapshot(self) -> dict:
        with self.lock:
            return dict(self.state, server=f"DistroDeck {__version__}")

    def start(self, ids=None) -> bool:
        with self.lock:
            if self.state["running"]:
                return False
            total = len(ids) if ids else len(SOURCES)
            self.state.update(running=True, total=total, done=0, current=[], started_at=now_iso(),
                              finished_at=None, last_error=None)
        threading.Thread(target=self._work, args=(ids,), daemon=True).start()
        return True

    def _progress(self, entry):
        with self.lock:
            self.state["done"] += 1
            self.state["current"] = (self.state["current"] + [entry["name"]])[-5:]

    def _work(self, ids):
        try:
            run(ids, progress=self._progress)
        except Exception as e:  # noqa: BLE001
            with self.lock:
                self.state["last_error"] = f"{type(e).__name__}: {e}"
        finally:
            with self.lock:
                self.state.update(running=False, finished_at=now_iso())


REFRESHER = Refresher()
PRIVATE = ("/backend", "/tests", "/.github")


class Handler(SimpleHTTPRequestHandler):
    server_version = f"DistroDeck/{__version__}"

    def log_message(self, fmt, *args):
        if "/api/" in (self.path or ""):
            sys.stderr.write(f"[{self.log_date_time_string()}] {fmt % args}\n")

    def end_headers(self):
        if self.path.startswith("/api/") or self.path.endswith((".json", "sw.js")):
            self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def _json(self, obj, status=HTTPStatus.OK):
        body = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/api/status":
            return self._json(REFRESHER.snapshot())
        if path == "/api/distros":
            data = load()
            if data is None:
                return self._json({"error": "No data yet. POST /api/refresh to run the first check."},
                                  HTTPStatus.NOT_FOUND)
            return self._json(data)
        if path == "/api/sources":
            return self._json([{"id": s.id, "name": s.name, "group": s.group} for s in SOURCES])
        if path.startswith(PRIVATE) or "/." in path:
            return self._json({"error": "Not found"}, HTTPStatus.NOT_FOUND)
        return super().do_GET()

    def do_POST(self):
        if self.path.split("?")[0] != "/api/refresh":
            return self._json({"error": "Not found"}, HTTPStatus.NOT_FOUND)
        ids = None
        length = int(self.headers.get("Content-Length") or 0)
        if length:
            try:
                ids = json.loads(self.rfile.read(min(length, 65536))).get("ids") or None
            except (json.JSONDecodeError, AttributeError):
                return self._json({"error": "Body must be JSON like {\"ids\": [...]}"}, HTTPStatus.BAD_REQUEST)
            known = {s.id for s in SOURCES}
            if ids and (not isinstance(ids, list) or not set(ids) <= known):
                return self._json({"error": "Unknown ids", "known": sorted(known)}, HTTPStatus.BAD_REQUEST)
        started = REFRESHER.start(ids)
        return self._json({"started": started, **REFRESHER.snapshot()},
                          HTTPStatus.ACCEPTED if started else HTTPStatus.CONFLICT)


def scheduler(hours: float):
    while True:
        time.sleep(hours * 3600)
        REFRESHER.start()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--interval", type=float, default=0, help="auto-refresh every N hours (0 = off)")
    ap.add_argument("--no-initial", action="store_true", help="don't refresh on start when data is missing")
    ap.add_argument("--open", action="store_true", help="open the dashboard in the default browser")
    a = ap.parse_args()

    if not DATA_FILE.exists() and not a.no_initial:
        REFRESHER.start()
    if a.interval > 0:
        threading.Thread(target=scheduler, args=(a.interval,), daemon=True).start()

    httpd = ThreadingHTTPServer((a.host, a.port), partial(Handler, directory=str(ROOT)))
    print(f"DistroDeck on http://{a.host}:{a.port}  (data: {DATA_FILE.relative_to(ROOT)})")
    if a.open:
        # The socket is already bound, so the page will load; open after serve_forever starts.
        host = "127.0.0.1" if a.host in ("0.0.0.0", "::", "") else a.host
        url = f"http://{host}:{a.port}/"
        threading.Timer(0.4, lambda: webbrowser.open(url) or print(f"Open {url} in your browser")).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nbye")


if __name__ == "__main__":
    main()
