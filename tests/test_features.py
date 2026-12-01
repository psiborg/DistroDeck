"""Tests for checksums, health tracking and fixture record/replay."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from distrodeck import checksums, fixtures, model, net, runner, sources  # noqa: E402
from distrodeck.net import FetchError  # noqa: E402
from test_backend import Base, dirlist, seed  # noqa: E402

H1, H2, H3 = "a" * 64, "b" * 64, "c" * 64
H512 = "d" * 128


class ChecksumParsing(unittest.TestCase):
    def test_gnu_bsd_bare_and_signed(self):
        text = ("-----BEGIN PGP SIGNED MESSAGE-----\nHash: SHA256\n\n"
                f"# Fedora-KDE-43.iso: 2000 bytes\nSHA256 (Fedora-KDE-43.iso) = {H1}\n"
                f"{H2}  ubuntu-26.10-desktop-amd64.iso\n{H3} *./linuxmint-22.2-xfce-64bit.iso\n"
                "-----BEGIN PGP SIGNATURE-----\n")
        t = checksums.parse_checksums(text)
        self.assertEqual(t["Fedora-KDE-43.iso"], ("sha256", H1))
        self.assertEqual(t["ubuntu-26.10-desktop-amd64.iso"], ("sha256", H2))
        self.assertEqual(t["linuxmint-22.2-xfce-64bit.iso"], ("sha256", H3))
        self.assertEqual(checksums.parse_checksums(f"{H1}\n", default_name="x.iso"), {"x.iso": ("sha256", H1)})

    def test_prefers_sha256_and_maps_single_entry_alias(self):
        t = checksums.parse_checksums(f"SHA512 (a.iso) = {H512}\nSHA256 (a.iso) = {H1}\n")
        self.assertEqual(t["a.iso"], ("sha256", H1))
        t = checksums.parse_checksums(f"{H2}  openSUSE-Tumbleweed-DVD-x86_64-Snapshot20261120-Media.iso\n",
                                      default_name="openSUSE-Tumbleweed-DVD-x86_64-Current.iso")
        self.assertEqual(t["openSUSE-Tumbleweed-DVD-x86_64-Current.iso"], ("sha256", H2))

    def test_github_digest(self):
        self.assertEqual(checksums.from_digest(f"sha256:{H1}", "gh")["value"], H1)
        self.assertIsNone(checksums.from_digest("md5:abc", "gh"))


class ChecksumAttach(Base):
    def test_folder_sums_file_and_per_file_and_skips(self):
        folder = "https://cdimage.debian.org/debian-cd/current-live/amd64/iso-hybrid/"
        per = "https://download.opensuse.org/tumbleweed/iso/"
        seed({folder: dirlist("debian-live-13.2.0-amd64-gnome.iso", "debian-live-13.2.0-amd64-kde.iso",
                              "SHA256SUMS", "SHA256SUMS.sign", "SHA512SUMS"),
              folder + "SHA256SUMS": f"{H1}  debian-live-13.2.0-amd64-gnome.iso\n",
              folder + "SHA512SUMS": f"{H512}  debian-live-13.2.0-amd64-kde.iso\n",
              per: dirlist("openSUSE-Tumbleweed-DVD-x86_64-Current.iso",
                           "openSUSE-Tumbleweed-DVD-x86_64-Current.iso.sha256"),
              per + "openSUSE-Tumbleweed-DVD-x86_64-Current.iso.sha256":
                  f"{H2}  openSUSE-Tumbleweed-DVD-x86_64-Snapshot20261120-Media.iso\n"})
        D = model.Download
        dls = [D("GNOME", folder + "debian-live-13.2.0-amd64-gnome.iso"),
               D("KDE", folder + "debian-live-13.2.0-amd64-kde.iso"),
               D("TW", per + "openSUSE-Tumbleweed-DVD-x86_64-Current.iso"),
               D("Ventoy", "https://github.com/ventoy/Ventoy/releases/download/v1/x.iso"),
               D("Page", "https://example.org/download/", kind="page")]
        checksums.attach_checksums(dls)
        self.assertEqual((dls[0].checksum["algo"], dls[0].checksum["value"]), ("sha256", H1))
        self.assertEqual(dls[0].checksum["source"], folder + "SHA256SUMS")
        self.assertEqual(dls[1].checksum["algo"], "sha512")
        self.assertEqual(dls[2].checksum["value"], H2)
        self.assertIsNone(dls[3].checksum)
        self.assertIsNone(dls[4].checksum)

    def test_feed_hashes_from_handlers(self):
        seed({"https://fedoraproject.org/releases.json": [
            {"version": "43", "arch": "x86_64", "variant": "Workstation", "subvariant": "Workstation",
             "link": "https://dl/Fedora-Workstation-Live-43.iso", "sha256": H1, "size": "1"}]})
        r = sources.fedora()
        self.assertEqual(r.downloads[0].checksum["value"], H1)
        seed({"https://api.github.com/repos/ventoy/Ventoy/releases/latest": {
            "tag_name": "v1.1", "assets": [{"name": "ventoy-1.1-livecd.iso", "digest": f"sha256:{H2}",
                                            "browser_download_url": "https://g/l.iso", "size": 1}]}})
        self.assertEqual(sources.ventoy().downloads[0].checksum["value"], H2)


class TLS(unittest.TestCase):
    def test_cert_error_not_retried_and_explained(self):
        import ssl
        import urllib.error
        import urllib.request
        calls = []

        def bad_cert(*a, **k):
            calls.append(1)
            raise urllib.error.URLError(ssl.SSLCertVerificationError(1, "unable to get local issuer certificate"))
        orig_open, orig_backend, orig_ctx = urllib.request.urlopen, net.TLS_BACKEND, net._CERTIFI_CTX
        urllib.request.urlopen, net.TLS_BACKEND, net._CERTIFI_CTX = bad_cert, "python", None
        try:
            with self.assertRaises(FetchError) as cm:
                net._download("https://www.kicksecure.com/wiki/Download")
        finally:
            urllib.request.urlopen, net.TLS_BACKEND, net._CERTIFI_CTX = orig_open, orig_backend, orig_ctx
        self.assertEqual(len(calls), 1)
        self.assertIn("truststore", str(cm.exception))


class Health(unittest.TestCase):
    def step(self, prev, status, t):
        e = {"id": "x", "status": status, "checked_at": t, "version": "1" if status != "error" else None,
             "error": "boom" if status == "error" else None, "downloads": []}
        return runner.merge_previous(e, prev)

    def test_fail_streak(self):
        e = self.step(None, "ok", "T1")
        e = self.step(e, "error", "T2")
        self.assertEqual((e["fail_streak"], e["failing_since"]), (1, "T2"))
        e = self.step(e, "error", "T3")
        self.assertEqual((e["fail_streak"], e["failing_since"]), (2, "T2"))
        e = self.step(e, "ok", "T4")
        self.assertEqual((e["fail_streak"], e["failing_since"]), (0, None))

    def test_downgrade_is_flagged_and_clears(self):
        e = self.step(None, "ok", "T1")
        e = self.step(e, "manual", "T2")
        self.assertEqual((e["degraded_from"], e["degraded_since"]), ("ok", "T2"))
        e = self.step(e, "partial", "T3")       # still below ok: same incident
        self.assertEqual((e["degraded_from"], e["degraded_since"]), ("ok", "T2"))
        e = self.step(e, "error", "T4")         # error keeps the downgrade on record
        self.assertEqual(e["degraded_from"], "ok")
        e = self.step(e, "ok", "T5")
        self.assertIsNone(e["degraded_from"])

    def test_always_manual_is_not_degraded(self):
        e = self.step(None, "manual", "T1")
        e = self.step(e, "manual", "T2")
        self.assertIsNone(e["degraded_from"])


class RecordReplay(unittest.TestCase):
    def test_round_trip_detects_handler_change(self):
        server = {"https://os.example/rel/": dirlist("os-2.0-amd64.iso", "SHA256SUMS"),
                  "https://os.example/rel/SHA256SUMS": f"{H1}  os-2.0-amd64.iso\n"}

        def fake(url):
            if url in server:
                return server[url]
            raise FetchError(f"HTTP 404 Not Found for {url}")

        def handler():
            files = net.dir_files("https://os.example/rel/", r"^os-([\d.]+)-amd64\.iso$")
            return model.Result(files[0][2].group(1), downloads=[model.Download("ISO", files[0][1])])

        src = sources.Source("example", "Example", "Other", "https://os.example/", handler)
        orig = net._download
        net._download = fake
        with tempfile.TemporaryDirectory() as d:
            try:
                runner.run(path=Path(d) / "out.json", sources=[src], record_dir=Path(d))
            finally:
                net._download = orig
            fx = fixtures.load(Path(d) / "example.json.gz")
            self.assertEqual(fx["expected"]["downloads"][0][2], H1)
            self.assertIn("https://os.example/rel/SHA256SUMS", fx["responses"])

            # replay offline: identical result
            net._download = lambda u: (_ for _ in ()).throw(AssertionError(f"network used: {u}"))
            try:
                got = fixtures.snapshot(fixtures.replay(src, fx))
                self.assertEqual(fixtures.diff(fx["expected"], got), [])
                # a broken handler change is caught
                bad = sources.Source("example", "Example", "Other", "https://os.example/",
                                     lambda: model.Result("2.0", downloads=[model.Download("ISO", "https://os.example/x.iso")]))
                problems = fixtures.diff(fx["expected"], fixtures.snapshot(fixtures.replay(bad, fx)))
            finally:
                net._download = orig
            self.assertTrue(any("missing download" in p for p in problems))


if __name__ == "__main__":
    unittest.main()
