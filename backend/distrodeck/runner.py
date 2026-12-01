"""Run the checks concurrently and produce data/distros.json."""
from __future__ import annotations

import json
import os
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable

from . import __version__, fixtures, net
from .checksums import attach_checksums
from .postprocess import normalize
from .model import FILE_KINDS, Download, Result, reset_imager_cache
from .net import clear_cache
from .sources import DESCRIPTIONS, GROUPS, SOURCES, TARGET_ARCH, Source

ROOT = Path(__file__).resolve().parents[2]
DATA_FILE = ROOT / "data" / "distros.json"


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def status_of(r: Result) -> str:
    files = [d for d in r.downloads if (d.kind or d.to_dict()["kind"]) in FILE_KINDS]
    if r.version and files:
        return "ok"
    if r.version or files:
        return "partial"
    return "manual"  # only a page link to follow by hand


def check_one(src: Source, recorder=None) -> dict:
    """Run one handler (and checksum lookup). With `recorder` set, every HTTP
    response is captured on this thread for an offline fixture."""
    t0 = time.monotonic()
    entry = {
        "id": src.id, "name": src.name, "group": src.group, "parent": src.parent,
        "description": DESCRIPTIONS.get(src.id),
        "homepage": src.homepage, "target_arch": TARGET_ARCH[src.group],
        "checked_at": now_iso(),
    }
    if recorder is not None:
        net._tls.recorder = recorder
    try:
        r = src.check()
        if not r.downloads:
            r.downloads.append(Download("Download page", src.homepage, None, kind="page"))
        try:
            r.diagnostics += attach_checksums(r.downloads)
        except Exception as e:  # noqa: BLE001 - checksums are a bonus, never fatal
            r.diagnostics.append(f"checksums: {type(e).__name__}: {e}")
        r.downloads = normalize(r.downloads)  # arch from file name, real labels, mirrors
        has_file = any((d.kind or d.to_dict()["kind"]) in FILE_KINDS for d in r.downloads)
        if r.version and not has_file and not r.note:
            r.note = "Version found, but no direct image link; use the download page."
        entry.update({
            "status": status_of(r), "version": r.version, "released": r.released,
            "downloads": [d.to_dict() for d in r.downloads], "note": r.note,
            "source": r.source, "error": None, "diagnostics": r.diagnostics or None,
        })
    except Exception as e:  # noqa: BLE001 - one bad site must not stop the run
        entry.update({"status": "error", "version": None, "released": None,
                      "downloads": [Download("Download page", src.homepage, None, kind="page").to_dict()],
                      "note": None, "source": None, "diagnostics": None,
                      "error": f"{type(e).__name__}: {e}"[:600]})
    finally:
        if recorder is not None:
            net.stop_recording()
    entry["duration_ms"] = int((time.monotonic() - t0) * 1000)
    return entry


RANK = {"error": 0, "manual": 1, "partial": 2, "ok": 3}


def track_health(entry: dict, prev: dict | None) -> dict:
    """Two signals that a handler needs attention:
    • fail_streak / failing_since – consecutive runs ending in an error
    • degraded_from / degraded_since – the status slipped below what this distro
      used to reach (e.g. ok -> manual). That usually means the site changed and
      a fallback quietly took over."""
    prev = prev or {}
    now, status = entry["checked_at"], entry["status"]
    if status == "error":
        streak = prev.get("fail_streak", 0) + 1 if prev.get("status") == "error" else 1
        entry["fail_streak"] = streak
        entry["failing_since"] = (prev.get("failing_since") or now) if streak > 1 else now
        # an error says nothing new about the success level: carry it over
        for k in ("best_status", "degraded_from", "degraded_since"):
            entry[k] = prev.get(k)
        return entry
    entry["fail_streak"], entry["failing_since"] = 0, None
    baseline = prev.get("degraded_from") or prev.get("best_status")
    if baseline and RANK[status] < RANK[baseline]:
        entry["degraded_from"] = baseline
        entry["degraded_since"] = prev.get("degraded_since") or now
        entry["best_status"] = baseline
    else:
        entry["degraded_from"] = entry["degraded_since"] = None
        entry["best_status"] = status
    return entry


def merge_previous(entry: dict, prev: dict | None) -> dict:
    """Track version changes and health, and keep last-known-good data on error."""
    track_health(entry, prev)
    if not prev:
        entry.update(previous_version=None, changed_at=None, stale=False)
        return entry
    if entry["status"] == "error" and prev.get("version"):
        err = entry["error"]
        entry.update({k: prev.get(k) for k in ("version", "released", "downloads", "note", "source",
                                                 "previous_version", "changed_at")})
        entry.update(status="error", error=err, stale=True,
                     last_ok_at=prev.get("last_ok_at") or prev.get("checked_at"))
        return entry
    entry["stale"] = False
    if entry["status"] != "error":
        entry["last_ok_at"] = entry["checked_at"]
    old, new = prev.get("version"), entry.get("version")
    if old and new and old != new:
        entry.update(previous_version=old, changed_at=entry["checked_at"])
    else:
        entry.update(previous_version=prev.get("previous_version"), changed_at=prev.get("changed_at"))
    return entry


def load(path: Path = DATA_FILE) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def write_atomic(data: dict, path: Path = DATA_FILE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".distros-", suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, path)


def run(ids: Iterable[str] | None = None, *, workers: int = 8, path: Path = DATA_FILE,
        progress: Callable[[dict], None] | None = None, sources: list[Source] | None = None,
        record_dir: Path | None = None) -> dict:
    """Check all (or selected) sources and write the merged JSON file."""
    clear_cache()
    reset_imager_cache()
    sources = sources or SOURCES
    wanted = set(ids) if ids else None
    todo = [s for s in sources if wanted is None or s.id in wanted]
    previous = load(path) or {}
    prev_by_id = {d["id"]: d for d in previous.get("distros", [])}
    results: dict[str, dict] = {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        recorders = {s.id: (net.Recorder() if record_dir else None) for s in todo}
        futs = {pool.submit(check_one, s, recorders[s.id]): s for s in todo}
        for fut in as_completed(futs):
            raw = fut.result()
            if record_dir:
                fixtures.save(record_dir, raw, recorders[raw["id"]])
            e = merge_previous(raw, prev_by_id.get(futs[fut].id))
            results[e["id"]] = e
            if progress:
                progress(e)
    # keep untouched entries when only some ids were refreshed
    distros = [results.get(s.id) or prev_by_id.get(s.id) for s in sources]
    distros = [d for d in distros if d]
    data = {
        "generated_at": now_iso(),
        "generator": f"DistroDeck backend {__version__}",
        "groups": GROUPS,
        "summary": {**{k: sum(1 for d in distros if d["status"] == k)
                       for k in ("ok", "partial", "manual", "error")},
                    "failing": sum(1 for d in distros if d.get("fail_streak")),
                    "degraded": sum(1 for d in distros if d.get("degraded_from"))},
        "distros": distros,
    }
    write_atomic(data, path)
    return data
