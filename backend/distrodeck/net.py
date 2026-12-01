"""HTTP + parsing helpers shared by all distro handlers (stdlib only)."""
from __future__ import annotations

import gzip
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from urllib.parse import quote, unquote, urljoin, urlparse

USER_AGENT = "DistroDeck/1.0 (+https://github.com/psiborg/DistroDeck; Linux ISO version checker)"

# --------------------------------------------------------------------------- TLS
# Certificate verification is never disabled. Some servers send an incomplete
# chain (no intermediate certificate). Browsers and the OS verifier fetch the
# missing piece, Python's OpenSSL does not. Two optional, pip-installable helpers:
#   • truststore – verify with the OS (Windows/macOS) certificate store and logic,
#                  which fills in missing intermediates. Preferred.
#   • certifi    – Mozilla's CA bundle, used as a one-time retry on failure.
import ssl  # noqa: E402

TLS_BACKEND = "python"
try:  # pragma: no cover - depends on what's installed
    import truststore  # type: ignore

    truststore.inject_into_ssl()
    TLS_BACKEND = "truststore (OS certificate store)"
except ImportError:
    pass

try:  # pragma: no cover
    import certifi  # type: ignore

    _CERTIFI_CTX = ssl.create_default_context(cafile=certifi.where())
except ImportError:
    _CERTIFI_CTX = None

TLS_HINT = ("certificate chain could not be verified by Python. Install the optional 'truststore' "
            "package (pip install truststore) so the OS certificate store is used")


def _is_cert_error(e: BaseException) -> bool:
    reason = getattr(e, "reason", e)
    return isinstance(reason, ssl.SSLCertVerificationError) or "CERTIFICATE_VERIFY_FAILED" in str(e)


def _urlopen(req, timeout):
    """urlopen that retries a certificate failure once with certifi's CA bundle."""
    try:
        return urllib.request.urlopen(req, timeout=timeout)
    except (urllib.error.URLError, ssl.SSLError) as e:
        if _CERTIFI_CTX is not None and _is_cert_error(e) and not isinstance(e, urllib.error.HTTPError):
            return urllib.request.urlopen(req, timeout=timeout, context=_CERTIFI_CTX)
        raise
TIMEOUT = 25
RETRIES = 3


class FetchError(Exception):
    """Raised when a URL cannot be fetched or parsed."""


# --------------------------------------------------------------------------- fetch

_cache: dict[str, str] = {}
_cache_lock = threading.Lock()
_inflight: dict[str, threading.Lock] = {}
_failed: dict[str, FetchError] = {}


def clear_cache() -> None:
    with _cache_lock:
        _cache.clear()
        _inflight.clear()
        _failed.clear()
        _exists.clear()
        _redirects.clear()


# --------------------------------------------------------------------------- recording
# A recorder captures every response one check sees (cache hits and failures
# included) so it can be replayed offline as a regression test. Thread-local,
# because checks run concurrently.

_tls = threading.local()


class Recorder:
    def __init__(self):
        self.responses: dict[str, dict] = {}
        self.exists: dict[str, list] = {}
        self.redirects: dict[str, list] = {}

    def response(self, url: str, text: str | None = None, error: str | None = None):
        if url not in self.responses:
            self.responses[url] = {"error": error} if error is not None else {"text": text}


def start_recording() -> Recorder:
    _tls.recorder = Recorder()
    return _tls.recorder


def stop_recording() -> None:
    _tls.recorder = None


def _recorder() -> Recorder | None:
    return getattr(_tls, "recorder", None)


# Replay mode: answer file_exists() from recorded data instead of the network.
REPLAY_EXISTS: dict[str, tuple[bool, int | None]] | None = None
REPLAY_REDIRECTS: dict[str, tuple[str, int | None]] | None = None


def get(url: str) -> str:
    """GET a URL as text. Results are cached for the duration of one run,
    and concurrent requests for the same URL share a single download."""
    rec = _recorder()
    try:
        text = _get_cached(url)
    except FetchError as e:
        if rec:
            rec.response(url, error=str(e))
        raise
    if rec:
        rec.response(url, text=text)
    return text


def _get_cached(url: str) -> str:
    with _cache_lock:
        if url in _cache:
            return _cache[url]
        lock = _inflight.setdefault(url, threading.Lock())
    with lock:
        with _cache_lock:
            if url in _cache:
                return _cache[url]
            if url in _failed:  # don't re-hammer a URL that already failed this run
                raise _failed[url]
        try:
            text = _download(url)
        except FetchError as e:
            with _cache_lock:
                _failed[url] = e
            raise
        with _cache_lock:
            _cache[url] = text
        return text


