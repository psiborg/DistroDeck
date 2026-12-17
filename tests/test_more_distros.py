"""Handlers added Dec 2026: Slackware, Gentoo, Zorin, OpenMediaVault, LibreELEC, Batocera,
GParted Live, Rescuezilla, Puppy Linux, Whonix, BlackArch."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from distrodeck import model, runner, sources  # noqa: E402
from test_backend import Base, dirlist, seed  # noqa: E402

H = "f" * 64


def rss(project, *paths):
    items = "".join(f"<item><title>{p}</title><link>https://sourceforge.net/projects/{project}/files{p}/download</link>"
                    "<pubDate>Mon, 10 Nov 2026 10:00:00 UT</pubDate></item>" for p in paths)
    return f"<rss><channel>{items}</channel></rss>"


class MoreDistros(Base):
    def test_slackware_falls_back_to_second_mirror(self):
        b = sources.SLACKWARE_ISO[1]
        seed({b: dirlist("slackware64-14.2-iso/", "slackware64-15.0-iso/", "slackware64-current-iso/", "slackware-15.0-iso/"),
              b + "slackware64-15.0-iso/": dirlist("slackware64-15.0-install-dvd.iso", "slackware64-15.0-install-dvd.iso.md5",
                                                   "slackware64-15.0-install-mini.iso")})
        r = sources.slackware()
        self.assertEqual((r.version, [d.label for d in r.downloads]), ("15.0", ["Install DVD", "Mini installer (network)"]))

    def test_gentoo_latest_iso_txt(self):
        b = sources.GENTOO_AUTOBUILDS
        seed({b + "latest-iso.txt": "# Latest as of Sun, 23 Nov 2026 17:03:39 +0000\n# ts=1763917419\n"
              "20261123T170339Z/install-amd64-minimal-20261123T170339Z.iso 712000000\n"
              "20261123T170339Z/livegui-amd64-20261123T170339Z.iso 3900000000\n"
              "20261123T170339Z/admincd-amd64-20261123T170339Z.iso 900000000\n"})
        r = sources.gentoo()
        self.assertEqual((r.version, r.released), ("2026.11.23", "2026-11-23"))
        self.assertEqual([d.label for d in r.downloads], ["LiveGUI (KDE Plasma)", "Minimal installer", "Admin CD"])
        self.assertEqual(r.downloads[1].size, 712000000)

    def test_zorin_newest_per_edition(self):
        b = sources.ZORIN_MIRROR
        seed({b: dirlist("16/", "17/", "18/"),
              b + "18/": dirlist("Zorin-OS-18-Core-64-bit.iso", "Zorin-OS-18-Core-64-bit-r2.iso", "Zorin-OS-18-Lite-64-bit.iso",
                                 "Zorin-OS-18-Education-64-bit.iso", "Zorin-OS-17.3-Core-64-bit.iso")})
        r = sources.zorin()
        self.assertEqual(r.version, "18")
        self.assertEqual([d.label for d in r.downloads], ["Core (Zorin desktop)", "Lite (for older PCs)", "Education"])
        self.assertTrue(r.downloads[0].url.endswith("-r2.iso"))

    def test_openmediavault(self):
        seed({"https://sourceforge.net/projects/openmediavault/rss?path=/iso": rss(
            "openmediavault", "/iso/8.0.6/openmediavault_8.0.6-amd64.iso", "/iso/7.4.17/openmediavault_7.4.17-amd64.iso")})
        r = sources.openmediavault()
        self.assertEqual((r.version, r.downloads[0].label), ("8.0.6", "Installer ISO"))

    def test_libreelec_mirror_fallback(self):
        seed({sources.LIBREELEC_RELEASES: dirlist(
            "LibreELEC-RPi5.aarch64-12.2.1.img.gz", "LibreELEC-RPi5.aarch64-12.0.2.img.gz", "LibreELEC-RPi4.aarch64-12.2.1.img.gz",
            "LibreELEC-RPi4.arm-11.0.6.img.gz", "LibreELEC-Generic.x86_64-12.2.1.img.gz", "LibreELEC-RPi5.aarch64-13.0-beta1.img.gz")})
        r = sources.libreelec()   # Pi Imager catalogue is "offline" -> releases listing
        self.assertEqual((r.version, [d.label for d in r.downloads]), ("12.2.1", ["Raspberry Pi 5", "Raspberry Pi 4"]))

    def test_batocera_boards(self):
        h = sources.BATOCERA_HOSTS[0]
        seed({h + "bcm2712/stable/last/": dirlist("batocera-bcm2712-bcm2712-42-20261101.img.gz"),
              h + "bcm2711/stable/last/": dirlist("batocera-bcm2711-bcm2711-42-20261101.img.gz"),
              h + "x86_64/stable/last/": dirlist("batocera-x86_64-42-20261101.img.gz", "batocera-x86_64-42-20261101.img.gz.sha256")})
        r = sources.batocera()
        self.assertEqual((r.version, r.released), ("42", "2026-11-01"))
        self.assertEqual([(d.label, d.arch) for d in r.downloads],
                         [("Raspberry Pi 5", "arm64"), ("Raspberry Pi 4", "arm64"), ("PC (x86-64)", "x86_64")])

    def test_gparted_live(self):
        seed({"https://sourceforge.net/projects/gparted/rss?path=/gparted-live-stable": rss(
            "gparted", "/gparted-live-stable/1.7.0-8/gparted-live-1.7.0-8-amd64.iso",
            "/gparted-live-stable/1.7.0-8/gparted-live-1.7.0-8-amd64.zip",
            "/gparted-live-stable/1.7.0-8/gparted-live-1.7.0-8-i686.iso")})
        r = sources.gparted()
        self.assertEqual((r.version, [d.label for d in r.downloads]), ("1.7.0-8", ["Live ISO", "Live ZIP (for USB)"]))

    def test_rescuezilla_bases(self):
        def a(n):
            return {"name": n, "browser_download_url": f"https://github.com/r/{n}", "size": 1, "digest": f"sha256:{H}"}
        seed({"https://api.github.com/repos/rescuezilla/rescuezilla/releases/latest": {
            "tag_name": "2.6.2", "published_at": "2026-10-01T00:00:00Z",
            "assets": [a("rescuezilla-2.6.2-64bit.jammy.iso"), a("rescuezilla-2.6.2-64bit.noble.iso"),
                       a("rescuezilla-2.6.2-32bit.bionic.iso"), a("SHA256SUM")]}})
        r = sources.rescuezilla()
        self.assertEqual([d.label for d in r.downloads], ["64-bit · Ubuntu Noble base", "64-bit · Ubuntu Jammy base"])

    def test_puppy_sourceforge_series(self):
        seed({"https://sourceforge.net/projects/pb-gh-releases/rss?path=/": rss("pb-gh-releases",
            "/TrixiePup64Wayland_release/TrixiePup64Wayland_11.0.2.iso",
            "/TrixiePup64Wayland_release/devx_trixiepup64wayland_11.0.2.sfs",
            "/BookwormPup64_release/BookwormPup64_10.0.12.iso",
            "/TrixiePup64Wayland_release/TrixiePup64Wayland_11.0.1.iso",
            "/BookwormPup32_release/BookwormPup32_10.0.12.iso")})
        r = sources.puppy()
        self.assertEqual(r.version, "11.0.2")
        self.assertEqual([d.label for d in r.downloads], ["TrixiePup64Wayland 11.0.2", "BookwormPup64 10.0.12"])

    def test_whonix_new_download_host(self):
        b = "https://www.whonix.org/download/"
        seed({b + "ova/": dirlist("18.1.0.2/", "18.2.4.3/"),
              b + "ova/18.2.4.3/": dirlist("Whonix-LXQt-18.2.4.3.Intel_AMD64.ova", "Whonix-CLI-18.2.4.3.Intel_AMD64.ova",
                                           "Whonix-LXQt-18.2.4.3.Intel_AMD64.ova.sha512sums"),
              b + "ova/18.2.4.3/Whonix-LXQt-18.2.4.3.Intel_AMD64.ova.sha512sums":
                  "e" * 128 + "  Whonix-LXQt-18.2.4.3.Intel_AMD64.ova\n",
              b + "libvirt/": dirlist("18.2.4.3/"),
              b + "libvirt/18.2.4.3/": dirlist("Whonix-LXQt-18.2.4.3.Intel_AMD64.qcow2.libvirt.xz")})
        e = runner.check_one(next(s for s in sources.SOURCES if s.id == "whonix"))
        self.assertEqual((e["status"], e["version"]), ("ok", "18.2.4.3"))
        self.assertEqual([(d["label"], d["kind"]) for d in e["downloads"]],
                         [("VirtualBox · LXQt", "vm"), ("VirtualBox · CLI", "vm"), ("KVM (libvirt) · LXQt", "vm")])
        self.assertEqual(e["downloads"][0]["checksum"]["algo"], "sha512")

    def test_kicksecure_wiki_fallback(self):
        page = ('<p>Download</p><a href="https://www.kicksecure.com/download/ova/18.2.4.3/'
                'Kicksecure-LXQt-18.2.4.3.Intel_AMD64.ova">Download Kicksecure LXQt</a>'
                '<a href="https://www.kicksecure.com/download/ova/18.2.4.3/Kicksecure-LXQt-18.2.4.3.Intel_AMD64.ova.asc">sig</a>')
        seed({"https://www.kicksecure.com/wiki/VirtualBox": page})   # download listing is "offline"
        e = runner.check_one(next(s for s in sources.SOURCES if s.id == "kicksecure"))
        self.assertEqual((e["status"], e["version"]), ("ok", "18.2.4.3"))
        self.assertEqual([(d["label"], d["arch"]) for d in e["downloads"]], [("VirtualBox · LXQt", "x86_64")])

    def test_blackarch_newest_and_mirrors_folded(self):
        page = "".join(f'<a href="https://{m}/blackarch/iso/blackarch-linux-{t}-{d}-x86_64.iso">ISO</a>'
                       for m in ("ftp.halifax.rwth-aachen.de", "mirror.cyberbits.eu")
                       for t in ("full", "slim", "netinst") for d in ("2026.06.01", "2025.12.01"))
        seed({"https://blackarch.org/downloads.html": page})
        e = runner.check_one(next(s for s in sources.SOURCES if s.id == "blackarch"))
        self.assertEqual(e["version"], "2026.06.01")
        self.assertEqual([d["label"] for d in e["downloads"]],
                         ["Full (all tools)", "Slim (Xfce, common tools)", "Net installer"])
        self.assertEqual(len(e["downloads"][0]["mirrors"]), 1)

    def test_fydeos_device_pages(self):
        img5 = "https://download.fydeos.io/rpi5/FydeOS_for_RaspberryPi5_v21.0-io-stable.img.xz"
        img4 = "https://download.fydeos.io/rpi4/FydeOS_for_RaspberryPi4_v21.0-io-stable.img.xz"
        seed({"https://fydeos.io/download/device/rpi5-fydeos/":   # plain <a> link + hash beside it
                  f'<a href="{img5}">Download</a><code>SHA-256: {H}</code>',
              "https://fydeos.io/download/device/rpi4-fydeos/":   # only in embedded page data
                  f'<script id="__NEXT_DATA__">{{"url":"{img4}","sha256":"{"a" * 64}"}}</script>'})
        r = sources.fydeos()
        self.assertEqual(r.version, "21.0")
        self.assertEqual([(d.label, d.arch, d.checksum["value"]) for d in r.downloads],
                         [("Raspberry Pi 5 / 500 / 500+", "arm64", H), ("Raspberry Pi 4 / 400", "arm64", "a" * 64)])

    def test_max2play_sourceforge(self):
        def item(p, date):
            return (f"<item><title>{p}</title><link>https://sourceforge.net/projects/max2play/files{p}/download</link>"
                    f"<pubDate>{date}</pubDate></item>")
        feed = "<rss><channel>" + item("/Raspberry_Pi/2.58/max2play_rpi_2.58.zip", "Mon, 01 Mar 2021 10:00:00 UT") + \
            item("/Raspberry_Pi/2.58/max2play_rpi_2.58_audiophile.zip", "Mon, 01 Mar 2021 09:00:00 UT") + \
            item("/Raspberry_Pi/2.56/max2play_rpi_2.56.zip", "Mon, 01 Jun 2020 10:00:00 UT") + "</channel></rss>"
        seed({"https://sourceforge.net/projects/max2play/rss?path=/Raspberry_Pi": feed})
        r = sources.max2play()
        self.assertEqual((r.version, r.released), ("2.58", "2021-03-01"))
        self.assertEqual([d.label for d in r.downloads], ["max2play_rpi_2.58.zip", "max2play_rpi_2.58_audiophile.zip"])

    def test_vm_kind(self):
        self.assertEqual(model.kind_of("https://x/Whonix-Xfce-17.Intel_AMD64.ova"), "vm")
        self.assertEqual(model.kind_of("https://x/Whonix-Xfce-17.Intel_AMD64.qcow2.libvirt.xz"), "vm")
        self.assertEqual(model.kind_of("https://x/os.iso"), "iso")


if __name__ == "__main__":
    unittest.main()


class LordOS(Base):
    def test_uses_newest_release_with_images(self):
        def a(n, size=1):
            return {"name": n, "size": size, "digest": f"sha256:{H}",
                    "browser_download_url": f"https://github.com/lordbasex/LordOS/releases/download/x/{n}"}
        seed({"https://api.github.com/repos/lordbasex/LordOS/releases?per_page=30": [
            {"tag_name": "v0.8.9.6.3-beta", "prerelease": True, "published_at": "2026-12-05T00:00:00Z",
             "assets": [a("lordos_imager_0.8.8.6_x64_setup.exe"), a("lordos_imager_0.8.8.6_amd64.deb")]},
            {"tag_name": "v0.8.9-beta", "prerelease": True, "published_at": "2026-11-28T00:00:00Z",
             "assets": [a("lordos-0.8.9-rpi5-arm64.img.xz"), a("lordos-live-0.8.9-arm64.iso"),
                        a("lordos-live-0.8.9-amd64.iso", 1_200_000_000), a("lordos-0.8.9-amd64.ova"), a("SHA256SUMS")]},
            {"tag_name": "v0.8.6-beta", "assets": [a("lordos-live-0.8.6-amd64.iso")]}]})
        e = runner.check_one(next(s for s in sources.SOURCES if s.id == "lordos"))
        self.assertEqual((e["status"], e["version"], e["released"]), ("ok", "0.8.9 beta", "2026-11-28"))
        self.assertEqual([(d["label"], d["arch"], d["kind"]) for d in e["downloads"]], [
            ("Live ISO", "x86_64", "iso"), ("VirtualBox / VMware (OVA)", "x86_64", "vm"),
            ("Live ISO (UEFI / VM)", "arm64", "iso"), ("Raspberry Pi 5", "arm64", "img")])
        self.assertEqual(e["downloads"][0]["checksum"]["value"], H)
        self.assertIn("0.8.9.6.3-beta", e["diagnostics"][0])


class Herizon(Base):
    VER = "1.2.4-internal.r15r4.20261213.12"
    ISO = f"herizon-os-{VER}-amd64.iso"
    SHA = "956b576a9191f1ce3ae26f8e97d306a02807d13ab27c09511c991e5d133e9799"

    def test_sourceforge_build_with_sha256sums(self):
        seed({"https://sourceforge.net/projects/herizon-linux/rss?path=/": rss("herizon-linux",
                f"/{self.VER}/{self.ISO}", f"/{self.VER}/SHA256SUMS", f"/{self.VER}/source/herizon-{self.VER}-source-addendum.tar.xz",
                "/1.2.3-internal.r14.20261120.3/herizon-os-1.2.3-internal.r14.20261120.3-amd64.iso"),
              f"https://downloads.sourceforge.net/project/herizon-linux/{self.VER}/SHA256SUMS":
                f"{self.SHA}  {self.ISO}\n"})
        e = runner.check_one(next(s for s in sources.SOURCES if s.id == "herizon"))
        self.assertEqual((e["status"], e["version"]), ("ok", self.VER))
        self.assertEqual(e["note"], "Development build, not a stable release.")
        d = e["downloads"][0]
        self.assertEqual((d["label"], d["arch"], d["checksum"]["value"]), ("Installer ISO (XFCE)", "x86_64", self.SHA))


class OtherOSes(Base):
    def test_openindiana_hipster(self):
        b = sources.OPENINDIANA_HIPSTER
        seed({b: dirlist("2025.04/", "2025.10/", "README"),
              b + "2025.10/": dirlist("OI-hipster-gui-20251026.iso", "OI-hipster-gui-20251026.usb",
                                      "OI-hipster-text-20251026.iso", "OI-hipster-minimal-20251026.iso",
                                      "OI-hipster-gui-20251026.iso.sha256sum")})
        r = sources.openindiana()
        self.assertEqual((r.version, r.released), ("Hipster 2025.10", "2025-10-26"))
        self.assertEqual([d.label for d in r.downloads], ["Live desktop (MATE) · ISO", "Live desktop (MATE) · USB image",
                                                          "Text installer · ISO", "Minimal · ISO"])
        self.assertEqual(r.downloads[1].kind, "img")

    def test_reactos_sourceforge(self):
        seed({"https://sourceforge.net/projects/reactos/rss?path=/ReactOS": rss("reactos",
            "/ReactOS/0.4.15/ReactOS-0.4.15-release-1-gb6088a6-iso.zip",
            "/ReactOS/0.4.15/ReactOS-0.4.15-release-1-gb6088a6-live.zip",
            "/ReactOS/0.4.15/ReactOS-0.4.15-release-1-gb6088a6-src.zip",
            "/ReactOS/0.4.14/ReactOS-0.4.14-release-19-gb6088a6-iso.zip")})
        r = sources.reactos()
        self.assertEqual(r.version, "0.4.15")
        self.assertEqual([(d.label, d.arch) for d in r.downloads],
                         [("Boot CD (installer, zipped ISO)", "x86"), ("Live CD (zipped ISO)", "x86")])

    def test_freedos(self):
        b = sources.FREEDOS_DIST
        seed({b: dirlist("1.2/", "1.3/", "1.4/"),
              b + "1.4/": dirlist("FD14-LiveCD.zip", "FD14-FullUSB.zip", "FD14-LiteUSB.zip", "FD14-LegacyCD.zip",
                                  "FD14-BonusCD.zip", "FD14-FloppyEdition.zip", "FD14-SourceCD.zip", "verify.txt")})
        r = sources.freedos()
        self.assertEqual(r.version, "1.4")
        self.assertEqual([d.label for d in r.downloads][:3],
                         ["Live CD (zipped ISO)", "Legacy CD (zipped ISO)", "Bonus CD (zipped ISO)"])
        self.assertEqual(len(r.downloads), 6)

    REAL = ("https://dl.google.com/dl/edgedl/chromeos/recovery/"
            "chromeos_16805.36.0_reven_recovery_stable-channel_RevenMPKeys-v11.bin.zip")

    def _with_redirects(self, mapping):
        from distrodeck import net
        net.REPLAY_REDIRECTS = mapping
        self.addCleanup(setattr, net, "REPLAY_REDIRECTS", None)

    def test_chromeos_flex_latest_redirect_and_milestone(self):
        self._with_redirects({sources.CHROMEOS_FLEX_LATEST: (self.REAL, 1_400_000_000)})
        seed({sources.CHROMEOS_FLEX_RECOVERY: [
            {"version": "16805.36.0", "chrome_version": "142.0.7444.181", "url": self.REAL},
            {"version": "16328.65.0", "chrome_version": "136.0.7103.168", "url": "https://x/old.bin.zip"}]})
        e = runner.check_one(next(s for s in sources.SOURCES if s.id == "chromeos-flex"))
        self.assertEqual((e["status"], e["version"]), ("ok", "142 (16805.36.0)"))
        d = e["downloads"][0]
        self.assertEqual((d["url"], d["size"], d["kind"]), (sources.CHROMEOS_FLEX_LATEST, 1_400_000_000, "archive"))

    def test_chromeos_flex_build_only_when_catalogue_down(self):
        self._with_redirects({sources.CHROMEOS_FLEX_LATEST: (self.REAL, None)})
        self.assertEqual(sources.chromeos_flex().version, "16805.36.0")

    def test_chromeos_flex_falls_back_to_catalogue(self):
        self._with_redirects({})   # redirect not resolvable
        seed({sources.CHROMEOS_FLEX_RECOVERY: [{"version": "16805.36.0", "chrome_version": "142.0", "url": self.REAL}]})
        r = sources.chromeos_flex()
        self.assertEqual((r.version, r.downloads[0].url), ("142 (16805.36.0)", self.REAL))
