"""The DistroDeck catalogue: one handler per tracked distro (SOURCES is the source of truth).

Each handler returns a `Result`. Preference order for data sources:
  1. an official machine-readable feed (JSON/YAML/RSS/API)
  2. a mirror directory listing
  3. GitHub / SourceForge releases
  4. scraping the download page (`page_scan`) – fragile, last resort
  5. `manual(...)` – no direct image; the dashboard links the page

PC entries want x86_64/amd64; Raspberry Pi entries want arm64.
To add a distro: write a function and register it in SOURCES at the bottom.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable

from .checksums import checksum, from_digest, parse_checksums
from .model import (ARM64, FILE_EXT_PI, X86_64, Download, Result, filename,
                    first_of, imager_pick, manual, page_scan, pretty)
from .net import (FetchError, dir_files, file_exists, get, get_json, page_links, resolve, gh_assets, gh_latest_commit,
                  gh_latest_tag, gh_release, highest, latest_dir, listing,
                  parse_sf_rss, parse_simple_yaml_list, sf_best_release,
                  sf_feed_urls, sf_files, vkey)


def _gh_sum(asset: dict) -> dict | None:
    return from_digest(asset.get("digest"), "GitHub release digest")


def _sha(value: str | None, source: str) -> dict | None:
    """A hash straight from a project's feed (length decides SHA-256 vs SHA-512)."""
    v = (value or "").strip().lower().removeprefix("sha256:").removeprefix("sha512:")
    algo = {64: "sha256", 128: "sha512"}.get(len(v))
    return checksum(algo, v, source) if algo and re.fullmatch(r"[0-9a-f]+", v) else None


def _gh_version(rel: dict) -> str:
    return (rel.get("tag_name") or rel.get("name") or "").lstrip("vV") or None


def _date(s: str | None) -> str | None:
    return s[:10] if s else None


def _sf_note(files) -> str | None:
    if files and files[0].get("fallback"):
        return "SourceForge RSS feed unavailable; showing the project's default download only."
    return None


# Release token in a filename: 2025.11.20 / 2025-11-20 / 20251120 / 251120 / 23.6 / 11.0.2
_SF_TOKEN = re.compile(r"(?<!\d)(?<!\d\.)(\d{4}[.-]\d{2}[.-]\d{2}|\d{8}|\d{6}|\d+(?:\.\d+)+)(?!\d|\.\d)")
_SF_NOT_PC = re.compile(r"(i[3-6]86|aarch64|arm64|armhf|armv\d|riscv|ppc64)", re.I)
_SF_NOISE = re.compile(r"(?i)^(linux|zen|lts|x86[_-]?64|amd64|x64|64bit|64-bit|iso|live|release|final|stable)$")


def _sf_edition(name: str, project_words: set[str]) -> str:
    """'garuda-dr460nized-gaming-linux-zen-251010.iso' -> 'dr460nized-gaming'."""
    stem = re.sub(r"(?i)\.iso$", "", name)
    stem = _SF_TOKEN.sub(" ", stem)
    words = [w for w in re.split(r"[-_ ]+", stem)
             if w and not _SF_NOISE.match(w) and w.lower() not in project_words]
    return "-".join(words)


def _sf_isos(project: str, path: str, rx_inc) -> list[dict]:
    """x86-64 ISO entries for a project, newest first. The default feed holds only
    the most recent files, so when it has no ISO (a project with lots of newer
    non-ISO uploads) try the longer feed, then SourceForge's default download."""
    def keep(items):
        return [f for f in items
                if re.search(r"\.iso$", f["name"], re.I) and not _SF_NOT_PC.search(f["name"])
                and (not rx_inc or rx_inc.search(f["path"]))]
    tried = []
    files = keep(sf_files(project, path))
    if files:
        return files
    tried.append("default feed")
    long_url = sf_feed_urls(project, path)[-1]
    try:
        files = keep(parse_sf_rss(get(long_url), project))
    except FetchError:
        files = []
    if files:
        return files
    tried.append("feed with limit=100")
    try:
        files = keep(sf_best_release(project))
    except FetchError:
        files = []
    if files:
        return files
    tried.append("best_release.json")
    raise FetchError(f"No x86-64 ISOs in sourceforge.net/projects/{project} (tried {', '.join(tried)})")


def sf_latest(project: str, *, path: str = "/", include: str | None = None,
              product: str = "", default_label: str = "ISO", group: str = "release") -> Result:
    """Newest x86-64 ISO(s) of a SourceForge project, one row per edition.

    group="release": the newest ISO sets the release; every ISO with the same
        version/date token (or in the same folder, when names have no token)
        belongs to it. Right for projects that build all editions together.
    group="edition": the newest ISO of *each* edition, even if editions were
        built on different dates (CachyOS desktop vs handheld)."""
    rx_inc = re.compile(include, re.I) if include else None
    files = _sf_isos(project, path, rx_inc)
    token = lambda f: (m.group(1) if (m := _SF_TOKEN.search(f["name"])) else None)  # noqa: E731
    folder = lambda f: f["path"].rsplit("/", 1)[0]  # noqa: E731
    words = {w.lower() for w in re.split(r"[-_ ]+", project + " " + product) if w}
    edition = lambda f: _sf_edition(f["name"], words)  # noqa: E731

    newest = files[0]
    tok = token(newest)
    if group == "edition":
        release, seen = [], set()
        for f in files:  # newest first, so the first file per edition wins
            if edition(f) not in seen:
                seen.add(edition(f))
                release.append(f)
    else:
        release = [f for f in files if (token(f) == tok if tok else folder(f) == folder(newest))]
    if not tok:  # version may live in the folder name instead, e.g. /11.0/Wubuntu.iso
        m = _SF_TOKEN.search(folder(newest))
        tok = m.group(1) if m else None

    mixed = len({token(f) for f in release}) > 1
    r = Result(tok, source=f"sourceforge.net/projects/{project}", note=_sf_note(files))
    for f in release:
        ed = edition(f)
        label = pretty(ed) if ed else default_label
        if mixed and token(f):
            label += f" · {token(f)}"
        r.add(Download(label, f["url"]))
    dates = [f["date"] for f in release if f.get("date")]
    r.released = max(dates) if dates else None
    if tok and re.fullmatch(r"\d{6}", tok) and not r.released:  # YYMMDD build stamp
        r.released = f"20{tok[:2]}-{tok[2:4]}-{tok[4:6]}"
    return r


def _best_version_files(files, ver_group=1):
    """Keep only files carrying the highest version captured by `ver_group`."""
    if not files:
        return None, []
    top = highest([m.group(ver_group) for _n, _u, m in files])
    return top, [f for f in files if f[2].group(ver_group) == top]


# =========================================================================== Arch-based

def arch():
    j = get_json("https://archlinux.org/releng/releases/json/")
    rel = next(r for r in j["releases"] if r.get("available"))
    v = rel["version"]
    return Result(v, _date(rel.get("release_date")), [
        Download("Live ISO", f"https://geo.mirror.pkgbuild.com/iso/{v}/archlinux-{v}-x86_64.iso"),
        Download("Bootstrap tarball", f"https://geo.mirror.pkgbuild.com/iso/{v}/archlinux-bootstrap-{v}-x86_64.tar.zst"),
    ], source="archlinux.org/releng/releases/json")


def blendos():
    return first_of(lambda: page_scan("https://blendos.co/download/"),
                    lambda: page_scan("https://blendos.co/"))


def cachyos():
    def mirror():
        out = Result(source="iso.cachyos.org")
        for edition in ("desktop", "handheld"):
            try:
                d, url = latest_dir(f"https://iso.cachyos.org/{edition}/", r"\d{6}")
            except FetchError:
                continue
            for n, u, _m in dir_files(url, r"\.iso$"):
                out.add(Download(f"{edition.title()} edition", u))
            out.version = max(out.version or "", d)
        return out
    return first_of(lambda: sf_latest("cachyos-arch", path="/gui-installer", product="cachyos", group="edition"), mirror,
                    lambda: page_scan("https://cachyos.org/download/"))


def endeavouros():
    def mirror():
        files = dir_files("https://mirrors.gigenet.com/endeavouros/iso/",
                          r"^EndeavourOS_([\w-]+?)-(\d{4}\.\d{2}\.\d{2})\.iso$")
        if not files:
            raise FetchError("No ISOs on mirror")
        n, u, m = max(files, key=lambda f: f[2].group(2))
        return Result(m.group(1).replace("-", " "), m.group(2).replace(".", "-"),
                      [Download("Live ISO (KDE Plasma default; installer offers others)", u)],
                      source="mirrors.gigenet.com/endeavouros")
    return first_of(mirror, lambda: page_scan("https://endeavouros.com/"))


def garuda():
    def mirror():
        base = "https://iso.builds.garudalinux.org/iso/latest/garuda/"
        r = Result(source=base)
        vers = []
        for name, url, is_dir in listing(base):
            if not is_dir:
                continue
            for n, u, m in dir_files(url, r"^garuda-.*?(\d{6})\.iso$"):
                r.add(Download(pretty(name), u))
                vers.append(m.group(1))
        if not r.downloads:
            raise FetchError("No Garuda ISOs found")
        r.version = max(vers)
        r.released = f"20{r.version[:2]}-{r.version[2:4]}-{r.version[4:6]}"
        return r
    return first_of(lambda: sf_latest("garuda-linux", product="garuda"), mirror,
                    lambda: page_scan("https://garudalinux.org/editions"))


def mainstream():
    return first_of(lambda: sf_latest("mainstreamos", product="mainstream mainstreamos"),
                    lambda: page_scan("https://mainstreamos.org/download/"),
                    lambda: page_scan("https://mainstreamos.org/"))


def manjaro():
    def feed():
        j = get_json("https://gitlab.manjaro.org/web/iso-info/-/raw/master/file-info.json")
        r = Result(source="gitlab.manjaro.org/web/iso-info")
        vers = []
        for cat in ("official", "community"):
            for ed, info in (j.get(cat) or {}).items():
                if not isinstance(info, dict):
                    continue
                suffix = "" if cat == "official" else " (community)"
                if info.get("image"):
                    r.add(Download(pretty(ed) + suffix, info["image"]))
                    m = re.search(r"-(\d+\.\d+(?:\.\d+)?)-", filename(info["image"]))
                    if m:
                        vers.append(m.group(1))
                mini = info.get("minimal")
                if isinstance(mini, dict) and mini.get("image"):
                    r.add(Download(pretty(ed) + " minimal" + suffix, mini["image"]))
        r.version = highest(vers)
        return r
    return first_of(feed, lambda: page_scan("https://manjaro.org/products/download/x86"))


def omarchy():
    def page():
        r = page_scan("https://omarchy.org/", version_re=r"omarchy-(\d+(?:\.\d+)+)\.iso")
        if not r.version:
            r.version = gh_latest_tag("basecamp/omarchy").lstrip("v")
        return r
    return first_of(page, lambda: Result(gh_latest_tag("basecamp/omarchy").lstrip("v"),
                                         note="ISO link not found; see omarchy.org",
                                         source="github.com/basecamp/omarchy"))


def omakub():
    try:
        v = gh_latest_tag("basecamp/omakub").lstrip("v")
    except FetchError:
        v = "commit " + gh_latest_commit("basecamp/omakub")["sha"]
    return Result(v, note="Not a distro image: a setup script run on a fresh Ubuntu install.",
                  downloads=[Download("Install script (omakub.org)", "https://omakub.org/", None, kind="page")],
                  source="github.com/basecamp/omakub")


_BLACKARCH_MEDIA = {"full": "Full (all tools)", "slim": "Slim (Xfce, common tools)", "netinst": "Net installer"}


def blackarch():
    """Download page lists each ISO on several mirrors; the newest dated set wins
    (mirror grouping in postprocess folds the copies together)."""
    r = page_scan("https://blackarch.org/downloads.html", ext=r"\.iso$", include=r"x86_64")
    dated = [(d, m.group(1)) for d in r.downloads if (m := re.search(r"(\d{4}\.\d{2}\.\d{2})", filename(d.url)))]
    if not dated:
        raise FetchError("No dated BlackArch x86_64 ISOs on the download page")
    newest = max(v for _d, v in dated)
    r.downloads = [d for d, v in dated if v == newest]
    for d in r.downloads:
        m = re.search(r"blackarch-linux-(\w+)-", filename(d.url))
        d.label = _BLACKARCH_MEDIA.get(m.group(1), m.group(1).title()) if m else filename(d.url)
    r.version, r.released = newest, newest.replace(".", "-")
    return r


# =========================================================================== Debian-based

def debian():
    live = "https://cdimage.debian.org/debian-cd/current-live/amd64/iso-hybrid/"
    files = dir_files(live, r"^debian-live-([\d.]+)-amd64-([\w-]+)\.iso$")
    net = dir_files("https://cdimage.debian.org/debian-cd/current/amd64/iso-cd/",
                    r"^debian-([\d.]+)-amd64-netinst\.iso$")
    r = Result(source="cdimage.debian.org")
    for n, u, m in net:
        r.version = m.group(1)
        r.add(Download("Net installer", u))
    for n, u, m in sorted(files, key=lambda f: f[2].group(2)):
        r.version = r.version or m.group(1)
        r.add(Download(f"Live · {pretty(m.group(2))}", u))
    return r