def _download(url: str) -> str:
    headers = {"User-Agent": USER_AGENT, "Accept-Encoding": "gzip"}
    host = urlparse(url).hostname or ""
    if host == "api.github.com":
        headers["Accept"] = "application/vnd.github+json"
        token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
        if token:
            headers["Authorization"] = f"Bearer {token}"
    last: Exception | None = None
    for attempt in range(RETRIES):
        try:
            req = urllib.request.Request(url, headers=headers)
            with _urlopen(req, TIMEOUT) as resp:
                data = resp.read()
                if resp.headers.get("Content-Encoding") == "gzip":
                    data = gzip.decompress(data)
                charset = resp.headers.get_content_charset() or "utf-8"
                return data.decode(charset, errors="replace")
        except urllib.error.HTTPError as e:
            # Client errors won't fix themselves on retry (except timeout / rate limit).
            if 400 <= e.code < 500 and e.code not in (408, 429):
                raise FetchError(f"HTTP {e.code} {e.reason} for {url}") from None
            last = e
        except Exception as e:  # network errors, timeouts, TLS
            if _is_cert_error(e):  # deterministic: retrying won't help
                hint = "" if TLS_BACKEND != "python" else f"; {TLS_HINT}"
                raise FetchError(f"TLS error for {url}: {getattr(e, 'reason', e)}{hint}") from None
            last = e
        time.sleep(1.5 * (attempt + 1))
    raise FetchError(f"{type(last).__name__}: {last} ({url})")


_exists: dict[str, tuple[bool, int | None]] = {}


def file_exists(url: str) -> tuple[bool, int | None]:
    """(exists, size) for a download URL without fetching it: HEAD first, then a
    1-byte ranged GET for servers that reject HEAD. Cached per run."""
    rec = _recorder()
    if REPLAY_EXISTS is not None:
        result = tuple(REPLAY_EXISTS.get(url, (False, None)))
        if rec:
            rec.exists[url] = list(result)
        return result
    with _cache_lock:
        cached = _exists.get(url)
    if cached is not None:
        if rec:
            rec.exists[url] = list(cached)
        return cached
    result: tuple[bool, int | None] = (False, None)
    for method, extra in (("HEAD", {}), ("GET", {"Range": "bytes=0-0"})):
        req = urllib.request.Request(url, method=method, headers={"User-Agent": USER_AGENT, **extra})
        try:
            with _urlopen(req, TIMEOUT) as resp:
                size = resp.headers.get("Content-Length")
                rng = resp.headers.get("Content-Range")  # "bytes 0-0/123456"
                if rng and "/" in rng and rng.rsplit("/", 1)[1].isdigit():
                    size = rng.rsplit("/", 1)[1]
                ctype = (resp.headers.get("Content-Type") or "").lower()
                if "text/html" in ctype:  # soft-404 page, not a file
                    break
                result = (True, int(size) if size and size.isdigit() and int(size) > 1 else None)
                break
        except urllib.error.HTTPError as e:
            if e.code in (405, 403, 501) and method == "HEAD":
                continue  # try the ranged GET
            break
        except Exception:  # noqa: BLE001 - treat network trouble as "not confirmed"
            break
    with _cache_lock:
        _exists[url] = result
    if rec:
        rec.exists[url] = list(result)
    return result


_redirects: dict[str, tuple[str, int | None]] = {}


def resolve(url: str) -> tuple[str, int | None]:
    """Follow redirects without downloading the body: (final URL without query, size).
    Used for 'latest' aliases that redirect to a versioned file. Cached per run."""
    rec = _recorder()
    if REPLAY_REDIRECTS is not None:
        if url not in REPLAY_REDIRECTS:
            raise FetchError(f"not recorded: {url}")
        result = tuple(REPLAY_REDIRECTS[url])
    else:
        with _cache_lock:
            result = _redirects.get(url)
        if result is None:
            result, last = None, None
            for method, extra in (("HEAD", {}), ("GET", {"Range": "bytes=0-0"})):
                req = urllib.request.Request(url, method=method, headers={"User-Agent": USER_AGENT, **extra})
                try:
                    with _urlopen(req, TIMEOUT) as resp:
                        size = resp.headers.get("Content-Length")
                        rng = resp.headers.get("Content-Range")
                        if rng and "/" in rng and rng.rsplit("/", 1)[1].isdigit():
                            size = rng.rsplit("/", 1)[1]
                        final = resp.geturl().split("?", 1)[0].split("#", 1)[0]
                        result = (final, int(size) if size and size.isdigit() and int(size) > 1 else None)
                        break
                except urllib.error.HTTPError as e:
                    last = e
                    if e.code in (405, 403, 501) and method == "HEAD":
                        continue
                    break
                except Exception as e:  # noqa: BLE001
                    last = e
                    break
            if result is None:
                raise FetchError(f"Could not resolve {url}: {last}")
            with _cache_lock:
                _redirects[url] = result
    if rec:
        rec.redirects[url] = list(result)
    return result


