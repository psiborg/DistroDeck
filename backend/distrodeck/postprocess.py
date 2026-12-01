"""Clean-ups applied to every check's downloads, after checksums are attached.

1. arch:    a file named …arm64… / …aarch64… is ARM64 even if the handler
            assumed x86-64 (Vanilla OS, Omarchy publish both side by side).
2. labels:  scraped link text such as "Download", "Mirror 3" or "288 MB" is
            replaced by the file name, which actually says what the file is.
3. mirrors: the same file (same name and type, no conflicting checksum) offered
            from several hosts becomes ONE download with a `mirrors` list.
"""
from __future__ import annotations

import re
from urllib.parse import unquote, urlparse

from .model import ARM64, X86_64, Download, kind_of

_ARM64_NAME = re.compile(r"(?i)(aarch64|arm64)")
_GENERIC_LABEL = re.compile(
    r"(?i)^\s*(download( now| iso| image| here)?|direct download|mirror( ?\d+)?|link( ?\d+)?|here|get( it)?|"
    r"click here|iso|image|\d+(\.\d+)?\s*(b|kb|mb|gb|gib|mib)|.*:\s*download)\s*$")
_FILE_KINDS = ("iso", "img", "archive", "installer", "vm")


def file_name(url: str) -> str:
    return unquote(urlparse(url).path.rstrip("/").removesuffix("/download").rsplit("/", 1)[-1])


def fix_arch(d: Download) -> None:
    if d.arch == X86_64 and _ARM64_NAME.search(file_name(d.url)):
        d.arch = ARM64


def fix_label(d: Download) -> None:
    if (d.kind or kind_of(d.url)) in _FILE_KINDS and _GENERIC_LABEL.match(d.label or ""):
        d.label = file_name(d.url) or d.label


def group_mirrors(downloads: list[Download]) -> list[Download]:
    """Merge downloads of the same file from different hosts. The first one found
    stays primary (handlers list the official source first); https wins over http."""
    out: list[Download] = []
    by_key: dict[tuple, Download] = {}
    for d in downloads:
        kind = d.kind or kind_of(d.url)
        name = file_name(d.url)
        if kind not in _FILE_KINDS or not name:
            out.append(d)
            continue
        key = (name.lower(), kind, d.arch)
        prim = by_key.get(key)
        same_bytes = prim is not None and (
            not prim.checksum or not d.checksum or prim.checksum["value"] == d.checksum["value"])
        if prim is None or not same_bytes or d.url in (prim.url, *prim.mirrors):
            if prim is None or not same_bytes:
                by_key.setdefault(key, d)
                out.append(d)
            continue
        if urlparse(prim.url).scheme == "http" and urlparse(d.url).scheme == "https":
            prim.mirrors.insert(0, prim.url)
            prim.url = d.url
        else:
            prim.mirrors.append(d.url)
        prim.size = prim.size or d.size
        prim.checksum = prim.checksum or d.checksum
    return out


def normalize(downloads: list[Download]) -> list[Download]:
    for d in downloads:
        fix_arch(d)
        fix_label(d)
    return group_mirrors(downloads)
