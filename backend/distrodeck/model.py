"""Result model + generic strategies reused by many handlers."""
from __future__ import annotations

import re
import threading
from dataclasses import dataclass, field
from urllib.parse import unquote, urlparse

from .net import FetchError, get, get_json, highest, page_links

# --------------------------------------------------------------------------- arch

X86_64 = "x86_64"
ARM64 = "arm64"

RX_X86_64 = re.compile(r"(x86[_-]64|amd64|x64(?!\d)|64bit|64-bit|intel|generic)", re.I)
RX_ARM64 = re.compile(r"(aarch64|arm64|armv8|rpi[345]|raspi|pi[345]|64-?bit)", re.I)
RX_OTHER_ARCH = re.compile(r"(i[3-6]86|armhf|armv[67]|armel|ppc64|s390x|riscv|mips|(?<!x)86(?!_64)|32-?bit)", re.I)

FILE_EXT_PC = r"\.(iso|img|img\.xz|img\.gz|iso\.bz2|iso\.xz)$"
FILE_EXT_PI = r"\.(img|img\.xz|img\.gz|img\.zip|zip|7z|tar\.xz)$"

DESKTOPS = {
    "gnome": "GNOME", "kde": "KDE Plasma", "plasma": "KDE Plasma", "xfce": "Xfce",
    "lxde": "LXDE", "lxqt": "LXQt", "mate": "MATE", "cinnamon": "Cinnamon",
    "budgie": "Budgie", "cosmic": "COSMIC", "deepin": "Deepin", "dde": "Deepin",
    "i3": "i3", "sway": "Sway", "hyprland": "Hyprland", "fluxbox": "Fluxbox",
    "standard": "Standard (no desktop)", "dr460nized": "Dr460nized (KDE)",
    "dr460nized-gaming": "Dr460nized Gaming (KDE)", "kde-lite": "KDE Lite",
    "qtile": "Qtile", "wayfire": "Wayfire", "cutefish": "Cutefish",
    "netinst": "Net installer", "trinity": "Trinity", "tde": "Trinity",
    "enlightenment": "Enlightenment", "ukui": "UKUI", "pantheon": "Pantheon",
}


def pretty(token: str) -> str:
    t = token.strip().strip("-_")
    return DESKTOPS.get(t.lower(), t.replace("_", " ").replace("-", " ").title() if t.islower() else t)


# --------------------------------------------------------------------------- result

FILE_KINDS = ("iso", "img", "archive", "exe", "installer", "vm")


def kind_of(url: str) -> str:
    path = unquote(urlparse(url).path).lower()
    if path.endswith("/download"):  # SourceForge
        path = path[: -len("/download")]
    if re.search(r"\.(ova|qcow2|vmdk|vdi|vhdx?|utm)(\.\w+)*$", path) or ".libvirt." in path:
        return "vm"  # virtual-machine image (Whonix)
    if re.search(r"\.iso(\.\w+)?$", path):
        return "iso"
    if re.search(r"\.img(\.\w+)?$", path):
        return "img"
    if re.search(r"\.(zip|7z|tar\.\w+|tgz)$", path):
        return "archive"
    if re.search(r"\.(exe|msi|appimage|deb|dmg)$", path):
        return "installer"
    return "page"


@dataclass
class Download:
    label: str
    url: str
    arch: str | None = X86_64
    size: int | None = None
    kind: str | None = None
    checksum: dict | None = None  # {"algo": "sha256", "value": "...", "source": url-or-feed}
    mirrors: list[str] = field(default_factory=list)  # other URLs serving the same file

    def to_dict(self):
        return {"label": self.label, "url": self.url, "arch": self.arch,
                "size": self.size, "kind": self.kind or kind_of(self.url), "checksum": self.checksum,
                "mirrors": [{"url": u, "host": urlparse(u).hostname or u} for u in self.mirrors],
                "file": unquote(urlparse(self.url).path.rstrip("/").removesuffix("/download").rsplit("/", 1)[-1]) or None}


@dataclass
class Result:
    version: str | None = None
    released: str | None = None
    downloads: list[Download] = field(default_factory=list)
    note: str | None = None
    source: str | None = None  # where the data came from (for transparency)
    diagnostics: list[str] = field(default_factory=list)  # why earlier strategies failed

    def add(self, *dls: Download):
        seen = {d.url for d in self.downloads}
        for d in dls:
            if d.url not in seen:
                self.downloads.append(d)
                seen.add(d.url)
        return self


def filename(url: str) -> str:
    return unquote(urlparse(url).path.rstrip("/").removesuffix("/download").rsplit("/", 1)[-1])


# --------------------------------------------------------------------------- page scan

