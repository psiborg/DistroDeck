"""Recorded real-site responses, replayed offline as regression tests.

`python backend/fetch_distros.py --record [ids]` stores, per distro,
tests/fixtures/<id>.json.gz:
    {"id", "recorded_at", "responses": {url: {"text"|"error"}}, "exists": {url: [ok, size]},
     "expected": {"status", "version", "downloads": [[label, url, hash], ...]}}

`tests/test_recorded.py` replays every fixture through the current handler
code and fails if the result differs from "expected". After an intentional
handler change, refresh expectations without touching the network:
    python tests/test_recorded.py --update [ids]
"""
from __future__ import annotations

import gzip
import json
from datetime import datetime, timezone
from pathlib import Path

from . import net
from .net import FetchError

FIXTURE_DIR = Path(__file__).resolve().parents[2] / "tests" / "fixtures"
MAX_RESPONSE = 4_000_000  # chars; larger bodies are truncated (none of the feeds come close)


def snapshot(entry: dict) -> dict:
    """The parts of a check result a regression test should pin down."""
    return {
        "status": entry.get("status"),
        "version": entry.get("version"),
        "downloads": [[d["label"], d["url"], (d.get("checksum") or {}).get("value")]
                      for d in entry.get("downloads") or []],
    }


def path_for(fixture_dir: Path, distro_id: str) -> Path:
    return Path(fixture_dir) / f"{distro_id}.json.gz"


def save(fixture_dir: Path, entry: dict, recorder: net.Recorder) -> Path:
    responses = {}
    for url, r in recorder.responses.items():
        if "text" in r and r["text"] is not None and len(r["text"]) > MAX_RESPONSE:
            r = {"text": r["text"][:MAX_RESPONSE]}
        responses[url] = r
    data = {
        "id": entry["id"],
        "recorded_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "responses": responses,
        "exists": recorder.exists,
        "redirects": recorder.redirects,
        "expected": snapshot(entry),
    }
    p = path_for(fixture_dir, entry["id"])
    p.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(p, "wt", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=0, sort_keys=True)
    return p


def load(path: Path) -> dict:
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return json.load(f)


def write(path: Path, data: dict) -> None:
    with gzip.open(path, "wt", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=0, sort_keys=True)


def all_fixtures(fixture_dir: Path = FIXTURE_DIR) -> list[Path]:
    return sorted(Path(fixture_dir).glob("*.json.gz"))


def replay(source, fixture: dict) -> dict:
    """Run `source` with the network replaced by the recorded responses.
    Anything not recorded fails like an unreachable URL."""
    from . import model, runner  # local: runner imports this module

    responses = fixture.get("responses", {})

    def recorded(url: str) -> str:
        r = responses.get(url)
        if r is None:
            raise FetchError(f"not recorded: {url}")
        if "error" in r:
            raise FetchError(r["error"])
        return r["text"]

    net.clear_cache()
    model.reset_imager_cache()
    original = net._download
    net._download = recorded
    net.REPLAY_EXISTS = {u: tuple(v) for u, v in fixture.get("exists", {}).items()}
    net.REPLAY_REDIRECTS = {u: tuple(v) for u, v in fixture.get("redirects", {}).items()}
    try:
        return runner.check_one(source)
    finally:
        net._download = original
        net.REPLAY_EXISTS = None
        net.REPLAY_REDIRECTS = None
        net.clear_cache()
        model.reset_imager_cache()


def diff(expected: dict, actual: dict) -> list[str]:
    out = []
    for k in ("status", "version"):
        if expected.get(k) != actual.get(k):
            out.append(f"{k}: expected {expected.get(k)!r}, got {actual.get(k)!r}")
    exp = {tuple(d[:2]): d[2] for d in expected.get("downloads", [])}
    act = {tuple(d[:2]): d[2] for d in actual.get("downloads", [])}
    for key in exp.keys() - act.keys():
        out.append(f"missing download: {key[0]} <{key[1]}>")
    for key in act.keys() - exp.keys():
        out.append(f"new download: {key[0]} <{key[1]}>")
    for key in exp.keys() & act.keys():
        if exp[key] != act[key]:
            out.append(f"checksum changed for {key[0]}: {exp[key]} -> {act[key]}")
    if not out and [d[:2] for d in expected.get("downloads", [])] != [d[:2] for d in actual.get("downloads", [])]:
        out.append("download order changed")
    return out