def commodore_os():
    return first_of(lambda: page_scan("https://www.commodoreos.net/CommodoreOS.aspx",
                                      version_re=r"Vision\s*(?:Version\s*)?(\d+(?:\.\d+)*)"),
                    lambda: manual("https://www.commodoreos.net/", "Download page link only."))


def elementary():
    r = page_scan("https://elementary.io/", version_re=r"elementary OS (\d+(?:\.\d+)*)")
    if not r.downloads:
        r.note = "Downloads go through the pay-what-you-want dialog on elementary.io."
    return r


def herizon():
    """SourceForge folder per build (e.g. 1.2.4-internal.r15r4.20261213.12) holding the
    amd64 ISO and a SHA256SUMS file. Builds tagged 'internal' are development builds."""
    note_dev = "Development build, not a stable release."

    def sourceforge():
        rx = re.compile(r"^herizon-os-(.+)-amd64\.iso$")
        files = [f for f in sf_files("herizon-linux", "/") if rx.search(f["name"])]
        if not files:
            raise FetchError("No Herizon amd64 ISOs in sourceforge.net/projects/herizon-linux")
        f = files[0]  # feed is newest first
        ver = rx.search(f["name"]).group(1)
        stamp = re.search(r"\.(\d{8})(?:\.|$)", ver)
        r = Result(ver, f["date"] or (f"{stamp.group(1)[:4]}-{stamp.group(1)[4:6]}-{stamp.group(1)[6:]}" if stamp else None),
                   source="sourceforge.net/projects/herizon-linux",
                   note=note_dev if "internal" in ver or "dev" in ver else _sf_note(files))
        d = Download("Installer ISO (XFCE)", f["url"])
        sums = f"https://downloads.sourceforge.net/project/herizon-linux/{ver}/SHA256SUMS"
        try:
            algo, value = parse_checksums(get(sums))[f["name"]]
            d.checksum = checksum(algo, value, sums)
        except (FetchError, KeyError):
            r.diagnostics.append(f"checksums: no entry for {f['name']} in {sums}")
        r.add(d)
        return r

    def page():
        r = page_scan("https://jehorizon.com/herizon-linux/download/", ext=r"\.iso$",
                      version_re=r"herizon-os-(.+?)-amd64\.iso")
        r.downloads = [x for x in r.downloads if "sourceforge.net" in x.url and "/go/" not in x.url] or r.downloads
        for x in r.downloads:
            x.label = "Installer ISO (XFCE)"
        r.note = note_dev
        return r

    return first_of(sourceforge, page)


KALI_CURRENT = "https://cdimage.kali.org/current/"
# kali-linux-2026.3-installer-amd64.iso, kali-linux-2026.3-installer-purple-amd64.iso,
# kali-linux-2026.3-live-purple-amd64.iso ("purple" tolerated before or after the media type)
_KALI_ISO = re.compile(r"^kali-linux-(\d{4}\.\d+[a-z]?)-(?:(purple)-)?"
                       r"(installer-netinst|installer|live)(?:-(purple))?-amd64\.iso$")


def kali():
    files = dir_files(KALI_CURRENT, _KALI_ISO.pattern)
    labels = {"installer": "Installer", "installer-netinst": "Net installer", "live": "Live"}
    editions = {"standard": [], "purple": []}
    for f in files:
        editions["purple" if (f[2].group(2) or f[2].group(4)) else "standard"].append(f)
    r = Result(source="cdimage.kali.org/current",
               note="Desktop (Xfce, GNOME, KDE…) is chosen inside the installer. "
                    "Purple is the defensive-security (SOC) edition.")
    for edition, group in editions.items():
        v, group = _best_version_files(group)  # newest per edition: Purple may lag a release
        if not group:
            r.diagnostics.append(f"No {edition} amd64 ISOs in {KALI_CURRENT}")
            continue
        r.version = r.version or v
        prefix = "Purple · " if edition == "purple" else ""
        suffix = f" ({v})" if edition == "purple" and r.version != v else ""
        for _n, u, m in sorted(group, key=lambda f: ["installer", "installer-netinst", "live"].index(f[2].group(3))):
            r.add(Download(f"{prefix}{labels[m.group(3)]}{suffix}", u))
    return r


# Official Mint ISO mirrors with browsable folders, tried in order (same stable/<ver>/ layout).
# mirrors.kernel.org only redirects to mirrors.edge.kernel.org, so use the target directly.
MINT_MIRRORS = ("https://mirrors.edge.kernel.org/linuxmint/",
                "https://mirror.csclub.uwaterloo.ca/linuxmint/",
                "https://muug.ca/mirror/linuxmint/iso/",
                "https://mirror.rackspace.com/linuxmint/iso/")
MINT_MIRROR = MINT_MIRRORS[0]
MINT_DOWNLOAD_PAGE = "https://linuxmint.com/download.php"
_MINT_ISO = r"^linuxmint-[\d.]+-(\w+)-64bit\.iso$"


def _mint_official() -> str | None:
    """The release linuxmint.com currently offers, from its heading: Linux Mint 22.3 'Zena'."""
    html = get(MINT_DOWNLOAD_PAGE)
    m = re.search(r"Linux Mint (\d+(?:\.\d+)?)\s*(?:['\"\u2018\u2019\u201c\u201d]|&quot;|&#0?39;|&#8216;|&#8220;|&lsquo;|&ldquo;)", html)
    return m.group(1) if m else None


def linux_mint():
    """Official release (as announced on linuxmint.com) plus, when the mirror already
    has a newer release folder, that release's ISOs marked 'not yet announced'.
    Mint stages final ISOs on mirrors a few days before announcing them."""
    folders, mirror, errors = {}, None, []
    for base in MINT_MIRRORS:  # first mirror that answers is used for everything below
        try:
            folders = {n: (u if u.endswith("/") else u + "/") for n, u, d in listing(base + "stable/")
                       if d and re.fullmatch(r"\d+(?:\.\d+)?", n)}
        except FetchError as e:
            errors.append(str(e))
            continue
        if folders:
            mirror = base
            break
        errors.append(f"No release folders in {base}stable/")
    if not mirror:
        raise FetchError(" | ".join(errors))
    newest = highest(folders)
    host = mirror.split("//")[1].split("/")[0]
    r = Result(source=f"linuxmint.com + {host}", diagnostics=[f"mirror failed: {e}" for e in errors])
    try:
        official = _mint_official()
    except FetchError as e:
        official = None
        r.diagnostics.append(f"Could not read {MINT_DOWNLOAD_PAGE}: {e}")
    if official not in folders:
        if official:
            r.diagnostics.append(f"linuxmint.com shows {official}, but the mirror has no {official}/ folder")
        official = newest
        r.note = "Couldn't confirm the announced release on linuxmint.com; showing the newest on the mirror."

    r.version = official
    for _n, u, m in dir_files(folders[official], _MINT_ISO):
        r.add(Download(f"{official} · {pretty(m.group(1))}", u))

    if vkey(newest) > vkey(official):
        upcoming = [(u, m) for _n, u, m in dir_files(folders[newest], _MINT_ISO)]
        for u, m in upcoming:
            r.add(Download(f"{newest} (not yet announced) · {pretty(m.group(1))}", u))
        if upcoming:
            r.note = (f"Linux Mint {newest} ISOs are already on the mirrors but not yet announced on "
                      f"linuxmint.com. They may still be replaced before release.")

    try:
        lmde, lv = _best_version_files(dir_files(mirror + "debian/", r"^lmde-(\d+)-(\w+)-64bit\.iso$"))
        for _n, u, m in lv:
            r.add(Download(f"LMDE {lmde} · {pretty(m.group(2))}", u))
    except FetchError as e:
        r.diagnostics.append(str(e))
    return r


_LORDOS_ASSETS = [  # (pattern, label, arch) in display order
    (r"^lordos-live-[\d.]+-amd64\.iso$", "Live ISO", X86_64),
    (r"^lordos-[\d.]+-amd64\.ova$", "VirtualBox / VMware (OVA)", X86_64),
    (r"^lordos-live-[\d.]+-arm64\.iso$", "Live ISO (UEFI / VM)", ARM64),
    (r"^lordos-[\d.]+-rpi5-arm64\.img\.xz$", "Raspberry Pi 5", ARM64),
]


def lordos():
    """Images are on GitHub Releases, but the newest release can hold only the Imager
    tool, and betas may be marked pre-release (hidden from /releases/latest). So scan
    the release list for the newest release that carries a LordOS ISO."""
    rels = get_json("https://api.github.com/repos/lordbasex/LordOS/releases?per_page=30")
    rels = [x for x in rels if not x.get("draft")]
    rel = next((x for x in rels if gh_assets(x, r"^lordos-live-[\d.]+-amd64\.iso$")), None)
    if rel is None:
        raise FetchError("No LordOS release with an amd64 ISO in the last 30 releases")
    tag = (rel.get("tag_name") or "").lstrip("vV")
    r = Result(tag.replace("-", " "), _date(rel.get("published_at")), source="github.com/lordbasex/LordOS",
               note="Desktops (Flow, Classic, Workspaces, Luna…) are chosen inside the system.")
    for pattern, label, arch in _LORDOS_ASSETS:
        for a in gh_assets(rel, pattern):
            r.add(Download(label, a["browser_download_url"], arch, a.get("size"), checksum=_gh_sum(a)))
    newest = (rels[0].get("tag_name") or "").lstrip("vV") if rels else ""
    if newest and newest != tag:
        r.diagnostics.append(f"newest release {newest} has no images; using {tag}")
    return r


def mx_linux():
    files = [f for f in sf_files("mx-linux", "/Final")
             if re.search(r"^MX-[\d.]+.*_x64\.iso$", f["name"])]
    if not files:
        raise FetchError("No MX x64 ISOs in SourceForge feed")
    ver = lambda f: re.match(r"MX-([\d.]+)", f["name"]).group(1)  # noqa: E731
    top = highest([ver(f) for f in files])
    r = Result(top, source="sourceforge.net/projects/mx-linux", note=_sf_note(files))
    for f in files:
        if ver(f) != top:
            continue
        m = re.match(r"MX-[\d.]+_(.*?)_?x64\.iso$", f["name"])
        tag = (m.group(1) if m else "").strip("_")
        label = {"": "Xfce", "ahs": "Xfce AHS", "KDE": "KDE Plasma", "fluxbox": "Fluxbox"}.get(tag, pretty(tag))
        r.add(Download(label, f["url"]))
        r.released = max(r.released or "", f["date"] or "") or None
    return r


def parrot():
    v, url = latest_dir("https://deb.parrot.sh/parrot/iso/", r"\d+(?:\.\d+)*")
    r = Result(v, source="deb.parrot.sh/parrot/iso")
    for n, u, m in dir_files(url, r"^Parrot-([\w]+)-[\d.]+_amd64\.iso$"):
        r.add(Download(m.group(1).upper() if m.group(1) == "htb" else m.group(1).title(), u))
    return r


# Pop!_OS has no "latest" endpoint; try candidate versions newest-first.
POP_VERSIONS = ("26.04", "24.04", "22.04")


def pop_os():
    for ver in POP_VERSIONS:
        r = Result(source="api.pop-os.org/builds")
        # Channel names vary by release: 26.04 has "generic" + "nvidia", older ones "intel" + "nvidia".
        for ch, label in (("generic", "Generic (Intel/AMD graphics)"), ("intel", "Intel/AMD graphics"),
                          ("nvidia", "NVIDIA graphics")):
            try:
                j = get_json(f"https://api.pop-os.org/builds/{ver}/{ch}")
            except FetchError:
                continue
            if j.get("url"):
                r.version = j.get("version", ver)
                r.add(Download(f"COSMIC · {label}" if ver >= "24.04" else label, j["url"],
                               size=j.get("size"), checksum=_sha(j.get("sha_sum"), "api.pop-os.org")))
        if r.downloads:
            return r
    raise FetchError("No Pop!_OS builds found for " + ", ".join(POP_VERSIONS))


def pureos():
    return first_of(lambda: page_scan("https://pureos.net/download/"),
                    lambda: manual("https://pureos.net/download/", "Download page link only."))


def osgeolive():
    v, url = latest_dir("https://download.osgeo.org/livedvd/releases/", r"\d+(?:\.\d+)?")
    r = Result(v, source="download.osgeo.org/livedvd")
    for n, u, m in dir_files(url, r"^osgeolive-[\d.]+.*amd64\.iso$"):
        r.add(Download("Live ISO (Lubuntu/LXQt)", u))
    return r


def q4os():
    files = [f for f in sf_files("q4os", "/stable") if re.search(r"q4os-[\d.]+-x64.*\.iso$", f["name"])]
    if not files:
        raise FetchError("No Q4OS x64 ISOs in SourceForge feed")
    ver = lambda f: re.search(r"q4os-([\d.]+)", f["name"]).group(1)  # noqa: E731
    top = highest([ver(f) for f in files])
    r = Result(top, source="sourceforge.net/projects/q4os", note=_sf_note(files))
    for f in files:
        if ver(f) == top:
            r.add(Download("Trinity" if "tde" in f["name"].lower() else "KDE Plasma", f["url"]))
            r.released = max(r.released or "", f["date"] or "") or None
    return r


