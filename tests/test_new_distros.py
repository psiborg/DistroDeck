"""Handlers added Nov 2026: Ubuntu flavours, Proxmox VE, Rocky, CentOS Stream,
OPNsense, NixOS, Home Assistant OS, Clonezilla, Memtest86+."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from distrodeck import runner, sources  # noqa: E402
from test_backend import Base, dirlist, seed  # noqa: E402

H = "e" * 64


class NewDistros(Base):
    def test_ubuntu_flavours_desktop_and_minimal(self):
        b = "https://cdimage.ubuntu.com/xubuntu/releases/"
        seed({"https://releases.ubuntu.com/": dirlist("26.04/", "26.10/"),
              b + "26.04/release/": dirlist("xubuntu-26.04.1-desktop-amd64.iso", "xubuntu-26.04.1-minimal-amd64.iso"),
              b + "26.10/release/": dirlist("xubuntu-26.10-desktop-amd64.iso", "xubuntu-26.10-minimal-amd64.iso")})
        r = sources.xubuntu()
        self.assertEqual(r.version, "26.04.1 LTS / 26.10")
        self.assertEqual([d.label for d in r.downloads], [
            "26.04.1 LTS · Desktop (Xfce)", "26.04.1 LTS · Minimal (Xfce)", "26.10 · Desktop (Xfce)", "26.10 · Minimal (Xfce)"])

    def test_flavour_without_lts_still_shows_latest(self):
        b = "https://cdimage.ubuntu.com/ubuntu-unity/releases/"
        seed({"https://releases.ubuntu.com/": dirlist("26.04/", "26.10/"),
              b + "26.10/release/": dirlist("ubuntu-unity-26.10-desktop-amd64.iso")})
        r = sources.ubuntu_unity()
        self.assertEqual((r.version, len(r.downloads)), ("26.10", 1))
        self.assertTrue(r.diagnostics)

    def test_every_flavour_registered_with_its_cdimage_folder(self):
        ids = {s.id for s in sources.SOURCES}
        for i in ("xubuntu", "lubuntu", "ubuntu-mate", "ubuntu-budgie", "ubuntu-unity", "ubuntu-cinnamon", "edubuntu"):
            self.assertIn(i, ids)
            self.assertIn(i, sources.DESCRIPTIONS)

    def test_proxmox_falls_back_to_second_host(self):
        seed({"https://download.proxmox.com/iso/": dirlist(
            "proxmox-ve_8.4-1.iso", "proxmox-ve_9.1-1.iso", "proxmox-ve_9.0-1.iso", "proxmox-backup-server_4.0-1.iso", "SHA256SUMS")})
        r = sources.proxmox_ve()   # enterprise.proxmox.com is "offline"
        self.assertEqual((r.version, r.downloads[0].label), ("9.1-1", "Installer ISO"))
        self.assertTrue(r.downloads[0].url.endswith("proxmox-ve_9.1-1.iso"))

    def test_rocky_skips_empty_new_folder(self):
        b = sources.ROCKY_MIRROR
        seed({b: dirlist("8/", "9/", "10/", "9.6/", "10.0/", "10.1/", "10.2/"),
              b + "10.2/isos/x86_64/": dirlist("README"),
              b + "10.1/isos/x86_64/": dirlist("Rocky-10.1-x86_64-dvd1.iso", "Rocky-10.1-x86_64-boot.iso",
                                               "Rocky-10.1-x86_64-minimal.iso", "Rocky-10-latest-x86_64-dvd.iso", "CHECKSUM")})
        r = sources.rocky()
        self.assertEqual((r.version, [d.label for d in r.downloads]), ("10.1", ["DVD", "Boot (net installer)", "Minimal"]))

    def test_centos_stream_newest_compose(self):
        b = sources.CENTOS_STREAM
        seed({b: dirlist("9-stream/", "10-stream/", "SIGs/"),
              b + "10-stream/BaseOS/x86_64/iso/": dirlist(
                  "CentOS-Stream-10-20261110.0-x86_64-dvd1.iso", "CentOS-Stream-10-20261110.0-x86_64-boot.iso",
                  "CentOS-Stream-10-20261020.0-x86_64-dvd1.iso", "CentOS-Stream-10-latest-x86_64-dvd1.iso",
                  "CentOS-Stream-10-20261110.0-x86_64-dvd1.iso.SHA256SUM")})
        r = sources.centos_stream()
        self.assertEqual((r.version, r.released), ("10 (20261110.0)", "2026-11-10"))
        self.assertEqual([d.label for d in r.downloads], ["DVD", "Boot (net installer)"])

    def test_centos_per_file_uppercase_checksum(self):
        b = sources.CENTOS_STREAM + "10-stream/BaseOS/x86_64/iso/"
        iso = "CentOS-Stream-10-20261110.0-x86_64-dvd1.iso"
        seed({sources.CENTOS_STREAM: dirlist("10-stream/"),
              b: dirlist(iso, iso + ".SHA256SUM"),
              b + iso + ".SHA256SUM": f"# {iso}: 1 bytes\nSHA256 ({iso}) = {H}\n"})
        e = runner.check_one(next(s for s in sources.SOURCES if s.id == "centos-stream"))
        self.assertEqual(e["downloads"][0]["checksum"]["value"], H)

    def test_opnsense_images_and_checksum_file(self):
        b = sources.OPNSENSE_MIRRORS[0]
        seed({b: dirlist("25.7/", "26.1/"),
              b + "26.1/": dirlist(*(f"OPNsense-26.1-{m}-amd64.{x}.bz2" for m, x in
                                     (("dvd", "iso"), ("vga", "img"), ("serial", "img"), ("nano", "img"))),
                                   "OPNsense-26.1-checksums-amd64.sha256", "OPNsense-26.1-OpenSSL-dvd-amd64.iso.bz2"),
              b + "26.1/OPNsense-26.1-checksums-amd64.sha256": f"SHA256 (OPNsense-26.1-dvd-amd64.iso.bz2) = {H}\n"})
        e = runner.check_one(next(s for s in sources.SOURCES if s.id == "opnsense"))
        self.assertEqual(e["version"], "26.1")
        self.assertEqual([d["label"] for d in e["downloads"]], [
            "DVD installer (ISO)", "USB installer (VGA)", "USB installer (serial console)", "Nano (embedded/flash image)"])
        self.assertEqual(e["downloads"][0]["checksum"]["value"], H)

    def test_nixos_page_and_sha256(self):
        g = "https://channels.nixos.org/nixos-26.05/latest-nixos-graphical-x86_64-linux.iso"
        m = "https://channels.nixos.org/nixos-26.05/latest-nixos-minimal-x86_64-linux.iso"
        page = (f'<h2>NixOS 26.05</h2><a href="{m}">Minimal ISO</a><a href="{g}">Graphical ISO</a>'
                '<a href="https://channels.nixos.org/nixos-26.05/latest-nixos-minimal-aarch64-linux.iso">ARM</a>'
                '<a href="https://channels.nixos.org/nixos-unstable/latest-nixos-graphical-x86_64-linux.iso">U</a>')
        seed({"https://nixos.org/download/": page,
              g + ".sha256": f"{H}  nixos-graphical-26.05.1234.abcd-x86_64-linux.iso\n"})
        r = sources.nixos()
        self.assertEqual(r.version, "26.05")
        self.assertEqual([d.label for d in r.downloads], ["Graphical installer", "Minimal installer (no desktop)"])
        self.assertEqual(r.downloads[0].checksum["value"], H)

    def test_home_assistant_pi_boards_and_pc(self):
        def asset(n):
            return {"name": n, "browser_download_url": f"https://github.com/h/{n}", "size": 1, "digest": f"sha256:{H}"}
        seed({"https://api.github.com/repos/home-assistant/operating-system/releases/latest": {
            "tag_name": "16.3", "published_at": "2026-11-20T00:00:00Z", "assets": [asset(n) for n in (
                "haos_rpi5-64-16.3.img.xz", "haos_rpi4-64-16.3.img.xz", "haos_rpi3-64-16.3.img.xz", "haos_rpi4-16.3.img.xz",
                "haos_generic-x86-64-16.3.img.xz", "haos_ova-16.3.qcow2.xz", "haos_green-16.3.raucb")]}})
        r = sources.home_assistant()
        self.assertEqual([(d.label, d.arch) for d in r.downloads], [
            ("Raspberry Pi 5", "arm64"), ("Raspberry Pi 4", "arm64"), ("Raspberry Pi 3", "arm64"), ("Generic x86-64 (PC)", "x86_64")])

    def test_clonezilla(self):
        def item(p):
            return (f"<item><title>{p}</title><link>https://sourceforge.net/projects/clonezilla/files{p}/download</link>"
                    "<pubDate>Mon, 10 Nov 2026 10:00:00 UT</pubDate></item>")
        rss = "<rss><channel>" + "".join(item(p) for p in (
            "/clonezilla_live_stable/3.3.0-33/clonezilla-live-3.3.0-33-amd64.iso",
            "/clonezilla_live_stable/3.3.0-33/clonezilla-live-3.3.0-33-amd64.zip",
            "/clonezilla_live_stable/3.3.0-33/clonezilla-live-3.3.0-33-i686.iso",
            "/clonezilla_live_stable/3.2.2-15/clonezilla-live-3.2.2-15-amd64.iso")) + "</channel></rss>"
        seed({"https://sourceforge.net/projects/clonezilla/rss?path=/clonezilla_live_stable": rss})
        r = sources.clonezilla()
        self.assertEqual((r.version, [d.label for d in r.downloads]), ("3.3.0-33", ["Live ISO", "Live ZIP (for USB)"]))

    def test_memtest86plus(self):
        page = ('<a href="/download/v8.00/mt86plus_8.00_64.iso.zip">Linux ISO (64 bits)</a>'
                '<a href="/download/v8.00/mt86plus_8.00_64.grub.iso.zip">GRUB ISO</a>'
                '<a href="/download/v8.00/mt86plus_8.00_32.iso.zip">32</a>'
                '<a href="/download/v8.00/mt86plus_8.00_64.binaries.zip">Binary</a>'
                '<a href="/download/v8.00/mt86plus_8.00_la64.iso.zip">LoongArch</a>')
        seed({"https://api.github.com/repos/memtest86plus/memtest86plus/releases/latest": {
                  "tag_name": "v8.00", "published_at": "2026-09-01T00:00:00Z", "assets": []},
              "https://memtest.org/": page})
        r = sources.memtest86plus()
        self.assertEqual(r.version, "8.00")
        self.assertEqual([d.label for d in r.downloads],
                         ["Bootable ISO (64-bit)", "GRUB-bootable ISO (64-bit)", "Binaries (EFI/BIOS, 64-bit)"])


if __name__ == "__main__":
    unittest.main()


class Catalogue(unittest.TestCase):
    def test_readme_catalogue_is_current(self):
        """README's catalogue must match SOURCES: run fetch_distros.py --catalog after adding a distro."""
        import importlib.util
        spec = importlib.util.spec_from_file_location("fetch_distros", Path(__file__).resolve().parents[1] / "backend" / "fetch_distros.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
        block = readme.split("<!-- catalog:start -->\n", 1)[1].split("<!-- catalog:end -->", 1)[0]
        self.assertEqual(block, mod.catalog_markdown(), "README catalogue is stale: run fetch_distros.py --catalog")


class Version(unittest.TestCase):
    def test_dashboard_and_backend_versions_match(self):
        import re
        from distrodeck import __version__
        js = (Path(__file__).resolve().parents[1] / "js" / "about.js").read_text(encoding="utf-8")
        self.assertEqual(re.search(r'version:\s*"([^"]+)"', js).group(1), __version__,
                         "bump APP.version in js/about.js and __version__ in backend/distrodeck/__init__.py together")
