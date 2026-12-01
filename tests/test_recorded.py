"""Replay recorded real-site responses (tests/fixtures/*.json.gz) through the
current handlers and compare with what was recorded.

    python -m unittest tests.test_recorded          # part of the normal test run
    python tests/test_recorded.py --update          # accept current output as expected
    python tests/test_recorded.py --update ubuntu   # …for specific ids only

Create or refresh fixtures from the live sites with:
    python backend/fetch_distros.py --record [ids]
"""
import argparse
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from distrodeck import fixtures  # noqa: E402
from distrodeck.sources import SOURCES  # noqa: E402

BY_ID = {s.id: s for s in SOURCES}


class RecordedResponses(unittest.TestCase):
    def test_replay_matches_recording(self):
        paths = fixtures.all_fixtures()
        if not paths:
            self.skipTest("no recorded fixtures yet (run fetch_distros.py --record)")
        for p in paths:
            fx = fixtures.load(p)
            with self.subTest(fx["id"]):
                src = BY_ID.get(fx["id"])
                if src is None:
                    self.fail(f"{p.name}: no source with id {fx['id']!r} (delete the fixture?)")
                got = fixtures.snapshot(fixtures.replay(src, fx))
                problems = fixtures.diff(fx["expected"], got)
                self.assertFalse(problems, f"{fx['id']} (recorded {fx['recorded_at']}):\n  " + "\n  ".join(problems))


def update(ids):
    for p in fixtures.all_fixtures():
        fx = fixtures.load(p)
        if ids and fx["id"] not in ids:
            continue
        src = BY_ID.get(fx["id"])
        if src is None:
            print(f"skip {p.name}: unknown id")
            continue
        got = fixtures.snapshot(fixtures.replay(src, fx))
        problems = fixtures.diff(fx["expected"], got)
        if problems:
            fx["expected"] = got
            fixtures.write(p, fx)
            print(f"updated {fx['id']}:\n  " + "\n  ".join(problems))
        else:
            print(f"unchanged {fx['id']}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--update", action="store_true", help="rewrite expected results from current handler output")
    ap.add_argument("ids", nargs="*")
    a = ap.parse_args()
    if a.update:
        update(set(a.ids))
    else:
        unittest.main(argv=[sys.argv[0], "-v"])