def tails():
    j = get_json("https://tails.net/install/v2/Tails/amd64/stable/latest.json")
    inst = j["installations"][0]
    r = Result(inst["version"], source="tails.net latest.json")
    for p in inst.get("installation-paths", []):
        for f in p.get("target-files", [])[:1]:
            label = {"img": "USB image", "iso": "ISO (DVD/VM)"}.get(p["type"], p["type"])
            r.add(Download(label, f["url"], size=f.get("size"), checksum=_sha(f.get("sha256"), "tails.net latest.json")))
    return r


def truenas():
    return first_of(
        lambda: page_scan("https://www.truenas.com/download-truenas-community-edition/",
                          include=r"truenas", version_re=r"TrueNAS[- ](?:SCALE[- ])?(\d+\.\d+(?:\.\d+)*)"),
        lambda: page_scan("https://www.truenas.com/download/", include=r"truenas"))


UBUNTU_RELEASES = "https://releases.ubuntu.com/"


def _is_lts(series: str) -> bool:
    """Ubuntu LTS releases are the .04 releases of even years (24.04, 26.04, ...)."""
    yy, mm = series.split(".")[:2]
    return mm == "04" and int(yy) % 2 == 0


def _ubuntu_series() -> list[str]:
    """[newest LTS series, newest series] (one entry when they're the same).
    releases.ubuntu.com only hosts published releases, so development builds
    (which live on cdimage) can't sneak in."""
    series = sorted({n for n, _u, is_dir in listing(UBUNTU_RELEASES)
                     if is_dir and re.fullmatch(r"\d{2}\.\d{2}", n)}, key=vkey)
    if not series:
        raise FetchError(f"No release folders found at {UBUNTU_RELEASES}")
    lts = [x for x in series if _is_lts(x)]
    return list(dict.fromkeys(([lts[-1]] if lts else []) + [series[-1]]))


def _newest_point_release(files):
    """A series folder can briefly hold 26.04 and 26.04.1 side by side; keep the newest."""
    if not files:
        return None, []
    top = highest({m.group(1) for _n, _u, m in files})
    return top, [f for f in files if f[2].group(1) == top]


def _ubuntu_images(url_for_series, pattern: str, arch: str, label_of) -> Result:
    r = Result()
    vers = []
    for series in _ubuntu_series():
        files, errs = [], []
        for url in _as_candidates(url_for_series(series)):
            try:
                files = dir_files(url, pattern)
            except FetchError as e:
                errs.append(str(e))
                continue
            if files:
                break
        if not files and errs:
            r.diagnostics.extend(errs)
            continue
        ver, files = _newest_point_release(files)
        if not files:
            r.diagnostics.append(f"{series}: no matching images")
            continue
        tag = f"{ver} LTS" if _is_lts(series) else ver
        vers.append(tag)
        for _n, u, m in files:
            r.add(Download(f"{tag} · {label_of(m)}", u, arch))
    r.version = " / ".join(vers) or None
    return r


def ubuntu():
    r = _ubuntu_images(lambda s: f"{UBUNTU_RELEASES}{s}/",
                       r"^ubuntu-([\d.]+)-(desktop|live-server)-amd64\.iso$", X86_64,
                       lambda m: "Desktop" if m.group(2) == "desktop" else "Server")
    r.source = "releases.ubuntu.com"
    return r


def _as_candidates(urls):
    """A URL, a list of URLs, or a callable producing them lazily (only on demand)."""
    if isinstance(urls, str):
        yield urls
        return
    for u in urls:
        yield from ([u] if isinstance(u, str) else u())


def _flavour_urls(flavour: str, series: str):
    """cdimage folders for an Ubuntu flavour: <series>/release/, falling back to the
    newest point-release folder of that series (e.g. 26.04.1/release/)."""
    base = f"https://cdimage.ubuntu.com/{flavour}/releases/"

    def point_folders():
        try:
            entries = listing(base)
        except FetchError:
            return []  # flavour has no releases folder listing: nothing more to try
        names = [n for n, _u, d in entries if d and re.fullmatch(re.escape(series) + r"\.\d+", n)]
        return [f"{base}{n}/release/" for n in sorted(names, key=vkey, reverse=True)]
    return [f"{base}{series}/release/", point_folders]


_FLAVOUR_MEDIA = {"desktop": "Desktop", "dvd": "Desktop", "minimal": "Minimal"}


def ubuntu_flavour(flavour: str, file_prefix: str, desktop: str):
    """An official Ubuntu flavour on cdimage.ubuntu.com: newest LTS + newest release,
    one row per media type (Desktop, and Minimal where the flavour ships one)."""
    def check():
        r = _ubuntu_images(lambda s: _flavour_urls(flavour, s),
                           rf"^{re.escape(file_prefix)}-([\d.]+)-(desktop|dvd|minimal)-amd64\.iso$", X86_64,
                           lambda m: f"{_FLAVOUR_MEDIA[m.group(2)]} ({desktop})")
        r.source = f"releases.ubuntu.com (series) + cdimage.ubuntu.com/{flavour}"
        if not r.downloads:
            raise FetchError("; ".join(r.diagnostics) or f"No {flavour} ISOs found")
        return r
    return check


ubuntu_studio = ubuntu_flavour("ubuntustudio", "ubuntustudio", "KDE Plasma")
kubuntu = ubuntu_flavour("kubuntu", "kubuntu", "KDE Plasma")
xubuntu = ubuntu_flavour("xubuntu", "xubuntu", "Xfce")
lubuntu = ubuntu_flavour("lubuntu", "lubuntu", "LXQt")
ubuntu_mate = ubuntu_flavour("ubuntu-mate", "ubuntu-mate", "MATE")
ubuntu_budgie = ubuntu_flavour("ubuntu-budgie", "ubuntu-budgie", "Budgie")
ubuntu_unity = ubuntu_flavour("ubuntu-unity", "ubuntu-unity", "Unity")
ubuntu_cinnamon = ubuntu_flavour("ubuntucinnamon", "ubuntucinnamon", "Cinnamon")
edubuntu = ubuntu_flavour("edubuntu", "edubuntu", "GNOME")


# ---- Proxmox VE -------------------------------------------------------------
PROXMOX_ISO = ("https://enterprise.proxmox.com/iso/", "https://download.proxmox.com/iso/")


def proxmox_ve():
    errors = []
    for base in PROXMOX_ISO:
        try:
            files = dir_files(base, r"^proxmox-ve_(\d+\.\d+-\d+)\.iso$")
        except FetchError as e:
            errors.append(str(e))
            continue
        if not files:
            errors.append(f"No Proxmox VE ISOs in {base}")
            continue
        _n, u, m = max(files, key=lambda f: vkey(f[2].group(1)))
        return Result(m.group(1), source=base.split("//")[1].rstrip("/"),
                      downloads=[Download("Installer ISO", u)], diagnostics=errors)
    raise FetchError(" | ".join(errors))




def ubuntudde():
    return first_of(lambda: page_scan("https://ubuntudde.com/download/"),
                    lambda: manual("https://ubuntudde.com/download/", "Download page link only."))


def wubuntu():
    return first_of(lambda: sf_latest("windows-linux", product="wubuntu winux"),
                    lambda: page_scan("https://wubuntu.org/download/"),
                    lambda: manual("https://wubuntu.org/download/", "Download page link only."))


def ubuntu_touch():
    rel = gh_release("ubports/ubports-installer")
    r = Result(_gh_version(rel), _date(rel.get("published_at")), source="github.com/ubports/ubports-installer",
               note="Phone OS: flashed with the UBports Installer, not an ISO.")
    for a in gh_assets(rel, r"(x64\.exe|amd64\.deb|x86_64\.AppImage)$"):
        r.add(Download(a["name"].rsplit(".", 1)[-1].upper() + " installer", a["browser_download_url"],
                       size=a.get("size"), kind="installer", checksum=_gh_sum(a)))
    r.add(Download("Supported devices", "https://devices.ubuntu-touch.io/", None, kind="page"))
    return r


def vanilla_os():
    def gh():
        rel = gh_release("Vanilla-OS/live-iso")
        r = Result(_gh_version(rel), _date(rel.get("published_at")), source="github.com/Vanilla-OS/live-iso")
        for a in gh_assets(rel, r"\.iso$"):
            r.add(Download("GNOME", a["browser_download_url"], size=a.get("size"), checksum=_gh_sum(a)))
        return r
    return first_of(gh, lambda: page_scan("https://vanillaos.org/"))


ZORIN_MIRROR = "https://mirrors.edge.kernel.org/zorinos-isos/"
_ZORIN_EDITIONS = {"Core": "Core (Zorin desktop)", "Lite": "Lite (for older PCs)",
                   "Education": "Education", "Education-Lite": "Education Lite"}


def zorin():
    """Free editions only; Zorin OS Pro is paid and not on public mirrors."""
    def mirror():
        majors = sorted([n for n, _u, d in listing(ZORIN_MIRROR) if d and re.fullmatch(r"\d+", n)], key=vkey, reverse=True)
        rx = r"^Zorin-OS-([\d.]+)-(Core|Lite|Education|Education-Lite)-64-bit(?:-r(\d+))?\.iso$"
        for major in majors[:2]:
            try:
                files = dir_files(f"{ZORIN_MIRROR}{major}/", rx)
            except FetchError:
                continue
            if not files:
                continue
            best = {}
            for n, u, m in files:  # newest version (and respin) per edition
                key = vkey(f"{m.group(1)}-{m.group(3) or 0}")
                if m.group(2) not in best or key > best[m.group(2)][0]:
                    best[m.group(2)] = (key, m.group(1), u)
            r = Result(highest([b[1] for b in best.values()]), source="mirrors.edge.kernel.org/zorinos-isos")
            for ed in _ZORIN_EDITIONS:
                if ed in best:
                    r.add(Download(_ZORIN_EDITIONS[ed], best[ed][2]))
            return r
        raise FetchError(f"No Zorin OS ISOs on {ZORIN_MIRROR}")
    return first_of(mirror, lambda: page_scan("https://zorin.com/os/download/"))


def openmediavault():
    rx = re.compile(r"^openmediavault_([\d.]+)-amd64\.iso$")
    files = [f for f in sf_files("openmediavault", "/iso") if rx.search(f["name"])]
    if not files:
        raise FetchError("No openmediavault amd64 ISOs in SourceForge feed")
    f = max(files, key=lambda f: vkey(rx.search(f["name"]).group(1)))
    return Result(rx.search(f["name"]).group(1), f["date"], [Download("Installer ISO", f["url"])],
                  note="Can also be installed on top of an existing Debian system.",
                  source="sourceforge.net/projects/openmediavault")


def _vm_family(product: str, bases: tuple[str, ...], wiki: str, note: str):
    """Whonix and Kicksecure share tooling and download layout:
    <base>ova/<ver>/<Product>-<Desktop>-<ver>.Intel_AMD64.ova (+ libvirt/, iso/).
    Try each download host's listing, then the wiki page that links the files."""
    rx_ova = rf"^{product}-(\w+)-[\d.]+\.Intel_AMD64\.ova$"
    rx_kvm = rf"^{product}-(\w+)-[\d.]+\.Intel_AMD64\.qcow2\.libvirt\.xz$"
    rx_iso = rf"^{product}-(\w+)-[\d.]+\.Intel_AMD64\.iso$"

    def from_listing(base):
        def run():
            v, url = latest_dir(base + "ova/", r"\d+(?:\.\d+)+")
            r = Result(v, source=base.split("//")[1].rstrip("/"), note=note)
            for _n, u, m in dir_files(url, rx_ova):
                r.add(Download(f"VirtualBox · {pretty(m.group(1))}", u))
            for sub, rx, kind in (("libvirt/", rx_kvm, "KVM (libvirt)"), ("iso/", rx_iso, "ISO (bare metal)")):
                try:
                    _lv, lurl = latest_dir(base + sub, r"\d+(?:\.\d+)+")
                    for _n, u, m in dir_files(lurl, rx):
                        r.add(Download(f"{kind} · {pretty(m.group(1))}", u))
                except FetchError:
                    pass  # not every product ships every format
            if not r.downloads:
                raise FetchError(f"No {product} images in {url}")
            return r
        return run

    def from_wiki():
        r = page_scan(wiki, ext=r"\.(ova|iso|libvirt\.xz)$", arch=None, include=product)
        for d in r.downloads:
            d.arch = X86_64
            m = re.match(rf"{product}-(\w+)-([\d.]+)\.Intel_AMD64\.(ova|iso|qcow2)", filename(d.url))
            if m:
                kind = {"ova": "VirtualBox", "iso": "ISO (bare metal)", "qcow2": "KVM (libvirt)"}[m.group(3)]
                d.label, r.version = f"{kind} · {pretty(m.group(1))}", r.version or m.group(2)
        r.note = note
        return r

    return first_of(*(from_listing(b) for b in bases), from_wiki)


def whonix():
    return _vm_family("Whonix", ("https://www.whonix.org/download/", "https://download.whonix.org/"),
                      "https://www.whonix.org/wiki/VirtualBox",
                      "Virtual machine images (Gateway + Workstation), not an installer ISO.")


