"""Offline tests: handlers run against fixture responses seeded into the fetch cache.

    python -m unittest discover -s tests -v
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from distrodeck import model, net, runner, sources  # noqa: E402
from distrodeck.net import FetchError  # noqa: E402


def dirlist(*names):
    rows = "".join(f'<a href="{n}">{n}</a>\n' for n in names)
    return f'<html><body><a href="../">../</a>\n{rows}</body></html>'


def seed(mapping):
    net.clear_cache()
    model.reset_imager_cache()
    for url, body in mapping.items():
        net._cache[url] = body if isinstance(body, str) else json.dumps(body)


def _offline(url):
    raise FetchError(f"offline: {url}")


class Base(unittest.TestCase):
    def setUp(self):
        self._orig = net._download
        net._download = _offline

    def tearDown(self):
        net._download = self._orig
        net.clear_cache()


class Helpers(Base):
    def test_vkey_ordering(self):
        self.assertEqual(net.highest(["9.7", "10.1", "10.0"]), "10.1")
        self.assertEqual(net.highest(["r1beta4", "r1beta5"]), "r1beta5")
        self.assertEqual(net.highest(["22.04", "24.04.3", "24.04.10"]), "24.04.10")

    def test_parse_listing_children_only(self):
        html = dirlist("22.1/", "22.2/", "file.iso", "?C=N;O=D", "/other/") + '<a href="https://x.org/">ext</a>'
        out = net.parse_listing(html, "https://m.org/mint/stable/")
        self.assertEqual([(n, d) for n, _u, d in out], [("22.1", True), ("22.2", True), ("file.iso", False)])

    def test_meta_release(self):
        txt = ("Dist: jammy\nName: Jammy Jellyfish\nVersion: 22.04.5 LTS\nSupported: 1\n\n"
               "Dist: noble\nName: Noble Numbat\nVersion: 24.04.3 LTS\nSupported: 1\n")
        b = net.parse_meta_release(txt)
        self.assertEqual([x["Dist"] for x in b], ["jammy", "noble"])

    def test_alpine_yaml(self):
        y = ("---\n-\n  title: \"Standard\"\n  flavor: alpine-standard\n  file: alpine-standard-3.22.2-x86_64.iso\n"
             "  version: 3.22.2\n  date: 2025-10-08\n  size: 297795584\n"
             "- title: \"Mini root filesystem\"\n  flavor: alpine-minirootfs\n  file: alpine-minirootfs-3.22.2-x86_64.tar.gz\n")
        e = net.parse_simple_yaml_list(y)
        self.assertEqual(len(e), 2)
        self.assertEqual(e[0]["file"], "alpine-standard-3.22.2-x86_64.iso")
        self.assertEqual(e[1]["title"], "Mini root filesystem")

    def test_sf_rss(self):
        rss = ('<?xml version="1.0"?><rss><channel>'
               '<item><title>/Final/Xfce/MX-23.6_x64.iso</title>'
               '<link>https://sourceforge.net/projects/mx-linux/files/Final/Xfce/MX-23.6_x64.iso/download</link>'
               '<pubDate>Mon, 14 Jul 2025 10:00:00 UT</pubDate></item></channel></rss>')
        items = net.parse_sf_rss(rss, "mx-linux")
        self.assertEqual(items[0]["name"], "MX-23.6_x64.iso")
        self.assertEqual(items[0]["date"], "2025-07-14")

    def test_kind_detection(self):
        self.assertEqual(model.kind_of("https://x/a.iso"), "iso")
        self.assertEqual(model.kind_of("https://x/a.img.xz"), "img")
        self.assertEqual(model.kind_of("https://sf.net/p/x/files/a.iso/download"), "iso")
        self.assertEqual(model.kind_of("https://x/download/"), "page")

    def test_page_scan_prefers_target_arch(self):
        page = ('<a href="/dl/os-1.2-amd64.iso">PC</a><a href="/dl/os-1.2-arm64.iso">ARM</a>'
                '<a href="/dl/os-1.2-i386.iso">32</a><a href="/about">x</a>')
        seed({"https://os.example/download/": page})
        r = model.page_scan("https://os.example/download/")
        self.assertEqual([model.filename(d.url) for d in r.downloads], ["os-1.2-amd64.iso"])
        self.assertEqual(r.version, "1.2")
        r = model.page_scan("https://os.example/download/", arch=model.ARM64, ext=r"\.iso$")
        self.assertEqual([model.filename(d.url) for d in r.downloads], ["os-1.2-arm64.iso"])


class Handlers(Base):
    def test_arch(self):
        seed({"https://archlinux.org/releng/releases/json/": {"releases": [
            {"version": "2025.12.01", "available": False},
            {"version": "2025.11.01", "available": True, "release_date": "2025-11-01"}]}})
        r = sources.arch()
        self.assertEqual(r.version, "2025.11.01")
        self.assertTrue(r.downloads[0].url.endswith("archlinux-2025.11.01-x86_64.iso"))

    def test_debian_lists_every_desktop(self):
        live = "https://cdimage.debian.org/debian-cd/current-live/amd64/iso-hybrid/"
        seed({live: dirlist(*(f"debian-live-13.2.0-amd64-{d}.iso" for d in
                              ("gnome", "kde", "xfce", "cinnamon", "mate", "lxqt", "lxde", "standard")),
                            "debian-live-13.2.0-amd64-gnome.iso.log", "SHA256SUMS"),
              "https://cdimage.debian.org/debian-cd/current/amd64/iso-cd/":
                  dirlist("debian-13.2.0-amd64-netinst.iso", "SHA512SUMS")})
        r = sources.debian()
        self.assertEqual(r.version, "13.2.0")
        labels = [d.label for d in r.downloads]
        self.assertEqual(len(labels), 9)
        self.assertIn("Live · KDE Plasma", labels)
        self.assertIn("Net installer", labels)

    def test_ubuntu_lts_and_latest_newest_point_release_only(self):
        seed({"https://releases.ubuntu.com/": dirlist("22.04/", "24.04/", "25.04/", "25.10/", "26.04/", "26.10/",
                                                      "noble/", "questing/", "streams/"),
              "https://releases.ubuntu.com/26.04/": dirlist(
                  "ubuntu-26.04-desktop-amd64.iso", "ubuntu-26.04-live-server-amd64.iso",
                  "ubuntu-26.04.1-desktop-amd64.iso", "ubuntu-26.04.1-live-server-amd64.iso", "SHA256SUMS"),
              "https://releases.ubuntu.com/26.10/": dirlist("ubuntu-26.10-desktop-amd64.iso",
                                                            "ubuntu-26.10-live-server-amd64.iso",
                                                            "ubuntu-26.10-desktop-arm64.iso")})
        r = sources.ubuntu()
        self.assertEqual(r.version, "26.04.1 LTS / 26.10")
        self.assertEqual([d.label for d in r.downloads],
                         ["26.04.1 LTS · Desktop", "26.04.1 LTS · Server", "26.10 · Desktop", "26.10 · Server"])

    def test_ubuntu_right_after_lts_release_shows_one_series(self):
        seed({"https://releases.ubuntu.com/": dirlist("25.10/", "26.04/"),
              "https://releases.ubuntu.com/26.04/": dirlist("ubuntu-26.04-desktop-amd64.iso")})
        self.assertEqual(sources.ubuntu().version, "26.04 LTS")

    def test_ubuntu_rpi_uses_same_series(self):
        seed({"https://releases.ubuntu.com/": dirlist("26.04/", "26.10/"),
              "https://cdimage.ubuntu.com/releases/26.04/release/": dirlist(
                  "ubuntu-26.04.1-preinstalled-desktop-arm64+raspi.img.xz",
                  "ubuntu-26.04.1-preinstalled-server-arm64+raspi.img.xz"),
              "https://cdimage.ubuntu.com/releases/26.10/release/": dirlist(
                  "ubuntu-26.10-preinstalled-desktop-arm64+raspi.img.xz")})
        r = sources.ubuntu_rpi()
        self.assertEqual(r.version, "26.04.1 LTS / 26.10")
        self.assertTrue(all(d.arch == "arm64" for d in r.downloads))

    def test_fedora_desktops_and_atomic(self):
        def row(v, variant, sub, name, arch="x86_64"):
            return {"version": v, "arch": arch, "variant": variant, "subvariant": sub, "size": "2000",
                    "link": f"https://dl.fedoraproject.org/{name}"}
        seed({"https://fedoraproject.org/releases.json": [
            row("43", "Workstation", "Workstation", "Fedora-Workstation-Live-43.iso"),
            row("43", "Workstation", "Workstation", "Fedora-Workstation-Live-43.aarch64.iso", "aarch64"),
            row("43", "KDE", "KDE", "Fedora-KDE-Desktop-Live-43.iso"),
            row("43", "Spins", "Xfce", "Fedora-Xfce-Live-43.iso"),
            row("43", "Spins", "Cinnamon", "Fedora-Cinnamon-Live-43.iso"),
            row("43", "Everything", "Everything", "Fedora-Everything-netinst-43.iso"),
            row("43", "Kinoite", "Kinoite", "Fedora-Kinoite-ostree-43.iso"),
            row("43", "Silverblue", "Silverblue", "Fedora-Silverblue-ostree-43.iso"),
            row("42", "Workstation", "Workstation", "Fedora-Workstation-Live-42.iso"),
            row("44 Beta", "Workstation", "Workstation", "Fedora-Workstation-Live-44b.iso")]})
        r = sources.fedora()
        self.assertEqual(r.version, "43")
        self.assertEqual([d.label for d in r.downloads],
                         ["Workstation (GNOME)", "KDE Plasma", "Cinnamon", "Xfce", "Everything (net installer)"])
        self.assertEqual(len(sources.fedora_kinoite().downloads), 1)
        self.assertEqual(sources.fedora_silverblue().version, "43")

    def test_kali_includes_purple(self):
        seed({"https://cdimage.kali.org/current/": dirlist(
            "kali-linux-2026.3-installer-amd64.iso", "kali-linux-2026.3-installer-netinst-amd64.iso",
            "kali-linux-2026.3-live-amd64.iso", "kali-linux-2026.3-installer-arm64.iso",
            "kali-linux-2026.3-installer-purple-amd64.iso", "kali-linux-2026.3-live-purple-amd64.iso",
            "kali-linux-2026.3-installer-everything-amd64.iso.torrent", "SHA256SUMS")})
        r = sources.kali()
        self.assertEqual(r.version, "2026.3")
        self.assertEqual([d.label for d in r.downloads],
                         ["Installer", "Net installer", "Live", "Purple · Installer", "Purple · Live"])

    def test_kali_purple_lagging_release_is_labelled(self):
        seed({"https://cdimage.kali.org/current/": dirlist(
            "kali-linux-2026.4-installer-amd64.iso", "kali-linux-2026.3-installer-purple-amd64.iso")})
        r = sources.kali()
        self.assertEqual(r.version, "2026.4")
        self.assertEqual([d.label for d in r.downloads], ["Installer", "Purple · Installer (2026.3)"])

    MINT_PAGE = "<h1>Linux Mint 22.3 'Zena'</h1><p>LMDE 7</p>"

    def _mint_seed(self, page, folders, mirror=None):
        b = mirror or sources.MINT_MIRROR
        m = {b + "stable/": dirlist(*(f"{v}/" for v in ("21.3", "22.2") + tuple(folders))),
             b + "debian/": dirlist("lmde-6-cinnamon-64bit.iso", "lmde-7-cinnamon-64bit.iso")}
        for v in folders:
            m[f"{b}stable/{v}/"] = dirlist(*(f"linuxmint-{v}-{d}-64bit.iso" for d in ("cinnamon", "mate", "xfce")),
                                           "sha256sum.txt")
        if page is not None:
            m[sources.MINT_DOWNLOAD_PAGE] = page
        seed(m)

    def test_mint_with_lmde(self):
        self._mint_seed(self.MINT_PAGE, ["22.3"])
        r = sources.linux_mint()
        self.assertEqual((r.version, r.note), ("22.3", None))
        self.assertEqual([d.label for d in r.downloads],
                         ["22.3 · Cinnamon", "22.3 · MATE", "22.3 · Xfce", "LMDE 7 · Cinnamon"])

    def test_mint_official_plus_unannounced_mirror_release(self):
        self._mint_seed(self.MINT_PAGE.replace("'Zena'", "&quot;Zena&quot;"), ["22.3", "27"])
        r = sources.linux_mint()
        self.assertEqual(r.version, "22.3")
        self.assertEqual([d.label for d in r.downloads][:6], [
            "22.3 · Cinnamon", "22.3 · MATE", "22.3 · Xfce",
            "27 (not yet announced) · Cinnamon", "27 (not yet announced) · MATE", "27 (not yet announced) · Xfce"])
        self.assertIn("Linux Mint 27 ISOs are already on the mirrors", r.note)

    def test_mint_after_announcement(self):
        self._mint_seed("<h1>Linux Mint 27 \u201cAdrien\u201d</h1>", ["22.3", "27"])
        r = sources.linux_mint()
        self.assertEqual((r.version, r.note), ("27", None))
        self.assertTrue(all(d.label.startswith(("27 ·", "LMDE")) for d in r.downloads))

    def test_mint_uses_next_mirror_when_kernel_org_fails(self):
        self._mint_seed(self.MINT_PAGE, ["22.3", "27"], mirror=sources.MINT_MIRRORS[1])  # edge.kernel.org "offline"
        r = sources.linux_mint()
        self.assertEqual(r.version, "22.3")
        self.assertTrue(r.downloads[0].url.startswith("https://mirror.csclub.uwaterloo.ca/linuxmint/stable/22.3/"))
        self.assertEqual(r.source, "linuxmint.com + mirror.csclub.uwaterloo.ca")
        self.assertIn("mirror failed", r.diagnostics[0])
        self.assertEqual(r.downloads[-1].label, "LMDE 7 · Cinnamon")

    def test_mint_site_down_falls_back_to_mirror(self):
        self._mint_seed(None, ["22.3", "27"])
        r = sources.linux_mint()
        self.assertEqual(r.version, "27")
        self.assertIn("Couldn't confirm", r.note)

    def test_tails(self):
        seed({"https://tails.net/install/v2/Tails/amd64/stable/latest.json": {"installations": [{
            "version": "7.2", "installation-paths": [
                {"type": "img", "target-files": [{"url": "https://dl/tails-amd64-7.2.img", "size": 1}]},
                {"type": "iso", "target-files": [{"url": "https://dl/tails-amd64-7.2.iso", "size": 2}]}]}]}})
        r = sources.tails()
        self.assertEqual((r.version, len(r.downloads)), ("7.2", 2))

    def test_freebsd_two_branches_skips_rc(self):
        b = sources.FREEBSD_ISO
        seed({b: dirlist("13.5/", "14.2/", "14.3/", "15.0/", "15.1/", "README.TXT"),
              b + "15.1/": dirlist("FreeBSD-15.1-RC1-amd64-disc1.iso"),
              b + "15.0/": dirlist("FreeBSD-15.0-RELEASE-amd64-disc1.iso", "FreeBSD-15.0-RELEASE-amd64-disc1.iso.xz",
                                   "FreeBSD-15.0-RELEASE-amd64-dvd1.iso", "FreeBSD-15.0-RELEASE-amd64-bootonly.iso",
                                   "FreeBSD-15.0-RELEASE-amd64-memstick.img",
                                   "FreeBSD-15.0-RELEASE-amd64-mini-memstick.img", "CHECKSUM.SHA256-FreeBSD-15.0"),
              b + "14.3/": dirlist("FreeBSD-14.3-RELEASE-amd64-disc1.iso", "FreeBSD-14.3-RELEASE-amd64-memstick.img")})
        r = sources.freebsd()
        self.assertEqual(r.version, "15.0 / 14.3")
        self.assertEqual([d.label for d in r.downloads], [
            "15.0 · Installer (disc1)", "15.0 · Installer + packages (DVD)", "15.0 · Boot only (net install)",
            "15.0 · USB image (memstick)", "15.0 · USB image (mini, net install)",
            "14.3 · Installer (disc1)", "14.3 · USB image (memstick)"])
        self.assertIn("pre-release", r.diagnostics[0])

    def test_openbsd(self):
        b = sources.OPENBSD_MIRROR
        seed({b: dirlist("7.7/", "7.8/", "snapshots/", "patches/"),
              b + "7.8/amd64/": dirlist("install78.iso", "install78.img", "cd78.iso", "miniroot78.img",
                                        "base78.tgz", "bsd.rd", "SHA256")})
        r = sources.openbsd()
        self.assertEqual(r.version, "7.8")
        self.assertEqual([d.label for d in r.downloads], ["Installer ISO (with sets)", "USB image (with sets)",
                                                          "CD ISO (net install)", "USB miniroot (net install)"])

    def test_netbsd_skips_rc(self):
        b = sources.NETBSD_MIRROR
        seed({b: dirlist("NetBSD-9.4/", "NetBSD-10.0/", "NetBSD-10.1/", "NetBSD-11.0_RC2/", "NetBSD-current/"),
              b + "NetBSD-10.1/images/": dirlist("NetBSD-10.1-amd64.iso", "NetBSD-10.1-amd64-install.img.gz",
                                                 "NetBSD-10.1-amd64-bios-install.img.gz", "NetBSD-10.1-i386.iso",
                                                 "NetBSD-10.1-evbarm-aarch64.img.gz", "SHA512")})
        r = sources.netbsd()
        self.assertEqual(r.version, "10.1")
        self.assertEqual([d.label for d in r.downloads],
                         ["CD/DVD ISO", "USB install image", "USB install image (BIOS)"])

    def test_alpine(self):
        base = "https://dl-cdn.alpinelinux.org/alpine/latest-stable/releases/x86_64/"
        seed({base + "latest-releases.yaml":
              "-\n  title: Standard\n  flavor: alpine-standard\n  file: alpine-standard-3.22.2-x86_64.iso\n"
              "  version: 3.22.2\n  date: 2025-10-08\n"
              "-\n  title: Extended\n  flavor: alpine-extended\n  file: alpine-extended-3.22.2-x86_64.iso\n"
              "  version: 3.22.2\n"
              "-\n  title: Minirootfs\n  flavor: alpine-minirootfs\n  file: alpine-minirootfs-3.22.2-x86_64.tar.gz\n"})
        r = sources.alpine()
        self.assertEqual((r.version, [d.label for d in r.downloads]), ("3.22.2", ["Standard", "Extended"]))

    def test_mx_linux_variants(self):
        def item(p):
            return (f"<item><title>/Final/{p}</title><link>https://sourceforge.net/projects/mx-linux/files/Final/"
                    f"{p}/download</link><pubDate>Mon, 14 Jul 2025 10:00:00 UT</pubDate></item>")
        rss = ("<rss><channel>" + item("Xfce/MX-23.6_x64.iso") + item("Xfce/MX-23.6_ahs_x64.iso")
               + item("KDE/MX-23.6_KDE_x64.iso") + item("Fluxbox/MX-23.6_fluxbox_x64.iso")
               + item("Xfce/MX-23.6_386.iso") + item("Xfce/MX-23.5_x64.iso") + "</channel></rss>")
        seed({"https://sourceforge.net/projects/mx-linux/rss?path=/Final": rss})
        r = sources.mx_linux()
        self.assertEqual(r.version, "23.6")
        self.assertEqual(sorted(d.label for d in r.downloads), ["Fluxbox", "KDE Plasma", "Xfce", "Xfce AHS"])

    @staticmethod
    def _rss(project, *paths):
        items = "".join(f"<item><title>{p}</title><link>https://sourceforge.net/projects/{project}/files{p}/download"
                        f"</link><pubDate>Mon, 10 Nov 2025 10:00:00 UT</pubDate></item>" for p in paths)
        return f"<rss><channel>{items}</channel></rss>"

    def test_sf_latest_garuda_editions(self):
        seed({"https://sourceforge.net/projects/garuda-linux/rss?path=/": self._rss("garuda-linux",
            "/dr460nized/garuda-dr460nized-linux-zen-251010.iso.sig",
            "/dr460nized/garuda-dr460nized-linux-zen-251010.iso",
            "/dr460nized-gaming/garuda-dr460nized-gaming-linux-zen-251010.iso",
            "/gnome/garuda-gnome-linux-zen-251010.iso",
            "/xfce/garuda-xfce-linux-zen-251010.iso",
            "/xfce/garuda-xfce-linux-zen-250601.iso")})
        r = sources.garuda()
        self.assertEqual((r.version, r.released), ("251010", "2025-11-10"))
        self.assertEqual([d.label for d in r.downloads],
                         ["Dr460nized (KDE)", "Dr460nized Gaming (KDE)", "GNOME", "Xfce"])

    def test_sf_latest_cachyos_editions_with_different_dates(self):
        seed({"https://sourceforge.net/projects/cachyos-arch/rss?path=/gui-installer": self._rss("cachyos-arch",
            "/gui-installer/desktop/261122/cachyos-desktop-linux-261122.iso.sha256",
            "/gui-installer/desktop/261122/cachyos-desktop-linux-261122.iso",
            "/gui-installer/desktop/260920/cachyos-desktop-linux-260920.iso",
            "/gui-installer/handheld/260628/cachyos-handheld-linux-260628.iso",
            "/gui-installer/handheld/260301/cachyos-handheld-linux-260301.iso")})
        r = sources.cachyos()
        self.assertEqual(r.version, "261122")
        self.assertEqual([d.label for d in r.downloads], ["Desktop · 261122", "Handheld · 260628"])

    def test_sf_latest_mainstream_iso_beyond_default_feed(self):
        noise = [f"/4.1.0/updates/pkg-{i}.tar.zst" for i in range(20)]
        seed({"https://sourceforge.net/projects/mainstreamos/rss?path=/": self._rss("mainstreamos", *noise),
              "https://sourceforge.net/projects/mainstreamos/rss?path=/&limit=100": self._rss(
                  "mainstreamos", *noise, "/4.1.0/mainstream-4.1.0.iso", "/4.0.2/mainstream-4.0.2.iso")})
        r = sources.mainstream()
        self.assertEqual((r.version, [d.label for d in r.downloads]), ("4.1.0", ["ISO"]))

    def test_sf_latest_wubuntu_real_naming(self):
        seed({"https://sourceforge.net/projects/windows-linux/rss?path=/": self._rss("windows-linux",
            "/11.26-noble-lts/winux-11.26.11-noble-lts.iso", "/11.25-noble-lts/winux-11.25.4-noble-lts.iso")})
        r = sources.wubuntu()
        self.assertEqual((r.version, [d.label for d in r.downloads]), ("11.26.11", ["Noble"]))

    def test_sf_latest_version_in_folder_and_arch_filter(self):
        seed({"https://sourceforge.net/projects/windows-linux/rss?path=/": self._rss("windows-linux",
            "/11.0/Wubuntu-Plasma.iso", "/11.0/Wubuntu-Plasma-arm64.iso", "/11.0/Wubuntu-Lite.iso",
            "/10.0/Wubuntu-Plasma.iso")})
        r = sources.wubuntu()
        self.assertEqual((r.version, [d.label for d in r.downloads]), ("11.0", ["KDE Plasma", "Lite"]))

    def test_sourceforge_400_tries_next_feed_url(self):
        rss = ("<rss><channel><item><title>/sysresccd-x86/12.02/systemrescue-12.02-amd64.iso</title>"
               "<link>https://sourceforge.net/projects/systemrescuecd/files/sysresccd-x86/12.02/"
               "systemrescue-12.02-amd64.iso/download</link></item></channel></rss>")
        seed({"https://sourceforge.net/projects/systemrescuecd/rss?path=/sysresccd-x86&limit=100": rss})
        r = sources.systemrescue()  # plain URL is "offline" (raises) -> limit=100 variant used
        self.assertEqual((r.version, r.note), ("12.02", None))

    def test_sourceforge_best_release_fallback(self):
        seed({"https://sourceforge.net/projects/mx-linux/best_release.json": {
            "release": {"filename": "/Final/Xfce/MX-23.6_x64.iso", "date": "2025-07-14 10:00:00",
                        "url": "https://sourceforge.net/projects/mx-linux/files/Final/Xfce/MX-23.6_x64.iso/download"},
            "platform_releases": {"linux": {"filename": "/Final/Xfce/MX-23.6_x64.iso"}}}})
        r = sources.mx_linux()
        self.assertEqual((r.version, [d.label for d in r.downloads]), ("23.6", ["Xfce"]))
        self.assertIn("RSS feed unavailable", r.note)

    def test_http_400_is_not_retried(self):
        import urllib.error, urllib.request
        calls = []
        def boom(*a, **k):
            calls.append(1)
            raise urllib.error.HTTPError("u", 400, "Bad Request", {}, None)
        net._download = self._orig
        orig_open, urllib.request.urlopen = urllib.request.urlopen, boom
        try:
            with self.assertRaises(FetchError):
                net._download("https://example.invalid/x")
        finally:
            urllib.request.urlopen = orig_open
        self.assertEqual(len(calls), 1)

    def test_manjaro(self):
        u = "https://download.manjaro.org/{0}/25.0.10/manjaro-{0}-25.0.10-251013-linux612.iso"
        seed({"https://gitlab.manjaro.org/web/iso-info/-/raw/master/file-info.json": {
            "official": {e: {"image": u.format(e), "minimal": {"image": u.format(e).replace(".iso", "-min.iso")}}
                         for e in ("kde", "gnome", "xfce")},
            "community": {"i3": {"image": u.format("i3")}}}})
        r = sources.manjaro()
        self.assertEqual(r.version, "25.0.10")
        self.assertEqual(len(r.downloads), 7)
        self.assertIn("i3 (community)", [d.label for d in r.downloads])

    def test_garuda_editions(self):
        b = "https://iso.builds.garudalinux.org/iso/latest/garuda/"
        seed({b: dirlist("dr460nized/", "gnome/", "xfce/"),
              b + "dr460nized/": dirlist("garuda-dr460nized-linux-zen-251010.iso"),
              b + "gnome/": dirlist("garuda-gnome-linux-zen-251010.iso"),
              b + "xfce/": dirlist("garuda-xfce-linux-zen-251010.iso")})
        r = sources.garuda()
        self.assertEqual(r.released, "2025-10-10")
        self.assertEqual([d.label for d in r.downloads], ["Dr460nized (KDE)", "GNOME", "Xfce"])

    def test_rpi_os_from_imager_arm64_only(self):
        seed({model.IMAGER_URL: {"os_list": [
            {"name": "Raspberry Pi OS (64-bit)", "url": "https://d/2025-11-24-raspios-trixie-arm64.img.xz",
             "release_date": "2025-11-24", "devices": ["pi5-64bit", "pi4-64bit"]},
            {"name": "Raspberry Pi OS (32-bit)", "url": "https://d/2025-11-24-raspios-trixie-armhf.img.xz",
             "devices": ["pi4-32bit"]},
            {"name": "Raspberry Pi OS (other)", "subitems": [
                {"name": "Raspberry Pi OS Lite (64-bit)", "url": "https://d/2025-11-24-raspios-trixie-arm64-lite.img.xz"},
                {"name": "Raspberry Pi OS Full (64-bit)", "url": "https://d/2025-11-24-raspios-trixie-arm64-full.img.xz"}]},
            {"name": "Emulation and game OS", "subitems_url": "https://d/games.json"}]},
            "https://d/games.json": {"os_list": [{"name": "Recalbox (RPi 5)", "url": "https://r/recalbox-rpi5_64.img.xz",
                                                   "devices": ["pi5-64bit"]}]}})
        r = sources.rpi_os()
        self.assertEqual(r.version, "trixie 2025-11-24")
        self.assertEqual(len(r.downloads), 3)
        self.assertTrue(all(d.arch == "arm64" for d in r.downloads))
        self.assertEqual(sources.recalbox().downloads[0].arch, "arm64")

    def test_ubuntu_studio_lts_and_latest(self):
        b = "https://cdimage.ubuntu.com/ubuntustudio/releases/"
        seed({"https://releases.ubuntu.com/": dirlist("24.04/", "26.04/", "26.10/"),
              b + "26.04/release/": dirlist("ubuntustudio-26.04-desktop-amd64.iso",
                                            "ubuntustudio-26.04.1-desktop-amd64.iso", "SHA256SUMS"),
              b + "26.10/release/": dirlist("ubuntustudio-26.10-desktop-amd64.iso")})
        r = sources.ubuntu_studio()
        self.assertEqual(r.version, "26.04.1 LTS / 26.10")
        self.assertEqual([d.label for d in r.downloads],
                         ["26.04.1 LTS · Desktop (KDE Plasma)", "26.10 · Desktop (KDE Plasma)"])

    def test_kubuntu_falls_back_to_point_release_folder(self):
        b = "https://cdimage.ubuntu.com/kubuntu/releases/"
        seed({"https://releases.ubuntu.com/": dirlist("26.04/", "26.10/"),
              b: dirlist("26.04/", "26.04.1/", "26.10/", "resolute/"),
              # 26.04/release/ missing (offline) -> 26.04.1/release/ is used
              b + "26.04.1/release/": dirlist("kubuntu-26.04.1-desktop-amd64.iso", "kubuntu-26.04.1-desktop-arm64.iso"),
              b + "26.10/release/": dirlist("kubuntu-26.10-desktop-amd64.iso")})
        r = sources.kubuntu()
        self.assertEqual(r.version, "26.04.1 LTS / 26.10")
        self.assertEqual(len(r.downloads), 2)
        self.assertFalse(any("arm64" in d.url for d in r.downloads))

    def test_redox_compressed_images(self):
        b = "https://static.redox-os.org/releases/"
        seed({b: dirlist("0.8.0/", "0.9.0/"),
              b + "0.9.0/x86_64/": dirlist("redox_demo_x86_64_2024-09-07_1225_livedisk.iso.zst",
                                           "redox_demo_x86_64_2024-09-07_1225_harddrive.img.zst",
                                           "redox_server_x86_64_2024-09-07_1225_livedisk.iso.zst", "SHA256SUM")})
        r = sources.redox()
        self.assertEqual(r.version, "0.9.0")
        self.assertEqual([d.label for d in r.downloads],
                         ["Demo · Hard drive image", "Demo · Live ISO", "Server · Live ISO"])
        self.assertEqual(r.downloads[1].to_dict()["kind"], "iso")

    def test_bazzite_lists_only_confirmed_images(self):
        seed({"https://api.github.com/repos/ublue-os/bazzite/releases/latest": {
            "tag_name": "45.20261125", "published_at": "2026-11-25T00:00:00Z", "assets": []}})
        present = {"bazzite-stable-amd64.iso": 9_000_000_000, "bazzite-deck-stable-amd64.iso": 8_000_000_000}
        orig = sources.file_exists
        sources.file_exists = lambda u: (u.rsplit("/", 1)[1] in present, present.get(u.rsplit("/", 1)[1]))
        try:
            r = sources.bazzite()
        finally:
            sources.file_exists = orig
        self.assertEqual(r.version, "45.20261125")
        self.assertEqual([d.label for d in r.downloads], ["KDE Plasma · AMD/Intel GPU", "Handheld/HTPC (Deck) · KDE"])
        self.assertEqual(r.downloads[0].size, 9_000_000_000)

    def test_partial_gets_explaining_note(self):
        src = sources.Source("x", "X", "Other", "https://x/", lambda: model.Result("1.0"))
        e = runner.check_one(src)
        self.assertEqual(e["status"], "partial")
        self.assertIn("no direct image link", e["note"])

    def test_github_tools(self):
        seed({"https://api.github.com/repos/ventoy/Ventoy/releases/latest": {
            "tag_name": "v1.1.07", "published_at": "2025-08-01T00:00:00Z", "assets": [
                {"name": "ventoy-1.1.07-linux.tar.gz", "browser_download_url": "https://g/l.tar.gz", "size": 1},
                {"name": "ventoy-1.1.07-windows.zip", "browser_download_url": "https://g/w.zip", "size": 1},
                {"name": "ventoy-1.1.07-livecd.iso", "browser_download_url": "https://g/c.iso", "size": 1},
                {"name": "sha256.txt", "browser_download_url": "https://g/s.txt"}]}})
        r = sources.ventoy()
        self.assertEqual((r.version, len(r.downloads)), ("1.1.07", 3))

    def test_every_source_degrades_gracefully_offline(self):
        """With no network every check must fail cleanly (FetchError) or return a Result."""
        seed({})
        for s in sources.SOURCES:
            with self.subTest(s.id):
                e = runner.check_one(s)
                self.assertIn(e["status"], ("ok", "partial", "manual", "error"))
                self.assertTrue(e["downloads"], "always offers at least the homepage")


class Registry(unittest.TestCase):
    def test_every_source_has_a_short_description(self):
        ids = {s.id for s in sources.SOURCES}
        self.assertEqual(ids, set(sources.DESCRIPTIONS))
        self.assertTrue(all(len(d) <= 80 for d in sources.DESCRIPTIONS.values()))

    def test_description_lands_in_json_entry(self):
        src = sources.Source("debian", "Debian", "Debian-based", "https://debian.org/", lambda: model.Result("13"))
        self.assertEqual(runner.check_one(src)["description"], sources.DESCRIPTIONS["debian"])


class Runner(Base):
    def test_change_tracking_and_stale_fallback(self):
        prev = {"id": "x", "version": "1.0", "downloads": [{"url": "u"}], "checked_at": "T0",
                "status": "ok", "released": None, "note": None, "source": None}
        new = {"id": "x", "version": "1.1", "status": "ok", "checked_at": "T1", "error": None}
        e = runner.merge_previous(dict(new), prev)
        self.assertEqual((e["previous_version"], e["changed_at"]), ("1.0", "T1"))
        err = {"id": "x", "version": None, "status": "error", "checked_at": "T2", "error": "boom", "downloads": []}
        e2 = runner.merge_previous(dict(err), e)
        self.assertEqual((e2["version"], e2["stale"], e2["error"]), ("1.1", True, "boom"))
        self.assertEqual(e2["previous_version"], "1.0")

    def test_run_writes_json(self):
        src = [sources.Source("fake", "Fake", "Other", "https://fake/", lambda: model.Result(
            "2.0", downloads=[model.Download("ISO", "https://fake/f-2.0-amd64.iso")]))]
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "distros.json"
            data = runner.run(path=p, sources=src)
            self.assertEqual(data["summary"]["ok"], 1)
            self.assertEqual(json.loads(p.read_text())["distros"][0]["downloads"][0]["file"], "f-2.0-amd64.iso")


if __name__ == "__main__":
    unittest.main()
