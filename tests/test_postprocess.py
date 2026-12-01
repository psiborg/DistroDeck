"""Download clean-ups, using shapes from a real run (Nov 2026)."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from distrodeck import model, postprocess, sources  # noqa: E402
from test_backend import Base, seed  # noqa: E402

D = model.Download


class Mirrors(unittest.TestCase):
    def test_blendos_mirrors_grouped_and_labelled(self):
        urls = ["https://git.blendos.co/api/v4/projects/32/jobs/artifacts/main/raw/blendOS.iso?job=build-job",
                "https://nl.blendos.niranjan.co/blendOS.iso", "https://at.blendos.niranjan.co/blendOS.iso",
                "https://mirror.funami.tech/blendos/blendOS.iso",
                "https://mirror.ico277.xyz/blendos/testing/blendos-20240310-x8664.iso",
                "https://blend.asterisk.lol/dvd/v4/blendOS.iso",
                "https://blendos.mirrors.theom.nz/isos/testing/blendos-20240310-x8664.iso"]
        out = postprocess.normalize([D("Download", u) for u in urls])
        self.assertEqual([d.label for d in out], ["blendOS.iso", "blendos-20240310-x8664.iso"])
        self.assertEqual(len(out[0].mirrors), 4)
        self.assertEqual(len(out[1].mirrors), 1)
        hosts = [m["host"] for m in out[0].to_dict()["mirrors"]]
        self.assertIn("mirror.funami.tech", hosts)

    def test_ubuntudde_repo_and_sourceforge(self):
        out = postprocess.normalize([
            D("ubuntudde-23.04-amd64-desktop.iso", "https://repo.ubuntudde.com/releases/23.04/ubuntudde-23.04-amd64-desktop.iso"),
            D("ubuntudde-23.04-amd64-desktop.iso",
              "https://sourceforge.net/projects/ubuntudde/files/23.04/ubuntudde-23.04-amd64-desktop.iso/download")])
        self.assertEqual(len(out), 1)
        self.assertIn("sourceforge.net", out[0].mirrors[0])

    def test_conflicting_checksums_are_not_mirrors(self):
        a = D("ISO", "https://a.example/os.iso", checksum={"algo": "sha256", "value": "a" * 64, "source": "x"})
        b = D("ISO", "https://b.example/os.iso", checksum={"algo": "sha256", "value": "b" * 64, "source": "y"})
        self.assertEqual(len(postprocess.normalize([a, b])), 2)

    def test_https_preferred_as_primary(self):
        out = postprocess.normalize([D("ISO", "http://a.example/os.iso"), D("ISO", "https://b.example/os.iso")])
        self.assertEqual((out[0].url, out[0].mirrors), ("https://b.example/os.iso", ["http://a.example/os.iso"]))

    def test_distinct_files_and_pages_untouched(self):
        dls = [D("Standard", "https://g/rufus-4.16.exe", kind="installer"), D("Portable", "https://g/rufus-4.16p.exe", kind="installer"),
               D("Download page", "https://x/", None, kind="page"), D("Download page", "https://x/", None, kind="page")]
        self.assertEqual(len(postprocess.normalize(dls)), 4)


class ArchAndLabels(unittest.TestCase):
    def test_vanilla_and_omarchy_arm_detected(self):
        out = postprocess.normalize([
            D("GNOME", "https://github.com/Vanilla-OS/live-iso/releases/download/3.0/Vanilla-OS-3-stable-amd64.20261106.iso"),
            D("GNOME", "https://github.com/Vanilla-OS/live-iso/releases/download/3.0/Vanilla-OS-3-stable-arm64.20261106.iso"),
            D("Omarchy 4.5.0 (ARM)", "https://iso.omarchy.org/omarchy-4.5.0-aarch64.iso")])
        self.assertEqual([d.arch for d in out], ["x86_64", "arm64", "arm64"])

    def test_generic_labels_replaced(self):
        for label in ("Download", "Mirror 3", "288 MB", "Download Image:Download", "download now"):
            d = D(label, "https://x/os-1.0-amd64.iso")
            postprocess.fix_label(d)
            self.assertEqual(d.label, "os-1.0-amd64.iso", label)
        d = D("KDE Plasma", "https://x/os.iso")
        postprocess.fix_label(d)
        self.assertEqual(d.label, "KDE Plasma")


class Handlers(Base):
    def test_minix_labels_are_releases(self):
        page = ('<a href="http://download.minix3.org/iso/minix_R3.2.1-972156d.iso.bz2">256 MB</a>'
                '<a href="http://download.minix3.org/iso/minix_R3.3.0-588a35b.iso.bz2">288 MB</a>')
        seed({"https://wiki.minix3.org/doku.php?id=www:download:start": page})
        r = sources.minix3()
        self.assertEqual(([d.label for d in r.downloads], r.version), (["R3.3.0", "R3.2.1"], "3.3.0"))

    def test_pop_generic_and_nvidia(self):
        base = "https://api.pop-os.org/builds/26.04/"
        seed({base + "generic": {"version": "26.04", "url": "https://iso.pop-os.org/26.04/amd64/generic/8/pop-os_26.04_amd64_generic_8.iso",
                                 "sha_sum": "a" * 64, "size": 1},
              base + "nvidia": {"version": "26.04", "url": "https://iso.pop-os.org/26.04/amd64/nvidia/8/pop-os_26.04_amd64_nvidia_8.iso",
                                "sha_sum": "b" * 64, "size": 2}})
        r = sources.pop_os()
        self.assertEqual([d.label for d in r.downloads],
                         ["COSMIC · Generic (Intel/AMD graphics)", "COSMIC · NVIDIA graphics"])


if __name__ == "__main__":
    unittest.main()