def kicksecure():
    return _vm_family("Kicksecure", ("https://www.kicksecure.com/download/",),
                      "https://www.kicksecure.com/wiki/VirtualBox",
                      "VM images; an ISO for bare-metal installs is listed when published.")


# =========================================================================== Fedora-based

_FEDORA = "https://fedoraproject.org/releases.json"


def _fedora(variants: set[str], *, label_variant=False) -> Result:
    rows = [x for x in get_json(_FEDORA)
            if x.get("arch") == "x86_64" and str(x.get("link", "")).endswith(".iso")
            and re.fullmatch(r"\d+", str(x.get("version", ""))) and x.get("variant") in variants]
    if not rows:
        raise FetchError("No matching entries in releases.json")
    top = max(int(x["version"]) for x in rows)
    r = Result(str(top), source="fedoraproject.org/releases.json")
    order = {"Workstation": 0, "KDE": 1, "Spins": 2, "Everything": 9}
    for x in sorted((x for x in rows if int(x["version"]) == top),
                    key=lambda x: (order.get(x["variant"], 5), x.get("subvariant") or "")):
        sub = x.get("subvariant") or x["variant"]
        label = {"Workstation": "Workstation (GNOME)", "KDE": "KDE Plasma",
                 "Everything": "Everything (net installer)"}.get(sub, pretty(sub))
        if label_variant and x["variant"] not in sub:
            label = f"{x['variant']} · {label}"
        r.add(Download(label, x["link"], size=int(x["size"]) if str(x.get("size", "")).isdigit() else None,
                       checksum=_sha(x.get("sha256"), "fedoraproject.org/releases.json")))
    return r


def fedora():
    return _fedora({"Workstation", "KDE", "Spins", "Everything"})


def fedora_kinoite():
    return _fedora({"Kinoite"})


def fedora_silverblue():
    return _fedora({"Silverblue"})


def almalinux():
    v, url = latest_dir("https://repo.almalinux.org/almalinux/", r"\d+\.\d+")
    r = Result(v, source="repo.almalinux.org")
    for n, u, m in dir_files(url + "isos/x86_64/", r"^AlmaLinux-[\d.]+-x86_64-(dvd|boot|minimal)\.iso$"):
        r.add(Download({"dvd": "DVD", "boot": "Boot (net installer)", "minimal": "Minimal"}[m.group(1)], u))
    try:
        for n, u, m in dir_files(url + "live/x86_64/", r"^AlmaLinux-[\d.]+-x86_64-Live-(\w+)\.iso$"):
            r.add(Download(f"Live · {pretty(m.group(1))}", u))
    except FetchError:
        pass
    return r


# Bazzite publishes fixed "latest" ISO names on its download server. They are
# only listed after the server confirms the file exists (no guessed links).
BAZZITE_DL = "https://download.bazzite.gg/"
BAZZITE_IMAGES = [
    ("KDE Plasma · AMD/Intel GPU", "bazzite-stable-amd64.iso"),
    ("GNOME · AMD/Intel GPU", "bazzite-gnome-stable-amd64.iso"),
    ("KDE Plasma · NVIDIA (RTX/GTX 16+)", "bazzite-nvidia-open-stable-amd64.iso"),
    ("GNOME · NVIDIA (RTX/GTX 16+)", "bazzite-gnome-nvidia-open-stable-amd64.iso"),
    ("KDE Plasma · NVIDIA (older)", "bazzite-nvidia-stable-amd64.iso"),
    ("GNOME · NVIDIA (older)", "bazzite-gnome-nvidia-stable-amd64.iso"),
    ("Handheld/HTPC (Deck) · KDE", "bazzite-deck-stable-amd64.iso"),
    ("Handheld/HTPC (Deck) · GNOME", "bazzite-deck-gnome-stable-amd64.iso"),
]


def bazzite():
    rel = gh_release("ublue-os/bazzite")
    r = Result(_gh_version(rel), _date(rel.get("published_at")), source="github.com/ublue-os/bazzite + download.bazzite.gg")
    for label, name in BAZZITE_IMAGES:
        ok, size = file_exists(BAZZITE_DL + name)
        if ok:
            r.add(Download(label, BAZZITE_DL + name, size=size))
        else:
            r.diagnostics.append(f"not found: {BAZZITE_DL + name}")
    if not r.downloads:
        try:
            r.add(*page_scan("https://bazzite.gg/", ext=r"\.iso$").downloads)
        except FetchError:
            pass
    if not r.downloads:
        r.add(Download("Image picker (KDE/GNOME, desktop/handheld, AMD/NVIDIA)", "https://bazzite.gg/#image-picker",
                       kind="page"))
    return r


ROCKY_MIRROR = "https://download.rockylinux.org/pub/rocky/"


def rocky():
    dirs = sorted([n for n, _u, d in listing(ROCKY_MIRROR) if d and re.fullmatch(r"\d+\.\d+", n)],
                  key=vkey, reverse=True)
    labels = {"dvd": "DVD", "dvd1": "DVD", "boot": "Boot (net installer)", "minimal": "Minimal"}
    for v in dirs[:3]:  # a new point-release folder can appear before its ISOs
        try:
            files = dir_files(f"{ROCKY_MIRROR}{v}/isos/x86_64/", r"^Rocky-([\d.]+)-x86_64-(dvd1?|boot|minimal)\.iso$")
        except FetchError:
            continue
        if not files:
            continue
        r = Result(v, source="download.rockylinux.org")
        order = ["dvd", "dvd1", "boot", "minimal"]
        for _n, u, m in sorted(files, key=lambda f: order.index(f[2].group(2))):
            r.add(Download(labels[m.group(2)], u))
        return r
    raise FetchError(f"No Rocky Linux ISOs found (checked {', '.join(dirs[:3]) or 'nothing'})")


CENTOS_STREAM = "https://mirror.stream.centos.org/"


def centos_stream():
    """Newest stream (10-stream, 9-stream…) and its newest dated compose."""
    streams = sorted([n for n, _u, d in listing(CENTOS_STREAM) if d and re.fullmatch(r"\d+-stream", n)],
                     key=vkey, reverse=True)
    for st in streams[:2]:
        major = st.split("-")[0]
        try:
            files = dir_files(f"{CENTOS_STREAM}{st}/BaseOS/x86_64/iso/",
                              rf"^CentOS-Stream-{major}-(\d{{8}}\.\d+)-x86_64-(dvd1|boot)\.iso$")
        except FetchError:
            continue
        compose, files = _best_version_files(files)
        if not files:
            continue
        r = Result(f"{major} ({compose})", released=f"{compose[:4]}-{compose[4:6]}-{compose[6:8]}",
                   source="mirror.stream.centos.org")
        for _n, u, m in sorted(files, key=lambda f: f[2].group(2) != "dvd1"):
            r.add(Download("DVD" if m.group(2) == "dvd1" else "Boot (net installer)", u))
        return r
    raise FetchError(f"No CentOS Stream ISOs found (streams: {', '.join(streams) or 'none'})")


def qubes():
    files = dir_files("https://mirrors.edge.kernel.org/qubes/iso/", r"^Qubes-R([\d.]+)-x86_64\.iso$")
    v, files = _best_version_files(files)
    if not files:
        raise FetchError("No Qubes ISOs on mirror")
    return Result(v, source="mirrors.edge.kernel.org/qubes/iso",
                  downloads=[Download("Installer ISO", u) for _n, u, _m in files])


# =========================================================================== BSD-based

FREEBSD_ISO = "https://download.freebsd.org/releases/amd64/amd64/ISO-IMAGES/"
_FREEBSD_MEDIA = {
    "disc1": "Installer (disc1)", "dvd1": "Installer + packages (DVD)",
    "bootonly": "Boot only (net install)", "memstick": "USB image (memstick)",
    "mini-memstick": "USB image (mini, net install)",
}


def freebsd():
    """FreeBSD supports two major branches at once (e.g. 14.x and 15.x), so show the
    newest RELEASE of each of the two highest majors. RC/BETA folders are skipped."""
    dirs = [(n, u if u.endswith("/") else u + "/") for n, u, d in listing(FREEBSD_ISO)
            if d and re.fullmatch(r"\d+\.\d+", n)]
    r = Result(source="download.freebsd.org")
    majors_done, vers = set(), []
    for n, u in sorted(dirs, key=lambda d: vkey(d[0]), reverse=True):
        major = n.split(".")[0]
        if major in majors_done or len(majors_done) == 2:
            continue
        try:
            files = dir_files(u, r"^FreeBSD-([\d.]+)-RELEASE-amd64-(disc1|dvd1|bootonly|memstick|mini-memstick)\.(iso|img)$")
        except FetchError as e:
            r.diagnostics.append(str(e))
            continue
        if not files:
            r.diagnostics.append(f"{n}: no RELEASE images yet (pre-release?)")
            continue
        majors_done.add(major)
        vers.append(n)
        order = list(_FREEBSD_MEDIA)
        for _f, fu, m in sorted(files, key=lambda f: order.index(f[2].group(2))):
            r.add(Download(f"{n} · {_FREEBSD_MEDIA[m.group(2)]}", fu))
    if not r.downloads:
        raise FetchError("; ".join(r.diagnostics) or f"No FreeBSD releases under {FREEBSD_ISO}")
    r.version = " / ".join(vers)
    return r


OPENBSD_MIRROR = "https://cdn.openbsd.org/pub/OpenBSD/"


def openbsd():
    dirs = sorted([n for n, _u, d in listing(OPENBSD_MIRROR) if d and re.fullmatch(r"\d+\.\d+", n)],
                  key=vkey, reverse=True)
    skipped = []
    for v in dirs[:3]:  # a new version folder can appear shortly before its images
        tag = v.replace(".", "")
        try:
            files = dir_files(f"{OPENBSD_MIRROR}{v}/amd64/", rf"^(install|cd|miniroot){tag}\.(iso|img)$")
        except FetchError:
            files = []
        if not files:
            skipped.append(v)
            continue
        labels = {("install", "iso"): "Installer ISO (with sets)", ("install", "img"): "USB image (with sets)",
                  ("cd", "iso"): "CD ISO (net install)", ("miniroot", "img"): "USB miniroot (net install)"}
        r = Result(v, source="cdn.openbsd.org",
                   diagnostics=[f"{x}: no amd64 images yet" for x in skipped])
        order = list(labels)
        for _n, u, m in sorted(files, key=lambda f: order.index((f[2].group(1), f[2].group(2)))
                               if (f[2].group(1), f[2].group(2)) in labels else 99):
            r.add(Download(labels.get((m.group(1), m.group(2)), _n), u))
        return r
    raise FetchError(f"No OpenBSD amd64 images found (checked {', '.join(dirs[:3]) or 'nothing'})")


NETBSD_MIRROR = "https://cdn.netbsd.org/pub/NetBSD/"


def _netbsd_label(variant: str, ext: str) -> str:
    v = variant.strip("-")
    if not v:
        return "CD/DVD ISO" if ext == "iso" else "Disk image"
    return {"install": "USB install image", "bios-install": "USB install image (BIOS)",
            "uefi-install": "USB install image (UEFI)", "live": "Live image"}.get(v, pretty(v))


def netbsd():
    dirs = sorted([n for n, _u, d in listing(NETBSD_MIRROR) if d and re.fullmatch(r"NetBSD-\d+\.\d+(?:\.\d+)?", n)],
                  key=vkey, reverse=True)
    for d in dirs[:3]:
        try:
            files = dir_files(f"{NETBSD_MIRROR}{d}/images/", r"^NetBSD-([\d.]+)-amd64(-[\w-]+)?\.(iso|img(?:\.gz)?)$")
        except FetchError:
            files = []
        if not files:
            continue
        r = Result(d.removeprefix("NetBSD-"), source="cdn.netbsd.org")
        rank = ["", "-install", "-uefi-install", "-bios-install", "-live"]
        for _n, u, m in sorted(files, key=lambda f: (f[2].group(3) != "iso",
                                                     rank.index(f[2].group(2) or "") if (f[2].group(2) or "") in rank
                                                     else 99, f[2].group(2) or "")):
            r.add(Download(_netbsd_label(m.group(2) or "", m.group(3).split(".")[0]), u))
        return r
    raise FetchError(f"No NetBSD amd64 images found (checked {', '.join(dirs[:3]) or 'nothing'})")


OPNSENSE_MIRRORS = ("https://pkg.opnsense.org/releases/", "https://mirrors.dotsrc.org/opnsense/releases/",
                    "https://mirror.ams1.nl.leaseweb.net/opnsense/releases/")
_OPNSENSE_MEDIA = {"dvd": "DVD installer (ISO)", "vga": "USB installer (VGA)",
                   "serial": "USB installer (serial console)", "nano": "Nano (embedded/flash image)"}