def get_json(url: str):
    try:
        return json.loads(get(url))
    except json.JSONDecodeError as e:
        raise FetchError(f"Bad JSON from {url}: {e}") from None


# --------------------------------------------------------------------------- versions

def vkey(s: str):
    """Natural sort key: '10.1' > '9.7', 'r1beta5' > 'r1beta4'."""
    return [(0, int(p), "") if p.isdigit() else (1, 0, p.lower())
            for p in re.split(r"(\d+)", s) if p]


def highest(items, key=lambda x: x):
    items = list(items)
    if not items:
        return None
    return max(items, key=lambda x: vkey(key(x)))


# --------------------------------------------------------------------------- HTML links

class _LinkParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links: list[tuple[str, str]] = []
        self._href: str | None = None
        self._text: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            href = dict(attrs).get("href")
            if href:
                self._href, self._text = href, []

    def handle_data(self, data):
        if self._href is not None:
            self._text.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self._href is not None:
            self.links.append((self._href, "".join(self._text).strip()))
            self._href = None


def parse_links(html: str, base: str) -> list[tuple[str, str]]:
    """Return [(absolute_url, link_text)] for every <a href>, de-duplicated."""
    p = _LinkParser()
    p.feed(html)
    seen, out = set(), []
    for href, text in p.links:
        if href.startswith(("javascript:", "mailto:", "#")):
            continue
        url = urljoin(base, href.strip())
        if url not in seen:
            seen.add(url)
            out.append((url, text))
    return out


def page_links(url: str) -> list[tuple[str, str]]:
    return parse_links(get(url), url)


def parse_listing(html: str, base: str) -> list[tuple[str, str, bool]]:
    """Parse an Apache/nginx/lighttpd/MirrorCache directory index.
    Returns [(name, absolute_url, is_dir)] for direct children of `base`."""
    if not base.endswith("/"):
        base += "/"
    out, seen = [], set()
    for url, _ in parse_links(html, base):
        url = url.split("?")[0].split("#")[0]
        if not url.startswith(base) or url == base:
            continue
        rest = url[len(base):]
        is_dir = rest.endswith("/")
        name = unquote(rest.rstrip("/"))
        if not name or "/" in name or name in ("..", ".") or name in seen:
            continue
        seen.add(name)
        out.append((name, url, is_dir))
    return out


def listing(url: str) -> list[tuple[str, str, bool]]:
    if not url.endswith("/"):
        url += "/"
    return parse_listing(get(url), url)


def latest_dir(url: str, pattern: str) -> tuple[str, str]:
    """Highest-versioned child directory whose name fully matches `pattern`."""
    rx = re.compile(pattern)
    dirs = [(n, u) for n, u, _d in listing(url) if rx.fullmatch(n)]
    best = highest(dirs, key=lambda d: d[0])
    if not best:
        raise FetchError(f"No directory matching {pattern!r} in {url}")
    u = best[1] if best[1].endswith("/") else best[1] + "/"
    return best[0], u


def dir_files(url: str, pattern: str):
    """Files in a listing whose name matches `pattern` -> [(name, url, match)]."""
    rx = re.compile(pattern)
    out = []
    for n, u, is_dir in listing(url):
        if is_dir:
            continue
        m = rx.search(n)
        if m:
            out.append((n, u, m))
    return out


# --------------------------------------------------------------------------- GitHub

def gh_release(repo: str, prerelease: bool = False) -> dict:
    if prerelease:
        rels = get_json(f"https://api.github.com/repos/{repo}/releases?per_page=10")
        rels = [r for r in rels if not r.get("draft")]
        if not rels:
            raise FetchError(f"No releases for {repo}")
        return rels[0]
    return get_json(f"https://api.github.com/repos/{repo}/releases/latest")


def gh_assets(release: dict, pattern: str) -> list[dict]:
    rx = re.compile(pattern)
    return [a for a in release.get("assets", []) if rx.search(a["name"])]


