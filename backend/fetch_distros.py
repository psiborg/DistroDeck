#!/usr/bin/env python3
"""Check every distro once and write data/distros.json.

    python backend/fetch_distros.py               # all distros
    python backend/fetch_distros.py ubuntu fedora # just these ids
    python backend/fetch_distros.py --list        # show ids
    python backend/fetch_distros.py --catalog     # regenerate the README catalogue
    python backend/fetch_distros.py --probe URL   # show what a URL returns to this script
    python backend/fetch_distros.py --record kali # also save responses as a test fixture
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from distrodeck.fixtures import FIXTURE_DIR  # noqa: E402
from distrodeck.runner import DATA_FILE, run  # noqa: E402
from distrodeck.sources import SOURCES  # noqa: E402

ICONS = {"ok": "\033[32m●\033[0m", "partial": "\033[33m◐\033[0m",
         "manual": "\033[36m○\033[0m", "error": "\033[31m✕\033[0m"}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ids", nargs="*", help="distro ids to check (default: all)")
    ap.add_argument("--list", action="store_true", help="list distro ids and exit")
    ap.add_argument("--catalog", action="store_true", help="rewrite the Catalogue section of README.md and exit")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--out", type=Path, default=DATA_FILE)
    ap.add_argument("--strict", action="store_true", help="exit 1 if any check errors")
    ap.add_argument("--probe", metavar="URL", help="fetch one URL and print status, headers and a preview")
    ap.add_argument("-q", "--quiet", action="store_true", help="don't print diagnostics")
    ap.add_argument("--record", action="store_true",
                    help="save every response as tests/fixtures/<id>.json.gz for offline regression tests")
    a = ap.parse_args()

    if a.probe:
        return probe(a.probe)

    if a.catalog:
        return write_catalog()
    if a.list:
        for s in SOURCES:
            print(f"{s.id:20} {s.group:14} {s.name}")
        return 0
    unknown = set(a.ids) - {s.id for s in SOURCES}
    if unknown:
        ap.error("unknown id(s): " + ", ".join(sorted(unknown)))

    def show(e):
        tag = ICONS.get(e["status"], "?") if sys.stdout.isatty() else e["status"].upper().ljust(7)
        files = sum(1 for d in e["downloads"] if d.get("kind") != "page")
        extra = (e["error"] if e["status"] == "error"
                 else f"{files} image(s)" if files else "page link only")
        health = ""
        if e.get("fail_streak", 0) > 1:
            health = f"  [failing {e['fail_streak']} runs since {e['failing_since'][:10]}]"
        elif e.get("degraded_from"):
            health = f"  [was {e['degraded_from']} until {e['degraded_since'][:10]}]"
        lines = [f"{tag} {e['name']:26} {str(e.get('version') or '—'):24} {extra}{health}"]
        if not a.quiet and e["status"] != "ok":
            lines += [f"      ↳ {d}" for d in (e.get("diagnostics") or [])]
            if e.get("note"):
                lines.append(f"      note: {e['note']}")
        print("\n".join(lines), flush=True)

    record_dir = FIXTURE_DIR if a.record else None
    data = run(a.ids or None, workers=a.workers, path=a.out, progress=show, record_dir=record_dir)
    s = data["summary"]
    print(f"\nWrote {a.out}  ok={s['ok']} partial={s['partial']} manual={s['manual']} error={s['error']}"
          f"  failing={s.get('failing', 0)} degraded={s.get('degraded', 0)}")
    if record_dir:
        print(f"Recorded fixtures in {record_dir} (replay with: python -m unittest tests.test_recorded)")
    return 1 if a.strict and s["error"] else 0


def catalog_markdown() -> str:
    """Markdown tables of every source, grouped like the dashboard."""
    from distrodeck.sources import DESCRIPTIONS, GROUPS, TARGET_ARCH

    names = {s.id: s.name for s in SOURCES}
    out = [f"{len(SOURCES)} entries.", ""]
    for g in GROUPS:
        rows = [s for s in SOURCES if s.group == g]
        if not rows:
            continue
        arch = "x86-64" if TARGET_ARCH[g] == "x86_64" else TARGET_ARCH[g]
        out += [f"### {g} ({len(rows)} · {arch})", "", "| Name | Description | id |", "|---|---|---|"]
        for s in rows:
            desc = DESCRIPTIONS.get(s.id, "").replace("|", "\\|")
            if s.parent:
                desc += f" *(add-on for {names.get(s.parent, s.parent)})*"
            out.append(f"| [{s.name}]({s.homepage}) | {desc} | `{s.id}` |")
        out.append("")
    return "\n".join(out).rstrip() + "\n"


def write_catalog() -> int:
    import re
    readme = Path(__file__).resolve().parents[1] / "README.md"
    text = readme.read_text(encoding="utf-8")
    start, end = "<!-- catalog:start -->", "<!-- catalog:end -->"
    if start not in text or end not in text:
        print(f"{readme}: add {start} and {end} markers where the catalogue should go")
        return 1
    new = re.sub(re.escape(start) + r".*?" + re.escape(end),
                 lambda _m: f"{start}\n{catalog_markdown()}{end}", text, flags=re.S)
    readme.write_text(new, encoding="utf-8")
    print(f"Updated catalogue in {readme} ({len(SOURCES)} entries)")
    return 0


def probe(url: str) -> int:
    """Fetch a URL exactly as the checker does, but show the raw response."""
    import gzip
    import urllib.error
    import urllib.request
    from distrodeck.net import TIMEOUT, USER_AGENT

    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept-Encoding": "gzip"})
    try:
        resp = urllib.request.urlopen(req, timeout=TIMEOUT)
    except urllib.error.HTTPError as e:
        resp = e
    except Exception as e:  # noqa: BLE001
        print(f"FAILED: {type(e).__name__}: {e}")
        return 1
    body = resp.read() or b""
    if resp.headers.get("Content-Encoding") == "gzip":
        body = gzip.decompress(body)
    print(f"HTTP {resp.status if hasattr(resp, 'status') else resp.code}  {resp.geturl()}")
    for k in ("Content-Type", "Content-Length", "Server", "Location", "cf-ray", "Retry-After"):
        if resp.headers.get(k):
            print(f"{k}: {resp.headers[k]}")
    text = body.decode("utf-8", "replace")
    print(f"\n--- {len(body)} bytes; first 1500 chars ---\n{text[:1500]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