def opnsense():
    errors = []
    for base in OPNSENSE_MIRRORS:
        try:
            dirs = sorted([n for n, _u, d in listing(base) if d and re.fullmatch(r"\d+\.\d+", n)],
                          key=vkey, reverse=True)
        except FetchError as e:
            errors.append(str(e))
            continue
        for v in dirs[:2]:
            try:
                files = dir_files(f"{base}{v}/", r"^OPNsense-([\d.]+)-(dvd|vga|serial|nano)-amd64\.(iso|img)\.bz2$")
            except FetchError as e:
                errors.append(str(e))
                continue
            if not files:
                continue
            r = Result(v, source=base.split("//")[1].rstrip("/"), diagnostics=errors,
                       note="Images are bzip2-compressed; decompress before writing.")
            order = list(_OPNSENSE_MEDIA)
            for _n, u, m in sorted(files, key=lambda f: order.index(f[2].group(2))):
                r.add(Download(_OPNSENSE_MEDIA[m.group(2)], u))
            return r
    raise FetchError(" | ".join(errors) or "No OPNsense images found")


# =========================================================================== Other

def alpine():
    base = "https://dl-cdn.alpinelinux.org/alpine/latest-stable/releases/x86_64/"
    entries = [e for e in parse_simple_yaml_list(get(base + "latest-releases.yaml"))
               if e.get("file", "").endswith(".iso")]
    r = Result(source="dl-cdn.alpinelinux.org latest-releases.yaml")
    for e in entries:
        r.version = r.version or e.get("version")
        r.released = r.released or e.get("date")
        r.add(Download(e.get("title") or e["flavor"], base + e["file"],
                       size=int(e["size"]) if e.get("size", "").isdigit() else None,
                       checksum=_sha(e.get("sha256") or e.get("sha512"), "latest-releases.yaml")))
    return r


def haiku():
    def cdn():
        d, url = latest_dir("https://cdn.haiku-os.org/haiku-release/", r"r\d+(?:beta\d+|alpha\d+)?(?:\.\d+)?")
        files = [f for f in dir_files(url, r"x86_64.*\.(iso|zip)$")]
        if not files:
            raise FetchError("No x86_64 images")
        return Result(d.upper().replace("BETA", "/beta").replace("ALPHA", "/alpha"),
                      downloads=[Download("Anyboot image", u) for _n, u, _m in files],
                      source="cdn.haiku-os.org")
    def page():
        html = get("https://www.haiku-os.org/get-haiku/")
        m = re.search(r"R1/beta\s*(\d+)", html, re.I)
        if not m:
            raise FetchError("Version not found")
        tag = f"r1beta{m.group(1)}"
        return Result(f"R1/beta{m.group(1)}", downloads=[Download(
            "Anyboot ISO (constructed URL)",
            f"https://cdn.haiku-os.org/haiku-release/{tag}/haiku-{tag}-x86_64-anyboot.iso")],
            note="Download URL built from the version on haiku-os.org/get-haiku.",
            source="haiku-os.org/get-haiku")
    return first_of(cdn, page)


def lfs():
    out = Result(source="linuxfromscratch.org", note="A book for building Linux from source, not an image.")
    for flavour, path in (("SysVinit", "stable"), ("systemd", "stable-systemd")):
        url = f"https://www.linuxfromscratch.org/lfs/view/{path}/"
        try:
            m = re.search(r"Version\s+(\d+[\w.\-]*)", get(url))
        except FetchError:
            continue
        if m:
            out.version = out.version or m.group(1).removesuffix("-systemd")
        out.add(Download(f"Book · {flavour}", url, None, kind="page"))
    if not out.version:
        raise FetchError("LFS version not found")
    return out


def _nixos_label(name: str, _text: str = "") -> str:
    if "graphical" in name:
        m = re.search(r"graphical-(\w+?)-x86_64|(gnome|plasma\d*|kde)", name)
        flavour = next((g for g in (m.groups() if m else ()) if g), "")
        return f"Graphical ({pretty(flavour)})" if flavour and flavour != "x86_64" else "Graphical installer"
    return "Minimal installer (no desktop)" if "minimal" in name else name


def nixos():
    """nixos.org links the stable channel's 'latest' ISOs; each has a .sha256 beside it."""
    r = page_scan("https://nixos.org/download/", ext=r"\.iso$", include=r"x86_64",
                  version_re=r"nixos-(\d{2}\.\d{2})", label_fn=_nixos_label)
    r.downloads = [d for d in r.downloads if "unstable" not in d.url]
    if not r.version:
        m = next((re.search(r"nixos-(\d{2}\.\d{2})", d.url) for d in r.downloads), None)
        r.version = m.group(1) if m else None
    for d in r.downloads:
        try:
            found = parse_checksums(get(d.url + ".sha256"), default_name=filename(d.url))
            algo, value = found[filename(d.url)]
            d.checksum = checksum(algo, value, d.url + ".sha256")
        except (FetchError, KeyError):
            r.diagnostics.append(f"checksums: no .sha256 for {filename(d.url)}")
    r.downloads.sort(key=lambda d: "Minimal" in d.label)  # graphical first
    return r


SLACKWARE_ISO = ("https://mirrors.edge.kernel.org/slackware/slackware-iso/", "https://slackware.uk/slackware/slackware-iso/")


def slackware():
    errors = []
    for base in SLACKWARE_ISO:
        try:
            name, url = latest_dir(base, r"slackware64-\d+\.\d+-iso")
            ver = re.search(r"(\d+\.\d+)", name).group(1)
            files = dir_files(url, rf"^slackware64-{re.escape(ver)}-install-(dvd|mini)\.iso$")
        except FetchError as e:
            errors.append(str(e))
            continue
        if not files:
            errors.append(f"No install ISOs in {url}")
            continue
        r = Result(ver, source=base.split("//")[1].split("/")[0], diagnostics=errors)
        for n, u, m in sorted(files, key=lambda f: f[2].group(1) != "dvd"):
            r.add(Download("Install DVD" if m.group(1) == "dvd" else "Mini installer (network)", u))
        return r
    raise FetchError(" | ".join(errors))


GENTOO_AUTOBUILDS = "https://distfiles.gentoo.org/releases/amd64/autobuilds/"


def gentoo():
    """latest-iso.txt lists '<stamp>/<file>.iso <size>' for the current amd64 ISOs."""
    r = Result(source="distfiles.gentoo.org latest-iso.txt")
    stamps = []
    for line in get(GENTOO_AUTOBUILDS + "latest-iso.txt").splitlines():
        parts = line.split()
        if not parts or line.startswith("#") or not parts[0].endswith(".iso"):
            continue
        path, name = parts[0], parts[0].rsplit("/", 1)[-1]
        m = re.search(r"(\d{8})T\d{6}Z", path)
        if m:
            stamps.append(m.group(1))
        label = ("LiveGUI (KDE Plasma)" if "livegui" in name else "Minimal installer" if "minimal" in name
                 else "Admin CD" if "admincd" in name else name)
        r.add(Download(label, GENTOO_AUTOBUILDS + path, size=int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else None))
    if not r.downloads:
        raise FetchError("latest-iso.txt lists no ISOs")
    r.downloads.sort(key=lambda d: ["LiveGUI", "Minimal", "Admin"].index(d.label.split()[0])
                     if d.label.split()[0] in ("LiveGUI", "Minimal", "Admin") else 9)
    if stamps:
        top = max(stamps)
        r.version, r.released = f"{top[:4]}.{top[4:6]}.{top[6:]}", f"{top[:4]}-{top[4:6]}-{top[6:]}"
    return r


def puppy():
    """Official 64-bit puplets are published on SourceForge (pb-gh-releases), one folder
    per series (e.g. TrixiePup64Wayland_release). Newest ISO of each series."""
    def sourceforge():
        files = [f for f in sf_files("pb-gh-releases", "/")
                 if f["name"].lower().endswith(".iso") and "64" in f["name"] and not re.search(r"(32|retro)", f["name"], re.I)]
        r = Result(source="sourceforge.net/projects/pb-gh-releases", note=_sf_note(files) or
                   "Puppy comes in several official 'puplets' built from different bases.")
        seen = set()
        for f in files:  # feed is newest first: first file per series wins
            series = f["path"].strip("/").split("/")[0].removesuffix("_release")
            if series in seen:
                continue
            seen.add(series)
            m = re.search(r"(\d+(?:\.\d+)+)", f["name"])
            r.add(Download(f"{series} {m.group(1)}" if m else series, f["url"]))
            r.version = r.version or (m.group(1) if m else None)
            r.released = max(r.released or "", f["date"] or "") or None
        if not r.downloads:
            raise FetchError("No 64-bit ISOs in sourceforge.net/projects/pb-gh-releases")
        return r

    def site():
        r = page_scan("https://puppylinux-woof-ce.github.io/", ext=r"\.iso$", include=r"64", exclude=r"(_32|32bit|retro)")
        for d in r.downloads:
            m = re.match(r"(\w+?Pup64\w*?)[_-]?([\d.]+)", filename(d.url), re.I)
            if m:
                d.label = f"{m.group(1)} {m.group(2).rstrip('.')}"
        return r

    return first_of(sourceforge, site,
                    lambda: page_scan("https://forum.puppylinux.com/puppy-linux-collection", ext=r"\.iso$", include=r"64"))


OPENINDIANA_HIPSTER = "https://dl.openindiana.org/isos/hipster/"
_OI_MEDIA = {"gui": "Live desktop (MATE)", "text": "Text installer", "minimal": "Minimal"}


def openindiana():
    """Hipster is OpenIndiana's rolling release; snapshots live in dated folders."""
    def mirror():
        dirs = sorted([n for n, _u, d in listing(OPENINDIANA_HIPSTER) if d and re.fullmatch(r"\d{4}\.?\d{2}(?:\.?\d{2})?", n)],
                      key=vkey, reverse=True)
        for d in dirs[:3]:
            try:
                files = dir_files(f"{OPENINDIANA_HIPSTER}{d}/", r"^OI-hipster-(gui|text|minimal)-(\d{8})\.(iso|usb)$")
            except FetchError:
                continue
            if not files:
                continue
            stamp = max(f[2].group(2) for f in files)
            r = Result(f"Hipster {stamp[:4]}.{stamp[4:6]}", f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:]}",
                       source="dl.openindiana.org")
            order = list(_OI_MEDIA)
            for _n, u, m in sorted((f for f in files if f[2].group(2) == stamp),
                                   key=lambda f: (order.index(f[2].group(1)), f[2].group(3) != "iso")):
                media = "ISO" if m.group(3) == "iso" else "USB image"
                r.add(Download(f"{_OI_MEDIA[m.group(1)]} · {media}", u, X86_64, kind="iso" if m.group(3) == "iso" else "img"))
            return r
        raise FetchError(f"No Hipster ISOs in {OPENINDIANA_HIPSTER} (checked {', '.join(dirs[:3]) or 'nothing'})")
    return first_of(mirror, lambda: page_scan("https://www.openindiana.org/downloads/", ext=r"\.(iso|usb)$"))


X86 = "x86"  # 32-bit x86 (i386/i686)


def reactos():
    """Releases are 32-bit x86 zipped ISOs: a Boot CD (installer) and a Live CD."""
    rx = re.compile(r"^ReactOS-([\d.]+)-release.*-(iso|live)\.zip$", re.I)
    labels = {"iso": "Boot CD (installer, zipped ISO)", "live": "Live CD (zipped ISO)"}

    def sourceforge():
        files = [f for f in sf_files("reactos", "/ReactOS") if rx.search(f["name"])]
        if not files:
            raise FetchError("No ReactOS release zips in SourceForge feed")
        top = highest([rx.search(f["name"]).group(1) for f in files])
        r = Result(top, source="sourceforge.net/projects/reactos", note="32-bit x86 release.")
        for f in sorted((f for f in files if rx.search(f["name"]).group(1) == top), key=lambda f: rx.search(f["name"]).group(2)):
            r.add(Download(labels[rx.search(f["name"]).group(2).lower()], f["url"], X86))
            r.released = max(r.released or "", f["date"] or "") or None
        return r

    def github():
        rel = gh_release("reactos/reactos")
        r = Result(_gh_version(rel), _date(rel.get("published_at")), source="github.com/reactos/reactos",
                   note="32-bit x86 release.")
        for a in gh_assets(rel, rx.pattern):
            r.add(Download(labels[rx.search(a["name"]).group(2).lower()], a["browser_download_url"], X86,
                           a.get("size"), checksum=_gh_sum(a)))
        return r

    return first_of(sourceforge, github)


FREEDOS_DIST = "https://www.ibiblio.org/pub/micro/pc-stuff/freedos/files/distributions/"
_FREEDOS_MEDIA = {"LiveCD": "Live CD (zipped ISO)", "LegacyCD": "Legacy CD (zipped ISO)",
                  "BonusCD": "Bonus CD (zipped ISO)", "FullUSB": "Full USB image (zipped)",
                  "LiteUSB": "Lite USB image (zipped)", "FloppyEdition": "Floppy edition"}


def freedos():
    dirs = sorted([n for n, _u, d in listing(FREEDOS_DIST) if d and re.fullmatch(r"\d+\.\d+", n)], key=vkey, reverse=True)
    for v in dirs[:2]:
        try:
            files = dir_files(f"{FREEDOS_DIST}{v}/", r"^FD\d+-?(\w+?)\.zip$")
        except FetchError:
            continue
        files = [f for f in files if f[2].group(1) in _FREEDOS_MEDIA]
        if not files:
            continue
        r = Result(v, source="ibiblio.org/pub/micro/pc-stuff/freedos",
                   note="Runs on any x86 PC, including 16-bit and 32-bit machines.")
        order = list(_FREEDOS_MEDIA)
        for _n, u, m in sorted(files, key=lambda f: order.index(f[2].group(1))):
            r.add(Download(_FREEDOS_MEDIA[m.group(1)], u, X86))
        return r
    raise FetchError(f"No FreeDOS release zips under {FREEDOS_DIST}")