def gh_latest_commit(repo: str) -> dict:
    commits = get_json(f"https://api.github.com/repos/{repo}/commits?per_page=1")
    c = commits[0]
    return {"sha": c["sha"][:7], "date": c["commit"]["committer"]["date"][:10]}


def gh_latest_tag(repo: str) -> str:
    tags = get_json(f"https://api.github.com/repos/{repo}/tags?per_page=30")
    if not tags:
        raise FetchError(f"No tags for {repo}")
    return highest([t["name"] for t in tags])


# --------------------------------------------------------------------------- SourceForge

def parse_sf_rss(xml_text: str, project: str) -> list[dict]:
    preview = " ".join(xml_text[:120].split())
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as e:
        raise FetchError(f"Not an RSS feed for {project} ({e}); response starts: {preview!r}") from None
    if root.tag.lower() != "rss":
        raise FetchError(f"Not an RSS feed for {project} (got <{root.tag}>); response starts: {preview!r}")
    items = []
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        link = (it.findtext("link") or "").strip()
        if not title:
            continue
        items.append({
            "path": title,
            "name": title.rsplit("/", 1)[-1],
            "url": link or f"https://sourceforge.net/projects/{project}/files{quote(title)}/download",
            "date": _rfc822_to_iso(it.findtext("pubDate")),
        })
    return items


def sf_feed_urls(project: str, path: str = "/") -> list[str]:
    """RSS URL variants, most standard first. (An oversized `limit` gets HTTP 400.)"""
    base = f"https://sourceforge.net/projects/{project}/rss?path={quote(path)}"
    return [base, base + "&limit=100"]


def sf_best_release(project: str) -> list[dict]:
    """SourceForge's 'download latest' pointer: one file, but a separate endpoint
    from the RSS feed, so it still works when the feed is rejected."""
    j = get_json(f"https://sourceforge.net/projects/{project}/best_release.json")
    out, seen = [], set()
    for rel in [j.get("release") or {}, *(j.get("platform_releases") or {}).values()]:
        fn = (rel or {}).get("filename")
        if not fn or fn in seen:
            continue
        seen.add(fn)
        out.append({
            "path": fn,
            "name": fn.rsplit("/", 1)[-1],
            "url": rel.get("url") or f"https://sourceforge.net/projects/{project}/files{quote(fn)}/download",
            "date": (rel.get("date") or "")[:10] or None,
            "fallback": True,
        })
    return out


def sf_files(project: str, path: str = "/") -> list[dict]:
    """Files under `path` from the project's RSS feed (newest first, ~100 max).
    Falls back to best_release.json if every feed URL is rejected."""
    errors = []
    for url in sf_feed_urls(project, path):
        try:
            items = parse_sf_rss(get(url), project)
        except FetchError as e:
            errors.append(str(e))
            continue
        if items:
            return items
        errors.append(f"Empty feed: {url}")
    try:
        items = [i for i in sf_best_release(project) if i["path"].startswith(path.rstrip("/") + "/")]
    except FetchError as e:
        errors.append(str(e))
        items = []
    if items:
        return items
    raise FetchError(" | ".join(errors))


def _rfc822_to_iso(s: str | None) -> str | None:
    if not s:
        return None
    from email.utils import parsedate_to_datetime
    try:
        return parsedate_to_datetime(s).date().isoformat()
    except (TypeError, ValueError):
        return None


# --------------------------------------------------------------------------- small parsers

def parse_meta_release(text: str) -> list[dict]:
    """Ubuntu changelogs meta-release format: RFC822-ish blocks."""
    blocks = []
    for chunk in re.split(r"\n\s*\n", text.strip()):
        d = dict(re.findall(r"^([\w-]+):\s*(.*)$", chunk, re.M))
        if d.get("Dist"):
            blocks.append(d)
    return blocks


def parse_simple_yaml_list(text: str) -> list[dict]:
    """Enough YAML for Alpine's latest-releases.yaml (a list of flat mappings)."""
    entries: list[dict] = []
    cur: dict | None = None
    for line in text.splitlines():
        if line.strip() == "-":  # bare list marker, keys follow on indented lines
            cur = {}
            entries.append(cur)
            continue
        m = re.match(r"^(-\s+|\s+)([\w-]+):\s*(.*)$", line)
        if not m:
            continue
        if m.group(1).lstrip().startswith("-"):
            cur = {}
            entries.append(cur)
        if cur is not None:
            cur[m.group(2)] = m.group(3).strip().strip("'\"")
    return entries
