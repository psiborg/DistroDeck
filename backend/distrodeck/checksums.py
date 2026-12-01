"""Attach published SHA-256/SHA-512 checksums to downloads.

Handlers set `Download.checksum` themselves when their feed carries a hash
(Fedora, Alpine, Tails, Pop!_OS, GitHub assets, Pi Imager). For everything else
`attach_checksums()` looks in the download's folder listing for a checksum file:
  • per-file:   <name>.sha256 / .sha256sum / .sha512 / .DIGESTS
  • folder-wide: SHA256SUMS, sha256sum.txt, CHECKSUM, SHA256, CHECKSUM.SHA256-*,
                 *-CHECKSUM, *hashes*.txt …
Formats understood: GNU (`<hex>  name`, `<hex> *name`), BSD
(`SHA256 (name) = <hex>`) and a bare hash in a single-file checksum.
Only SHA-256 and SHA-512 are reported (MD5/SHA-1 are not worth showing).
"""
from __future__ import annotations

import re
from urllib.parse import unquote, urlparse

from .net import FetchError, get, listing

_HEX_ALGO = {64: "sha256", 128: "sha512"}
_GNU = re.compile(r"^([0-9a-fA-F]{64}|[0-9a-fA-F]{128})\s+\*?(?:\./)?(\S.*?)\s*$")
_BSD = re.compile(r"^(SHA256|SHA512)\s*\((?:\./)?(.+?)\)\s*=\s*([0-9a-fA-F]+)\s*$", re.I)
_BARE = re.compile(r"^\s*([0-9a-fA-F]{64}|[0-9a-fA-F]{128})\s*$")

_SUMS_FILE = re.compile(
    r"(?i)^(sha(256|512)sums?(\.txt)?|sha(256|512)|checksums?(\.txt)?|checksum\.sha(256|512)[-.].*"
    r"|.*-checksum|.*hashes.*\.txt|.*sha256sums?.*\.txt|.*checksums?.*\.sha(256|512))$")
_SIG = re.compile(r"(?i)\.(asc|sig|gpg|sign)$")
_PER_FILE_EXT = (".sha256", ".sha256sum", ".sha256sums", ".sha512", ".sha512sum", ".sha512sums",
                 ".digests", ".checksum")  # any case

# Hosts without browsable folders (or where the hash comes from the handler).
_SKIP_HOSTS = ("github.com", "githubusercontent.com", "sourceforge.net", "api.", "download.bazzite.gg",
               "downloads.raspberrypi.com")
MAX_FOLDERS = 6


def _prefer(old: tuple[str, str] | None, new: tuple[str, str]) -> tuple[str, str]:
    """Keep SHA-256 when a file lists several algorithms (it's what most tools show)."""
    if old is None or (old[0] != "sha256" and new[0] == "sha256"):
        return new
    return old


def parse_checksums(text: str, default_name: str | None = None) -> dict[str, tuple[str, str]]:
    """Map file name -> (algo, hex). `default_name` names a bare hash, and is also
    mapped when a single-entry file names the file differently (openSUSE's
    *-Current.iso.sha256 lists the snapshot file name)."""
    out: dict[str, tuple[str, str]] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", "-----", "Hash:")):
            continue
        m = _BSD.match(line)
        if m and len(m.group(3)) in _HEX_ALGO:
            name = m.group(2).rsplit("/", 1)[-1]
            out[name] = _prefer(out.get(name), (m.group(1).lower(), m.group(3).lower()))
            continue
        m = _GNU.match(line)
        if m:
            name = m.group(2).rsplit("/", 1)[-1]
            out[name] = _prefer(out.get(name), (_HEX_ALGO[len(m.group(1))], m.group(1).lower()))
            continue
        m = _BARE.match(line)
        if m and default_name:
            out[default_name] = _prefer(out.get(default_name), (_HEX_ALGO[len(m.group(1))], m.group(1).lower()))
    if default_name and default_name not in out and len(out) == 1:
        out[default_name] = next(iter(out.values()))
    return out


def checksum(algo: str, value: str, source: str) -> dict:
    return {"algo": algo.lower(), "value": value.lower(), "source": source}


def from_digest(digest: str | None, source: str) -> dict | None:
    """GitHub asset digests look like 'sha256:<hex>'."""
    if digest and ":" in digest:
        algo, value = digest.split(":", 1)
        if algo.lower() in ("sha256", "sha512") and re.fullmatch(r"[0-9a-fA-F]+", value):
            return checksum(algo, value, source)
    return None


def _filename(url: str) -> str:
    return unquote(urlparse(url).path.rsplit("/", 1)[-1])


def _rank(name: str) -> int:
    n = name.lower()
    return 0 if "256" in n else 1 if "512" not in n else 2


def attach_checksums(downloads, file_kinds=("iso", "img", "archive", "vm")) -> list[str]:
    """Fill in `checksum` on downloads that lack one. Returns diagnostics."""
    from .model import kind_of  # local import: model imports nothing from here

    notes: list[str] = []
    folders: dict[str, list] = {}
    for d in downloads:
        if d.checksum or (d.kind or kind_of(d.url)) not in file_kinds:
            continue
        host = urlparse(d.url).hostname or ""
        if any(h in host for h in _SKIP_HOSTS):
            continue
        folders.setdefault(d.url.rsplit("/", 1)[0] + "/", []).append(d)

    for folder, ds in list(folders.items())[:MAX_FOLDERS]:
        try:
            entries = {n: u for n, u, is_dir in listing(folder) if not is_dir}
        except FetchError as e:
            notes.append(f"checksums: no listing for {folder} ({e})")
            continue
        table: dict[str, tuple[str, str, str]] = {}

        lower = {n.lower(): n for n in entries}
        for d in ds:  # exact per-file checksum files first (x.iso.sha256, x.iso.SHA256SUM, …)
            fn = _filename(d.url)
            for ext in _PER_FILE_EXT:
                name = lower.get((fn + ext).lower())
                if not name:
                    continue
                try:
                    found = parse_checksums(get(entries[name]), default_name=fn)
                except FetchError:
                    continue
                if fn in found:
                    table[fn] = (*found[fn], entries[name])
                    break

        missing = {_filename(d.url) for d in ds} - set(table)
        sums = sorted((n for n in entries if _SUMS_FILE.match(n) and not _SIG.search(n)), key=_rank)
        for name in sums[:4]:
            if not missing:
                break
            try:
                found = parse_checksums(get(entries[name]))
            except FetchError:
                continue
            for fn in list(missing):
                if fn in found:
                    table[fn] = (*found[fn], entries[name])
                    missing.discard(fn)

        for d in ds:
            hit = table.get(_filename(d.url))
            if hit:
                d.checksum = checksum(hit[0], hit[1], hit[2])
        if missing:
            notes.append(f"checksums: none published for {', '.join(sorted(missing))}")
    return notes