CHROMEOS_FLEX_RECOVERY = "https://dl.google.com/dl/edgedl/chromeos/recovery/cloudready_recovery2.json"


CHROMEOS_FLEX_LATEST = "https://dl.google.com/chromeos-flex/images/latest.bin.zip"


def _flex_milestones() -> dict[str, str]:
    """Build number -> Chrome milestone, from the Recovery Utility catalogue (best effort)."""
    try:
        return {e["version"]: (e.get("chrome_version") or "").split(".")[0]
                for e in get_json(CHROMEOS_FLEX_RECOVERY) if e.get("version")}
    except (FetchError, TypeError, KeyError):
        return {}


def chromeos_flex():
    """Google's official 'latest' link redirects to the current versioned image,
    e.g. …/chromeos_16805.36.0_reven_recovery_stable-channel_RevenMPKeys-v11.bin.zip.
    The redirect gives the build; the download stays on the stable 'latest' link."""
    note = "Write with the Chromebook Recovery Utility, or unzip and write the .bin to a USB drive."

    def latest_link():
        final, size = resolve(CHROMEOS_FLEX_LATEST)
        m = re.search(r"chromeos_(\d+\.\d+\.\d+)_reven", final)
        if not m:
            raise FetchError(f"{CHROMEOS_FLEX_LATEST} did not redirect to a versioned image (got {final})")
        build = m.group(1)
        milestone = _flex_milestones().get(build)
        r = Result(f"{milestone} ({build})" if milestone else build, source="dl.google.com/chromeos-flex", note=note)
        r.add(Download("Recovery image · latest stable (zipped .bin)", CHROMEOS_FLEX_LATEST, X86_64, size))
        r.diagnostics.append(f"latest.bin.zip -> {filename(final)}")
        return r

    def catalogue():
        entries = [e for e in get_json(CHROMEOS_FLEX_RECOVERY) if e.get("url")]
        if not entries:
            raise FetchError("No ChromeOS Flex images in the recovery catalogue")
        e = max(entries, key=lambda x: vkey(x.get("version", "0")))
        milestone = (e.get("chrome_version") or "").split(".")[0]
        size = e.get("zipfilesize")
        return Result(f"{milestone} ({e['version']})" if milestone else e.get("version"),
                      source="dl.google.com recovery catalogue", note=note,
                      downloads=[Download("Recovery image (zipped .bin)", e["url"], X86_64,
                                          int(size) if str(size or "").isdigit() else None)])

    return first_of(latest_link, catalogue,
                    lambda: manual("https://chromeenterprise.google/os/chromeosflex/",
                                   "Install with the Chromebook Recovery Utility."))


def opensuse():
    r = Result(source="download.opensuse.org")
    vers = []
    tw = "https://download.opensuse.org/tumbleweed/iso/"
    try:
        sha = get(tw + "openSUSE-Tumbleweed-DVD-x86_64-Current.iso.sha256")
        m = re.search(r"Snapshot(\d{8})", sha)
        if m:
            vers.append(f"Tumbleweed {m.group(1)}")
    except FetchError:
        pass
    for kind, label in (("DVD", "Offline (DVD)"), ("NET", "Net installer"),
                        ("KDE-Live", "Live · KDE Plasma"), ("GNOME-Live", "Live · GNOME"),
                        ("XFCE-Live", "Live · Xfce")):
        r.add(Download(f"Tumbleweed · {label}", f"{tw}openSUSE-Tumbleweed-{kind}-x86_64-Current.iso"))
    try:
        lv, lurl = latest_dir("https://download.opensuse.org/distribution/leap/", r"\d+\.\d+")
        found = []
        for sub in ("offline/", "iso/", "install/", "online/"):
            try:
                found += [f for f in dir_files(lurl + sub, r"(?i)leap.*x86_64.*\.iso$")
                          if not re.search(r"Build\d", f[0])]
            except FetchError:
                continue
        for n, u, _m in found:
            kind = "Offline" if re.search(r"(?i)offline|dvd", n) else "Online/Net" if re.search(r"(?i)online|net", n) else n
            r.add(Download(f"Leap {lv} · {kind}", u))
        vers.insert(0, f"Leap {lv}")
    except FetchError:
        pass
    r.version = " / ".join(vers) or None
    return r


def _minix_release(name: str, _text: str = "") -> str:
    m = re.search(r"minix_(R\d+(?:\.\d+)+\w*)", name)
    return m.group(1) if m else name


def minix3():
    def wiki():
        r = page_scan("https://wiki.minix3.org/doku.php?id=www:download:start",
                      ext=r"\.iso(\.bz2)?$", label_fn=_minix_release)
        r.downloads.sort(key=lambda d: vkey(d.label), reverse=True)  # newest release first
        if r.downloads and r.downloads[0].label.startswith("R"):
            r.version = r.downloads[0].label[1:]
        return r
    return first_of(
        wiki,
        lambda: Result("3.4.0rc6", note="Project inactive since 2014; latest is 3.4.0rc6.",
                       downloads=[Download("Download page", "https://wiki.minix3.org/doku.php?id=www:download:start",
                                           None, kind="page")], source="minix3.org"))


def redox():
    """Release images are usually compressed (…_livedisk.iso.zst, …_harddrive.img.zst)."""
    v, url = latest_dir("https://static.redox-os.org/releases/", r"\d+\.\d+\.\d+")
    r = Result(v, source="static.redox-os.org/releases")
    files = dir_files(url + "x86_64/", r"\.(iso|img)(\.(zst|gz|xz|bz2|zip))?$")
    for n, u, m in sorted(files, key=lambda f: f[0]):
        flavour = re.search(r"redox_(\w+?)_x86_64", n)
        media = ("Live ISO" if "livedisk" in n or m.group(1) == "iso"
                 else "Hard drive image" if "harddrive" in n else m.group(1).upper())
        r.add(Download(f"{pretty(flavour.group(1)) if flavour else 'Redox'} · {media}", u))
    return r


# =========================================================================== Raspberry Pi

def rpi_os():
    r = imager_pick(r"^Raspberry Pi OS")
    m = None
    for d in r.downloads:
        m = re.search(r"(\d{4}-\d{2}-\d{2})-raspios-(\w+)-arm64", filename(d.url))
        if m:
            break
    if m:
        r.version = f"{m.group(2)} {m.group(1)}"
        r.released = r.released or m.group(1)
    return r


def pi_apps():
    c = gh_latest_commit("Botspot/pi-apps")
    return Result(f"commit {c['sha']}", c["date"], note="App store installed on Raspberry Pi OS via script.",
                  downloads=[Download("Install instructions", "https://pi-apps.io/install/", ARM64, kind="page")],
                  source="github.com/Botspot/pi-apps")


def pikiss():
    c = gh_latest_commit("jmcerrejon/PiKISS")
    return Result(f"commit {c['sha']}", c["date"], note="Script collection installed via git clone.",
                  downloads=[Download("Repository", "https://github.com/jmcerrejon/PiKISS", ARM64, kind="page")],
                  source="github.com/jmcerrejon/PiKISS")


def dietpi():
    r = Result(source="github.com/MichaIng/DietPi + dietpi.com")
    try:
        rel = gh_release("MichaIng/DietPi")
        r.version, r.released = _gh_version(rel), _date(rel.get("published_at"))
    except FetchError:
        pass
    try:
        p = page_scan("https://dietpi.com/", ext=FILE_EXT_PI, arch=ARM64, include=r"RPi.*ARMv8|ARMv8.*RPi")
        r.add(*p.downloads)
    except FetchError:
        pass
    if not r.downloads:
        r.add(Download("Download page", "https://dietpi.com/#download", ARM64, kind="page"))
    return r


_FYDEOS_DEVICES = [("rpi5-fydeos", "Raspberry Pi 5 / 500 / 500+"), ("rpi4-fydeos", "Raspberry Pi 4 / 400")]
_IMAGE_URL = re.compile(r"https?://[^\s\"'<>]+?\.(?:img|bin)(?:\.(?:xz|gz|zip|7z))?(?=[\s\"'<>]|$)", re.I)


def fydeos():
    """Device pages carry the image link and its SHA-256. The link may sit in an <a>
    or only in the page's embedded data, so look for both."""
    r = Result(source="fydeos.io/download/device")
    for slug, label in _FYDEOS_DEVICES:
        url = f"https://fydeos.io/download/device/{slug}/"
        try:
            html = get(url)
        except FetchError as e:
            r.diagnostics.append(str(e))
            continue
        links = [h for h, _t in page_links(url) if _IMAGE_URL.fullmatch(h)] + _IMAGE_URL.findall(html)
        if not links:
            r.diagnostics.append(f"{url}: no image link found")
            continue
        u = links[0]
        at = html.find(filename(u))
        sha = re.search(r"\b([0-9a-fA-F]{64})\b", html[at:] if at >= 0 else html)
        r.add(Download(label, u, ARM64, checksum=checksum("sha256", sha.group(1), url) if sha else None))
        m = re.search(r"v(\d+(?:\.\d+)+)", filename(u)) or re.search(r"FydeOS\s+v?(\d+(?:\.\d+)+)", html)
        r.version = r.version or (m.group(1) if m else None)
    if not r.downloads:
        raise FetchError("; ".join(r.diagnostics) or "No FydeOS Pi images found")
    return r


def lakka():
    def mirror():
        r = Result(source="le.builds.lakka.tv")
        for board in ("RPi5.aarch64", "RPi4.aarch64"):
            try:
                files = dir_files(f"https://le.builds.lakka.tv/{board}/", r"Lakka-.*-([\d.]+)\.img\.gz$")
            except FetchError:
                continue
            v, files = _best_version_files(files)
            for n, u, _m in files:
                r.add(Download(board.split(".")[0], u, ARM64))
            r.version = r.version or v
        if not r.downloads:
            raise FetchError("No Lakka aarch64 images")
        return r
    return first_of(mirror, lambda: imager_pick(r"\bLakka\b"))


def max2play():
    """Images live on SourceForge (max2play/Raspberry_Pi). Newest file sets the
    release; other images in the same folder are variants of it."""
    files = [f for f in sf_files("max2play", "/Raspberry_Pi")
             if re.search(r"\.(zip|7z|img|img\.gz|img\.xz)$", f["name"], re.I)]
    if not files:
        raise FetchError("No images in sourceforge.net/projects/max2play/files/Raspberry_Pi")
    newest = max(files, key=lambda f: f["date"] or "")
    folder = newest["path"].rsplit("/", 1)[0]
    r = Result(source="sourceforge.net/projects/max2play", note=_sf_note(files))
    for f in (f for f in files if f["path"].rsplit("/", 1)[0] == folder):
        arch = ARM64 if re.search(r"(aarch64|arm64|64bit|64-bit)", f["name"], re.I) else None
        r.add(Download(f["name"], f["url"], arch))
        r.released = max(r.released or "", f["date"] or "") or None
    m = _SF_TOKEN.search(newest["name"]) or _SF_TOKEN.search(folder)
    r.version = m.group(1) if m else r.released
    return r


def motioneyeos():
    rel = gh_release("motioneye-project/motioneyeos")
    r = Result(_gh_version(rel), _date(rel.get("published_at")), source="github.com/motioneye-project/motioneyeos",
               note="Project archived; no new releases. Pi images are 32-bit.")
    for a in gh_assets(rel, r"raspberrypi4|raspberrypi3"):
        r.add(Download(a["name"].split("-")[1], a["browser_download_url"], "armhf", a.get("size"),
                       checksum=_gh_sum(a)))
    return r


_HAOS_BOARDS = [("rpi5-64", "Raspberry Pi 5", ARM64), ("rpi4-64", "Raspberry Pi 4", ARM64),
                ("rpi3-64", "Raspberry Pi 3", ARM64), ("generic-x86-64", "Generic x86-64 (PC)", X86_64)]


def home_assistant():
    rel = gh_release("home-assistant/operating-system")
    v = _gh_version(rel)
    r = Result(v, _date(rel.get("published_at")), source="github.com/home-assistant/operating-system")
    for board, label, arch in _HAOS_BOARDS:
        for a in gh_assets(rel, rf"^haos_{re.escape(board)}-[\d.]+\.img\.xz$"):
            r.add(Download(label, a["browser_download_url"], arch, a.get("size"), checksum=_gh_sum(a)))
    if not r.downloads:
        raise FetchError(f"No Pi/x86 images in release {v}")
    return r


LIBREELEC_RELEASES = "https://releases.libreelec.tv/"


