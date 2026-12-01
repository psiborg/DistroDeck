# APP.md — DistroDeck

App-specific spec. Shared PWA conventions live in CLAUDE.md.

## Purpose
The reference list of operating systems I follow (Linux, BSD, others, Raspberry Pi images and boot/rescue tools): latest release of each, with direct image download links and checksums. `SOURCES` in `backend/distrodeck/sources.py` is the source of truth. The README catalogue is generated from it (`fetch_distros.py --catalog`).

## Rules
- Target arch: x86_64/amd64 for every group except **Raspberry Pi**, which targets **arm64**. A non-target image is shown only when the project has no target-arch image, and the card notes it.
- When a project offers several desktops or editions, list **all** of them (one download row each, labelled by desktop).
- Entries with no downloadable image (LFS book, Omakub script, Pi-Apps, PiKISS, Ubuntu Touch) still appear, with a note explaining why.
- Never invent download URLs. The one exception is Haiku's fallback, which builds the URL from the published version and says so in the card note.

## Architecture
- **Backend** (`backend/`, Python stdlib only) does all network access. One handler per distro in `sources.py`; generic strategies live in `model.py` and HTTP/parsers in `net.py`. Requests are cached per run, including failures, so shared feeds (Fedora JSON, Ubuntu meta-release, the Pi Imager catalogue) are fetched once.
- `runner.run()` checks concurrently (8 workers), merges with the previous JSON (change tracking, last-known-good on error) and writes `data/distros.json` atomically.
- `server.py` serves the static app and `/api/{distros,status,refresh}`. At most one refresh runs at a time; `/backend`, `/tests` and dotfiles are not served.
- **Frontend** (vanilla ES modules) detects live or static mode via `api/status`. UI prefs and "seen" versions are kept in localStorage (wrapped in try/catch).

## data/distros.json (per entry)
`id, name, group, parent, description, homepage, target_arch, status (ok|partial|manual|error), version, released, downloads[{label,url,arch,size,kind,file,checksum{algo,value,source}}], note, source, error, diagnostics, checked_at, last_ok_at, previous_version, changed_at, stale, fail_streak, failing_since, best_status, degraded_from, degraded_since, duration_ms`

## Health and regression testing
- `runner.track_health` maintains `fail_streak`/`failing_since` (consecutive errors) and `degraded_from`/`degraded_since` (status below `best_status`). A persistently Manual distro is never "degraded".
- `--record` captures each check's responses per thread (`net.Recorder`), including cache hits, failures and `file_exists` results. `tests/test_recorded.py` replays them with the network replaced and diffs status, version, download labels, URLs and hashes.

## Known fragile spots
- Pop!_OS: candidate versions are hard-coded in `POP_VERSIONS`. Add the next one when it ships.
- Page-scraped sites break when their HTML changes, and JS-rendered sites only ever reach "manual".
- Mirror choice (kernel.org, gigenet) can be swapped in `sources.py` if a mirror is slow.