def page_scan(url: str, *, ext: str = FILE_EXT_PC, arch: str = X86_64,
              include: str | None = None, exclude: str | None = None,
              version_re: str | None = None, label_fn=None) -> Result:
    """Fallback strategy: scrape a download page for direct image links.
    Keeps links for the wanted architecture (or arch-neutral links when the
    page has no arch-specific ones). Works only for server-rendered pages."""
    html = get(url)
    links = page_links(url)
    rx_ext = re.compile(ext, re.I)
    rx_inc = re.compile(include, re.I) if include else None
    rx_exc = re.compile(exclude, re.I) if exclude else None
    cands = []
    for href, text in links:
        name = filename(href)
        if not rx_ext.search(name) and not rx_ext.search(urlparse(href).path):
            continue
        if rx_inc and not (rx_inc.search(name) or rx_inc.search(href)):
            continue
        if rx_exc and (rx_exc.search(name) or rx_exc.search(href)):
            continue
        cands.append((href, text, name))
    if arch is None:  # caller filters architectures itself (include/exclude)
        matching = cands
    else:
        want = RX_X86_64 if arch == X86_64 else RX_ARM64
        matching = [c for c in cands if want.search(c[2]) or want.search(c[0])]
        if not matching:
            matching = [c for c in cands if not RX_OTHER_ARCH.search(c[2])]
    r = Result(source=url)
    for href, text, name in matching:
        label = label_fn(name, text) if label_fn else (text if 3 <= len(text) <= 40 else name)
        r.add(Download(label, href, arch))
    if version_re:
        m = re.search(version_re, html)
        if m:
            r.version = m.group(1)
    if not r.version and r.downloads:
        vs = [m.group(0) for d in r.downloads
              if (m := re.search(r"\d+(?:\.\d+)+[a-z0-9]*|\d{6,8}", filename(d.url)))]
        if vs:
            r.version = highest(vs)
    return r


def first_of(*strategies):
    """Try strategies in order; return the first result with downloads (or the
    best partial one). Raise the last error if every strategy fails."""
    best, errors = None, []
    for i, strat in enumerate(strategies, 1):
        try:
            r = strat()
        except Exception as e:  # noqa: BLE001 - each strategy is best-effort
            errors.append(f"#{i} {type(e).__name__}: {e}")
            continue
        if r.downloads and r.version:
            r.diagnostics = errors + r.diagnostics
            return r
        what = "no version" if r.downloads else "no image links" if r.version else "no version or image links"
        errors.append(f"#{i} {r.source or 'strategy'}: {what} found")
        if best is None or (r.downloads and not best.downloads):
            best = r
    if best is not None:
        if not best.note:
            best.note = "No source gave both a version and a direct image link."
        best.diagnostics = errors
        return best
    raise FetchError(" | ".join(errors) or "No strategy produced a result")


def manual(url: str, note: str) -> Result:
    return Result(note=note, source=url)


# --------------------------------------------------------------------------- Raspberry Pi Imager

IMAGER_URL = "https://downloads.raspberrypi.com/os_list_imagingutility_v4.json"
_imager_lock = threading.Lock()
_imager_items: list[dict] | None = None


def _walk(items, path=()):
    for it in items or []:
        name = it.get("name", "")
        if it.get("subitems"):
            yield from _walk(it["subitems"], path + (name,))
        elif it.get("subitems_url"):
            _imager_urls.append(it["subitems_url"])
            try:
                sub = get_json(it["subitems_url"])
                sub = sub.get("os_list", sub) if isinstance(sub, dict) else sub
                yield from _walk(sub, path + (name,))
            except FetchError:
                continue
        elif it.get("url"):
            yield {**it, "_path": " › ".join(path)}


_imager_urls: list[str] = []


def imager_items() -> list[dict]:
    """Flattened Raspberry Pi Imager catalogue (official + third-party)."""
    global _imager_items
    with _imager_lock:
        if _imager_items is None:
            data = get_json(IMAGER_URL)
            _imager_urls[:] = [IMAGER_URL]
            _imager_items = list(_walk(data.get("os_list", [])))
        else:
            # Built by another check this run: touch the same URLs (cache hits) so
            # a recorder on this thread captures what the catalogue was made from.
            for u in _imager_urls:
                try:
                    get(u)
                except FetchError:
                    pass
        return _imager_items


def reset_imager_cache():
    global _imager_items
    with _imager_lock:
        _imager_items = None
        _imager_urls.clear()


def is_arm64_item(it: dict) -> bool:
    blob = f"{it.get('name','')} {it.get('url','')}"
    if re.search(r"(arm64|aarch64|64-bit|64bit)", blob, re.I):
        return True
    devs = it.get("devices") or []
    return bool(devs) and all("64bit" in d for d in devs)


def imager_pick(name_re: str, *, require_arm64: bool = True) -> Result:
    rx = re.compile(name_re, re.I)
    items = [it for it in imager_items() if rx.search(it.get("name", ""))]
    if not items:
        raise FetchError(f"Not listed in Raspberry Pi Imager: {name_re}")
    arm = [it for it in items if is_arm64_item(it)]
    note = None
    if require_arm64 and not arm:
        note = "No 64-bit image in Raspberry Pi Imager; showing what is listed."
        arm = items
    r = Result(note=note, source=IMAGER_URL)
    for it in arm:
        sha = it.get("image_download_sha256")
        r.add(Download(it["name"], it["url"], ARM64 if is_arm64_item(it) else "armhf",
                       it.get("image_download_size"),
                       checksum={"algo": "sha256", "value": sha.lower(), "source": "Raspberry Pi Imager catalogue"}
                       if sha and len(sha) == 64 else None))
    dates = [it["release_date"] for it in arm if it.get("release_date")]
    r.released = max(dates) if dates else None
    m = None
    for it in arm:
        m = re.search(r"v?(\d+(?:\.\d+)+)", it.get("name", "") + " " + filename(it["url"]))
        if m:
            break
    r.version = m.group(1) if m else r.released
    return r