def libreelec():
    def mirror():
        rx = r"^LibreELEC-(RPi[345])\.aarch64-([\d.]+)\.img\.gz$"
        files = dir_files(LIBREELEC_RELEASES, rx)
        r = Result(source="releases.libreelec.tv")
        for board in ("RPi5", "RPi4", "RPi3"):
            mine = [f for f in files if f[2].group(1) == board and not re.search(r"(beta|[-.]rc\d|nightly)", f[0], re.I)]  # not "rc" alone: "aarch64" contains it
            if mine:
                n, u, m = max(mine, key=lambda f: vkey(f[2].group(2)))
                r.add(Download(f"Raspberry Pi {board[-1]}", u, ARM64))
                r.version = r.version or m.group(2)
        if not r.downloads:
            raise FetchError(f"No LibreELEC aarch64 Pi images in {LIBREELEC_RELEASES}")
        return r
    return first_of(lambda: imager_pick(r"LibreELEC"), mirror)


BATOCERA_HOSTS = ("https://updates.batocera.org/", "https://mirrors.o2switch.fr/batocera/")
_BATOCERA_BOARDS = [("bcm2712", "Raspberry Pi 5", ARM64), ("bcm2711", "Raspberry Pi 4", ARM64),
                    ("x86_64", "PC (x86-64)", X86_64)]


def batocera():
    def mirror():
        r = Result(source="batocera stable/last")
        for board, label, arch in _BATOCERA_BOARDS:
            for host in BATOCERA_HOSTS:
                try:
                    files = dir_files(f"{host}{board}/stable/last/",
                                      rf"^batocera-{board}(?:-\w+?)?-(\d+)-(\d{{8}})\.img\.gz$")
                except FetchError as e:
                    r.diagnostics.append(str(e))
                    continue
                if files:
                    n, u, m = max(files, key=lambda f: f[2].group(2))
                    r.add(Download(label, u, arch))
                    r.version = r.version or m.group(1)
                    d = m.group(2)
                    r.released = max(r.released or "", f"{d[:4]}-{d[4:6]}-{d[6:]}")
                    break
        if not r.downloads:
            raise FetchError("; ".join(r.diagnostics[-3:]) or "No Batocera images found")
        return r
    return first_of(mirror, lambda: imager_pick(r"Batocera"))


def octopi():
    return first_of(lambda: imager_pick(r"OctoPi"),
                    lambda: page_scan("https://octoprint.org/download/", ext=FILE_EXT_PI, arch=ARM64))


def recalbox():
    return first_of(lambda: imager_pick(r"Recalbox"),
                    lambda: page_scan("https://www.recalbox.com/download/stable/rpi/", ext=FILE_EXT_PI, arch=ARM64,
                                      include=r"64"))


def retropie():
    return first_of(lambda: imager_pick(r"RetroPie"),
                    lambda: _retropie_gh())


def _retropie_gh():
    rel = gh_release("RetroPie/RetroPie-Setup")
    r = Result(_gh_version(rel), _date(rel.get("published_at")), source="github.com/RetroPie/RetroPie-Setup",
               note="RetroPie publishes 32-bit images only.")
    for a in gh_assets(rel, r"\.img\.gz$"):
        r.add(Download(a["name"], a["browser_download_url"], "armhf", a.get("size"), checksum=_gh_sum(a)))
    return r


def ubuntu_rpi():
    r = _ubuntu_images(lambda s: f"https://cdimage.ubuntu.com/releases/{s}/release/",
                       r"^ubuntu-([\d.]+)-preinstalled-(desktop|server)-arm64\+raspi\.img\.xz$", ARM64,
                       lambda m: m.group(2).title())
    r.source = "releases.ubuntu.com (series) + cdimage.ubuntu.com"
    return r


def volumio():
    return first_of(lambda: imager_pick(r"Volumio"),
                    lambda: page_scan("https://volumio.com/en/get-started/", ext=FILE_EXT_PI, arch=ARM64,
                                      include=r"pi"))


# =========================================================================== Tools

def systemrescue():
    files = [f for f in sf_files("systemrescuecd", "/sysresccd-x86")
             if re.search(r"^systemrescue-[\d.]+-amd64\.iso$", f["name"])]
    if not files:
        raise FetchError("No SystemRescue ISOs in feed")
    top = highest([re.search(r"-([\d.]+)-", f["name"]).group(1) for f in files])
    f = next(f for f in files if f"-{top}-" in f["name"])
    return Result(top, f["date"], [Download("ISO", f["url"])], source="sourceforge.net/projects/systemrescuecd",
                  note=_sf_note(files))


def sf_live(project: str, path: str, prefix: str) -> Result:
    """Live-system projects on SourceForge (Clonezilla, GParted): newest
    <prefix>-<ver>-<build>-amd64.iso / .zip in a stable channel."""
    rx = re.compile(rf"^{re.escape(prefix)}-([\d.]+-\d+)-amd64\.(iso|zip)$")
    files = [f for f in sf_files(project, path) if rx.search(f["name"])]
    if not files:
        raise FetchError(f"No {prefix} amd64 files in sourceforge.net/projects/{project}{path}")
    top = highest([rx.search(f["name"]).group(1) for f in files])
    r = Result(top, source=f"sourceforge.net/projects/{project}", note=_sf_note(files))
    for f in sorted((f for f in files if rx.search(f["name"]).group(1) == top), key=lambda f: not f["name"].endswith(".iso")):
        r.add(Download("Live ISO" if f["name"].endswith(".iso") else "Live ZIP (for USB)", f["url"]))
        r.released = max(r.released or "", f["date"] or "") or None
    return r


def clonezilla():
    return sf_live("clonezilla", "/clonezilla_live_stable", "clonezilla-live")


def gparted():
    return sf_live("gparted", "/gparted-live-stable", "gparted-live")


def rescuezilla():
    """One ISO per Ubuntu base; the newest base suits the newest hardware."""
    rel = gh_release("rescuezilla/rescuezilla")
    r = Result(_gh_version(rel), _date(rel.get("published_at")), source="github.com/rescuezilla/rescuezilla",
               note="Each ISO is built on a different Ubuntu base; pick the newest for recent hardware.")
    assets = gh_assets(rel, r"64bit.*\.iso$")
    for a in reversed(assets):  # newest base tends to be listed last
        m = re.search(r"64bit\.(\w+)\.iso$", a["name"])
        label = f"64-bit · Ubuntu {m.group(1).title()} base" if m else a["name"]
        r.add(Download(label, a["browser_download_url"], X86_64, a.get("size"), checksum=_gh_sum(a)))
    if not r.downloads:
        raise FetchError(f"No 64-bit ISOs in Rescuezilla release {r.version}")
    return r


def _memtest_label(name: str, _text: str = "") -> str:
    n = name.lower()
    if "usb" in n and "installer" in n:
        return "USB installer (Windows)"
    if "grub" in n:
        return "GRUB-bootable ISO (64-bit)"
    if n.endswith((".iso.zip", ".iso")):
        return "Bootable ISO (64-bit)"
    if "binaries" in n or n.endswith(".bin.zip") or n.endswith(".efi.zip"):
        return "Binaries (EFI/BIOS, 64-bit)"
    return name


def memtest86plus():
    r = Result(source="github.com/memtest86plus/memtest86plus + memtest.org")
    try:
        rel = gh_release("memtest86plus/memtest86plus")
        r.version, r.released = _gh_version(rel), _date(rel.get("published_at"))
    except FetchError as e:
        r.diagnostics.append(str(e))
    try:
        # arch=None: the generic arch filter would read the "86" in "mt86plus" as 32-bit x86
        p = page_scan("https://memtest.org/", ext=r"\.(zip|iso)$", label_fn=_memtest_label, arch=None,
                      exclude=r"(_32\.|i586|la64|loongarch|arm64|aarch64)")
        for d in p.downloads:
            d.arch = X86_64
        r.add(*p.downloads)
        r.version = r.version or p.version
    except FetchError as e:
        r.diagnostics.append(str(e))
    if not r.version and not r.downloads:
        raise FetchError(" | ".join(r.diagnostics) or "Memtest86+ not found")
    return r


def rufus():
    rel = gh_release("pbatard/rufus")
    r = Result(_gh_version(rel), _date(rel.get("published_at")), source="github.com/pbatard/rufus",
               note="Windows tool.")
    for a in gh_assets(rel, r"^rufus-[\d.]+p?\.exe$"):
        r.add(Download("Portable" if a["name"].endswith("p.exe") else "Standard", a["browser_download_url"],
                       X86_64, a.get("size"), kind="installer", checksum=_gh_sum(a)))
    return r


def ventoy():
    rel = gh_release("ventoy/Ventoy")
    r = Result(_gh_version(rel), _date(rel.get("published_at")), source="github.com/ventoy/Ventoy")
    for a in gh_assets(rel, r"-(linux\.tar\.gz|windows\.zip|livecd\.iso)$"):
        lbl = "Linux" if "linux" in a["name"] else "Windows" if "windows" in a["name"] else "LiveCD"
        r.add(Download(lbl, a["browser_download_url"], X86_64, a.get("size"), checksum=_gh_sum(a)))
    return r


# =========================================================================== registry

@dataclass(frozen=True)
class Source:
    id: str
    name: str
    group: str
    homepage: str
    check: Callable[[], Result]
    parent: str | None = None  # for sub-entries like Pi-Apps under Raspberry Pi OS


A, D, F, B, O, P, T = ("Arch-based", "Debian-based", "Fedora-based", "BSD-based", "Other",
                       "Raspberry Pi", "Tools")
GROUPS = [A, D, F, B, O, P, T]
TARGET_ARCH = {A: X86_64, D: X86_64, F: X86_64, B: X86_64, O: X86_64, P: ARM64, T: X86_64}

SOURCES: list[Source] = [
    Source("arch", "Arch", A, "https://archlinux.org/download/", arch),
    Source("blendos", "blendOS", A, "https://blendos.co/", blendos),
    Source("cachyos", "CachyOS", A, "https://cachyos.org/", cachyos),
    Source("endeavouros", "EndeavourOS", A, "https://endeavouros.com/", endeavouros),
    Source("garuda", "Garuda Linux", A, "https://garudalinux.org/editions", garuda),
    Source("mainstream", "Mainstream", A, "https://mainstreamos.org/", mainstream),
    Source("manjaro", "Manjaro", A, "https://manjaro.org/products/download/x86", manjaro),
    Source("omarchy", "Omarchy", A, "https://omarchy.org/", omarchy),
    Source("omakub", "Omakub", A, "https://omakub.org/", omakub),
    Source("blackarch", "BlackArch", A, "https://blackarch.org/downloads.html", blackarch),

    Source("debian", "Debian", D, "https://www.debian.org/CD/http-ftp/#stable", debian),
    Source("commodore-os", "Commodore OS", D, "https://www.commodoreos.net/CommodoreOS.aspx", commodore_os),
    Source("elementary", "elementary OS", D, "https://elementary.io/", elementary),
    Source("herizon", "Herizon Linux", D, "https://jehorizon.com/herizon-linux/download/", herizon),
    Source("kali", "Kali Linux", D, "https://www.kali.org/get-kali/#kali-installer-images", kali),
    Source("kicksecure", "Kicksecure", D, "https://www.kicksecure.com/", kicksecure),
    Source("linux-mint", "Linux Mint", D, "https://linuxmint.com/download.php", linux_mint),
    Source("lordos", "LordOS", D, "https://lordos.org/#download", lordos),
    Source("mx-linux", "MX Linux", D, "https://mxlinux.org/download-links/", mx_linux),
    Source("parrot", "Parrot Security", D, "https://parrotsec.org/download/", parrot),
    Source("pop-os", "Pop!_OS", D, "https://pop.system76.com/", pop_os),
    Source("pureos", "PureOS", D, "https://pureos.net/", pureos),
    Source("osgeolive", "OSGeoLive", D, "https://live.osgeo.org/en/download.html", osgeolive),
    Source("q4os", "Q4OS", D, "https://q4os.org/downloads1.html", q4os),
    Source("tails", "Tails", D, "https://tails.net/install/download/index.en.html", tails),
    Source("truenas", "TrueNAS", D, "https://www.truenas.com/download/", truenas),
    Source("proxmox-ve", "Proxmox VE", D, "https://www.proxmox.com/en/downloads", proxmox_ve),
    Source("ubuntu", "Ubuntu", D, "https://ubuntu.com/download/desktop", ubuntu),
    Source("ubuntu-studio", "Ubuntu Studio", D, "https://ubuntustudio.org/download/", ubuntu_studio),
    Source("kubuntu", "Kubuntu", D, "https://kubuntu.org/download/", kubuntu),
    Source("xubuntu", "Xubuntu", D, "https://xubuntu.org/download/", xubuntu),
    Source("lubuntu", "Lubuntu", D, "https://lubuntu.me/downloads/", lubuntu),
    Source("ubuntu-mate", "Ubuntu MATE", D, "https://ubuntu-mate.org/download/", ubuntu_mate),
    Source("ubuntu-budgie", "Ubuntu Budgie", D, "https://ubuntubudgie.org/downloads/", ubuntu_budgie),
    Source("ubuntu-unity", "Ubuntu Unity", D, "https://ubuntuunity.org/download/", ubuntu_unity),
    Source("ubuntu-cinnamon", "Ubuntu Cinnamon", D, "https://ubuntucinnamon.org/download/", ubuntu_cinnamon),
    Source("edubuntu", "Edubuntu", D, "https://edubuntu.org/download", edubuntu),
    Source("ubuntudde", "UbuntuDDE", D, "https://ubuntudde.com/download/", ubuntudde),
    Source("wubuntu", "Wubuntu", D, "https://wubuntu.org/download/", wubuntu),
    Source("ubuntu-touch", "Ubuntu Touch", D, "https://devices.ubuntu-touch.io/", ubuntu_touch),
    Source("vanilla-os", "Vanilla OS", D, "https://vanillaos.org/", vanilla_os),
    Source("zorin", "Zorin OS", D, "https://zorin.com/os/download/", zorin),
    Source("openmediavault", "OpenMediaVault", D, "https://www.openmediavault.org/download.html", openmediavault),
    Source("whonix", "Whonix", D, "https://www.whonix.org/wiki/Download", whonix),

    Source("fedora", "Fedora", F, "https://fedoraproject.org/workstation/download", fedora),
    Source("fedora-kinoite", "Fedora Kinoite", F, "https://fedoraproject.org/atomic-desktops/kinoite/", fedora_kinoite),
    Source("fedora-silverblue", "Fedora Silverblue", F, "https://fedoraproject.org/atomic-desktops/silverblue/",
           fedora_silverblue),
    Source("almalinux", "AlmaLinux", F, "https://almalinux.org/get-almalinux/", almalinux),
    Source("rocky", "Rocky Linux", F, "https://rockylinux.org/download", rocky),
    Source("centos-stream", "CentOS Stream", F, "https://www.centos.org/download/", centos_stream),
    Source("bazzite", "Bazzite", F, "https://bazzite.gg/", bazzite),
    Source("qubes", "Qubes OS", F, "https://www.qubes-os.org/downloads/", qubes),

    Source("freebsd", "FreeBSD", B, "https://www.freebsd.org/where/", freebsd),
    Source("openbsd", "OpenBSD", B, "https://www.openbsd.org/faq/faq4.html#Download", openbsd),
    Source("netbsd", "NetBSD", B, "https://www.netbsd.org/releases/", netbsd),
    Source("opnsense", "OPNsense", B, "https://opnsense.org/download/", opnsense),

    Source("alpine", "Alpine Linux", O, "https://www.alpinelinux.org/downloads/", alpine),
    Source("haiku", "Haiku", O, "https://www.haiku-os.org/", haiku),
    Source("lfs", "Linux From Scratch", O, "https://www.linuxfromscratch.org/index.html", lfs),
    Source("nixos", "NixOS", O, "https://nixos.org/download/", nixos),
    Source("opensuse", "openSUSE", O, "https://www.opensuse.org/", opensuse),
    Source("minix3", "MINIX 3", O, "https://www.minix3.org/", minix3),
    Source("redox", "Redox OS", O, "https://www.redox-os.org/", redox),
    Source("slackware", "Slackware", O, "http://www.slackware.com/getslack/", slackware),
    Source("gentoo", "Gentoo", O, "https://www.gentoo.org/downloads/", gentoo),
    Source("puppy", "Puppy Linux", O, "https://puppylinux-woof-ce.github.io/", puppy),
    Source("openindiana", "OpenIndiana", O, "https://www.openindiana.org/downloads/", openindiana),
    Source("reactos", "ReactOS", O, "https://reactos.org/download/", reactos),
    Source("freedos", "FreeDOS", O, "https://www.freedos.org/download/", freedos),
    Source("chromeos-flex", "ChromeOS Flex", O, "https://chromeenterprise.google/os/chromeosflex/", chromeos_flex),

    Source("rpi-os", "Raspberry Pi OS", P, "https://www.raspberrypi.com/software/", rpi_os),
    Source("pi-apps", "Pi-Apps", P, "https://pi-apps.io/", pi_apps, parent="rpi-os"),
    Source("pikiss", "PiKISS", P, "https://github.com/jmcerrejon/PiKISS", pikiss, parent="rpi-os"),
    Source("dietpi", "DietPi", P, "https://dietpi.com/#download", dietpi),
    Source("home-assistant", "Home Assistant OS", P, "https://www.home-assistant.io/installation/", home_assistant),
    Source("libreelec", "LibreELEC", P, "https://libreelec.tv/downloads/", libreelec),
    Source("batocera", "Batocera", P, "https://batocera.org/download", batocera),
    Source("fydeos", "FydeOS", P, "https://fydeos.io/download/sbc/", fydeos),
    Source("lakka", "Lakka", P, "https://www.lakka.tv/get/", lakka),
    Source("max2play", "Max2Play", P, "https://www.max2play.com/en/", max2play),
    Source("motioneyeos", "motionEyeOS", P, "https://github.com/motioneye-project/motioneyeos", motioneyeos),
    Source("octopi", "OctoPi (OctoPrint)", P, "https://octoprint.org/download/", octopi),
    Source("recalbox", "Recalbox", P, "https://www.recalbox.com/download/stable/rpi/", recalbox),
    Source("retropie", "RetroPie", P, "https://retropie.org.uk/", retropie),
    Source("ubuntu-rpi", "Ubuntu for Raspberry Pi", P, "https://ubuntu.com/download/raspberry-pi", ubuntu_rpi),
    Source("volumio", "Volumio", P, "https://volumio.com/en/get-started/", volumio),

    Source("systemrescue", "SystemRescue", T, "https://www.system-rescue.org/Download/", systemrescue),
    Source("clonezilla", "Clonezilla", T, "https://clonezilla.org/downloads.php", clonezilla),
    Source("memtest86plus", "Memtest86+", T, "https://memtest.org/", memtest86plus),
    Source("gparted", "GParted Live", T, "https://gparted.org/download.php", gparted),
    Source("rescuezilla", "Rescuezilla", T, "https://rescuezilla.com/download", rescuezilla),
    Source("rufus", "Rufus", T, "https://rufus.ie/en/#download", rufus),
    Source("ventoy", "Ventoy", T, "https://www.ventoy.net/en/download.html", ventoy),
]


# One-line descriptions shown under each card title (keep them short).
DESCRIPTIONS: dict[str, str] = {
    # Arch-based
    "arch": "Lightweight, rolling-release, do-it-yourself distribution.",
    "blendos": "Immutable Arch-based OS that blends packages from other distros.",
    "cachyos": "Performance-tuned Arch with optimized kernels and packages.",
    "endeavouros": "Close-to-vanilla Arch with a friendly installer.",
    "garuda": "Gaming-focused Arch with Btrfs snapshots and many editions.",
    "mainstream": "Arch-based desktop distribution.",
    "manjaro": "User-friendly Arch-based distro with tested, staged updates.",
    "omarchy": "Opinionated Arch + Hyprland setup by DHH.",
    "omakub": "Opinionated developer setup script for Ubuntu by DHH.",
    "blackarch": "Arch-based penetration testing distro with thousands of tools.",
    # Debian-based
    "debian": "The universal operating system; stable, community-run.",
    "commodore-os": "Commodore-themed retro desktop based on Linux Mint.",
    "elementary": "Ubuntu-based, macOS-like Pantheon desktop.",
    "herizon": "Debian 13 desktop with a built-in private, on-device AI assistant.",
    "kali": "Penetration testing and security auditing; Purple adds defensive tools.",
    "kicksecure": "Security-hardened Debian from the Whonix developers.",
    "linux-mint": "Ubuntu-based classic desktop; LMDE is the Debian edition.",
    "lordos": "Debian-based OS with its own desktop, display server and Wayland compositor.",
    "mx-linux": "Midweight Debian-based distro with handy MX tools.",
    "parrot": "Debian-based OS for security, privacy and development.",
    "pop-os": "System76's Ubuntu-based OS with the COSMIC desktop.",
    "pureos": "Purism's FSF-endorsed, privacy-focused Debian derivative.",
    "osgeolive": "Live system bundling open-source geospatial software.",
    "q4os": "Lightweight Debian-based OS with Plasma or Trinity.",
    "tails": "Amnesic live OS that routes everything through Tor.",
    "truenas": "ZFS-based network storage OS (Community Edition).",
    "proxmox-ve": "Debian-based virtualization platform for KVM VMs and LXC containers.",
    "ubuntu": "Canonical's popular desktop and server distribution.",
    "ubuntu-studio": "Ubuntu flavour for audio, video and graphics work.",
    "kubuntu": "Official Ubuntu flavour with the KDE Plasma desktop.",
    "xubuntu": "Official Ubuntu flavour with the lightweight Xfce desktop.",
    "lubuntu": "Official Ubuntu flavour with LXQt, aimed at older hardware.",
    "ubuntu-mate": "Official Ubuntu flavour with the traditional MATE desktop.",
    "ubuntu-budgie": "Official Ubuntu flavour with the modern Budgie desktop.",
    "ubuntu-unity": "Official Ubuntu flavour keeping the classic Unity desktop.",
    "ubuntu-cinnamon": "Official Ubuntu flavour with the Cinnamon desktop.",
    "edubuntu": "Official Ubuntu flavour packed with education software.",
    "ubuntudde": "Ubuntu remix with the Deepin desktop.",
    "wubuntu": "Ubuntu-based distro styled to look like Windows.",
    "ubuntu-touch": "Community mobile Ubuntu for phones and tablets.",
    "vanilla-os": "Immutable, Debian-based GNOME desktop.",
    "zorin": "Polished Ubuntu-based desktop for Windows and macOS switchers.",
    "openmediavault": "Debian-based network-attached storage (NAS) system.",
    "whonix": "Tor-isolated desktop delivered as a pair of virtual machines.",
    # Fedora-based
    "fedora": "Cutting-edge community distro sponsored by Red Hat.",
    "fedora-kinoite": "Immutable Fedora with KDE Plasma.",
    "fedora-silverblue": "Immutable Fedora with GNOME.",
    "almalinux": "Community, RHEL-compatible enterprise distribution.",
    "rocky": "RHEL-compatible enterprise distribution, community-governed by the RESF.",
    "centos-stream": "Upstream development branch for the next RHEL minor release.",
    "bazzite": "Fedora Atomic-based gaming OS from Universal Blue.",
    "qubes": "Security through isolation using Xen virtual machines.",
    # BSD-based
    "freebsd": "Performance-focused Unix-like OS for servers and desktops (not Linux).",
    "openbsd": "Security-focused, code-audited Unix-like OS (not Linux).",
    "netbsd": "Highly portable Unix-like OS that runs on many platforms (not Linux).",
    "opnsense": "FreeBSD-based firewall and router platform (not Linux).",
    # Other
    "alpine": "Small, security-oriented distro built on musl and BusyBox.",
    "nixos": "Declarative, reproducible system built on the Nix package manager.",
    "haiku": "Open-source successor to BeOS (not Linux).",
    "lfs": "Step-by-step book for building Linux from source.",
    "opensuse": "Tumbleweed (rolling) and Leap (stable) from SUSE's community.",
    "minix3": "Microkernel Unix-like OS for reliability research (not Linux).",
    "redox": "Unix-like microkernel OS written in Rust (not Linux).",
    "slackware": "The oldest surviving Linux distribution; simple and Unix-like.",
    "gentoo": "Source-based distro built and tuned with the Portage package manager.",
    "puppy": "Tiny distro that runs entirely from RAM on old or modest PCs.",
    "openindiana": "Community continuation of OpenSolaris on the illumos kernel (not Linux).",
    "reactos": "Open-source OS aiming for Windows app and driver compatibility (not Linux).",
    "freedos": "Free DOS-compatible OS for legacy software, games and BIOS updates.",
    "chromeos-flex": "Google's ChromeOS for ordinary PCs and Macs.",
    # Raspberry Pi
    "rpi-os": "Official Debian-based OS for Raspberry Pi.",
    "pi-apps": "App store for Raspberry Pi OS.",
    "pikiss": "Scripts that simplify installing software on a Pi.",
    "dietpi": "Lightweight, optimized Debian for single-board computers.",
    "home-assistant": "Home automation appliance OS for Pi and PC.",
    "libreelec": "Just-enough OS for the Kodi media centre.",
    "batocera": "Plug-and-play retro gaming OS for Pi and PC.",
    "fydeos": "ChromiumOS-based OS with Android app support.",
    "lakka": "Turns a Pi into a retro console with RetroArch.",
    "max2play": "Pi image for audio streaming and media playback.",
    "motioneyeos": "Video surveillance OS for Pi cameras (archived).",
    "octopi": "Pi image that runs OctoPrint to control 3D printers.",
    "recalbox": "Retro-gaming OS with a console-style interface.",
    "retropie": "Retro-gaming setup built on EmulationStation and RetroArch.",
    "ubuntu-rpi": "Ubuntu Desktop and Server images for Raspberry Pi.",
    "volumio": "Audiophile music player OS.",
    # Tools
    "systemrescue": "Live rescue system for repairing disks and systems.",
    "clonezilla": "Disk imaging and cloning live system.",
    "memtest86plus": "Bootable memory (RAM) tester.",
    "gparted": "Live system for resizing and managing disk partitions.",
    "rescuezilla": "Point-and-click disk imaging and recovery (Clonezilla-compatible).",
    "rufus": "Windows utility for creating bootable USB drives.",
    "ventoy": "Boot many ISO files from one USB drive.",
}
