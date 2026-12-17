# DistroDeck

A dashboard PWA that tracks the latest releases of Linux distributions, BSDs,
other operating systems, Raspberry Pi images and boot/rescue tools, and links
straight to the ISO/IMG, with checksums where the project publishes them.
The full list is in the [Catalogue](#catalogue) below.

- **PC distros and BSDs**: x86-64 / amd64 images only (BSD-based group: FreeBSD, OpenBSD, NetBSD)
- **Raspberry Pi**: arm64 images (32-bit is shown only when a project has nothing else, and is flagged)
- **Multiple desktops**: every edition is listed (Debian live GNOME/KDE/Xfce/…, Mint Cinnamon/MATE/Xfce + LMDE, Fedora Workstation/KDE/Spins, Garuda editions, Manjaro editions, MX Xfce/KDE/Fluxbox, openSUSE live images, etc.)

Browsers can't fetch most distro sites (CORS), so a **Python backend** does all
the fetching and writes `data/distros.json`. The frontend only reads that file.

## Run it

Requires Python 3.9+ and nothing else (standard library only).

Optional: `pip install -r requirements-optional.txt` (`truststore`, `certifi`).
A few sites (Whonix and Kicksecure, for example) send an incomplete TLS
certificate chain. Browsers cope with that, but plain Python reports
`CERTIFICATE_VERIFY_FAILED`. With `truststore` installed, the backend verifies
through your operating system's certificate store instead, which on Windows and
macOS fills in the missing certificate. Verification is never turned off.

Quick start on port 5003. The scripts open the dashboard in your default browser, and extra arguments pass through to the server:

```bash
./start.sh                 # Linux / macOS
start.bat                  # Windows
./start.sh --interval 6    # e.g. also auto-check every 6 hours
```

Or run the server directly:

```bash
# Live mode: serves the dashboard and adds a "Check now" button + per-card re-check
python backend/server.py                  # http://127.0.0.1:8080
python backend/server.py --interval 6     # also auto-check every 6 hours
python backend/server.py --host 0.0.0.0   # reachable from your LAN
python backend/server.py --open           # open the default browser once it's listening

# One-shot check (CLI), e.g. from cron
python backend/fetch_distros.py           # all
python backend/fetch_distros.py ubuntu fedora debian
python backend/fetch_distros.py --list    # ids
```

### Static mode (GitHub Pages)

`.github/workflows/check-distros.yml` runs the checker daily, then commits
`data/distros.json`. Enable Pages on the repo root and the dashboard runs as a
static site. It detects that `/api` is missing and reads the JSON file instead.
You can also start the workflow by hand from the Actions tab, optionally for
specific ids.

## How the checks work

Each distro has a handler in `backend/distrodeck/sources.py`. They prefer the
most stable source a project offers:

| Strategy | Used for |
|---|---|
| Official JSON/YAML feeds | Arch releng JSON, Fedora `releases.json` (Fedora, Kinoite, Silverblue), Tails `latest.json`, Alpine `latest-releases.yaml`, Manjaro `iso-info`, Pop!_OS builds API, Ubuntu `meta-release` |
| Raspberry Pi Imager catalogue | Raspberry Pi OS, OctoPi, Recalbox, RetroPie, Volumio, Lakka (fallback) |
| Mirror directory listings | Debian, Kali, Mint, Parrot, OSGeoLive, AlmaLinux, Qubes, Garuda, CachyOS, EndeavourOS, Redox, Ubuntu (+ all official flavours, Studio, RPi), Proxmox VE, Rocky, CentOS Stream, OPNsense, openSUSE, Haiku |
| GitHub releases / tags | Home Assistant OS, Memtest86+ (version), Ventoy, Rufus, Bazzite (version), Vanilla OS, Ubuntu Touch installer, DietPi (version), motionEyeOS, Omarchy/Omakub, Pi-Apps, PiKISS |
| SourceForge RSS | MX Linux, Q4OS, SystemRescue, Clonezilla, CachyOS, Garuda, Mainstream, Wubuntu |
| Page scraping (fallback) | NixOS (+ per-ISO .sha256), Memtest86+, blendOS, Mainstream, Commodore OS, elementary, Kicksecure, PureOS, TrueNAS, UbuntuDDE, Wubuntu, FydeOS, … |

Status LEDs:

- 🟢 **OK**: a version and a direct image link were found
- 🟡 **Partial**: a version or image links, but not both
- 🔵 **Manual**: no direct image (JS-only site, pay-what-you-want page, installer script); the card links the download page
- 🔴 **Error**: the check failed. The card keeps the last good data (dashed border) and shows the error

When a version changes, the card shows **▲ from x.y** and the JSON records
`previous_version` / `changed_at`. The **NEW** badge is per viewer: it marks
versions you haven't seen since you last pressed *Mark all seen*.

## Checksums

Each download row shows a **SHA256** (or SHA512) chip when the project
publishes a hash. Click it to copy the hash, and hover to see where it came
from. Hashes come from the project's own feed (Fedora, Alpine, Tails, Pop!_OS,
Pi Imager, GitHub release digests) or from a checksum file in the ISO's folder
(`SHA256SUMS`, `sha256sum.txt`, `CHECKSUM`, BSD-style `SHA256`, per-file
`.sha256`). Verify after downloading:

```bash
sha256sum file.iso                        # Linux
Get-FileHash file.iso -Algorithm SHA256   # Windows PowerShell
```

A hash fetched from the same server as the ISO catches corrupt downloads, not a
compromised mirror. For that, check the project's GPG signature.

## Health tracking

Every run updates two signals per distro:

- **Failing N checks in a row** (`fail_streak`, `failing_since`): the check
  errors repeatedly. The card keeps the last good data.
- **Was OK until …** (`degraded_from`, `degraded_since`): the status dropped
  below what this distro used to reach, e.g. OK → Manual. This usually means
  the site changed and a fallback quietly took over.

Both show on the card, in the CLI output and under *Needs attention*.

## Recorded fixtures (regression tests from real sites)

```bash
python backend/fetch_distros.py --record              # all distros
python backend/fetch_distros.py --record kali ubuntu  # some
```

This saves every response a check received, failures included, to
`tests/fixtures/<id>.json.gz`, along with the result it produced.
`python -m unittest discover -s tests` then replays each fixture offline and
fails if a handler now produces something different. After an intentional
change:

```bash
python tests/test_recorded.py --update [ids]   # accept new output, no network
```

Re-record when a site changes its layout and you've fixed the handler.
Recorded responses are whole web pages, so commit them only if you're happy
for them to be public.

## Catalogue

Everything DistroDeck tracks, grouped as on the dashboard. This section is
generated from `SOURCES` in `backend/distrodeck/sources.py`. After adding a
distro, refresh it with `python backend/fetch_distros.py --catalog`.

<!-- catalog:start -->
93 entries.

### Arch-based (10 · x86-64)

| Name | Description | id |
|---|---|---|
| [Arch](https://archlinux.org/download/) | Lightweight, rolling-release, do-it-yourself distribution. | `arch` |
| [blendOS](https://blendos.co/) | Immutable Arch-based OS that blends packages from other distros. | `blendos` |
| [CachyOS](https://cachyos.org/) | Performance-tuned Arch with optimized kernels and packages. | `cachyos` |
| [EndeavourOS](https://endeavouros.com/) | Close-to-vanilla Arch with a friendly installer. | `endeavouros` |
| [Garuda Linux](https://garudalinux.org/editions) | Gaming-focused Arch with Btrfs snapshots and many editions. | `garuda` |
| [Mainstream](https://mainstreamos.org/) | Arch-based desktop distribution. | `mainstream` |
| [Manjaro](https://manjaro.org/products/download/x86) | User-friendly Arch-based distro with tested, staged updates. | `manjaro` |
| [Omarchy](https://omarchy.org/) | Opinionated Arch + Hyprland setup by DHH. | `omarchy` |
| [Omakub](https://omakub.org/) | Opinionated developer setup script for Ubuntu by DHH. | `omakub` |
| [BlackArch](https://blackarch.org/downloads.html) | Arch-based penetration testing distro with thousands of tools. | `blackarch` |

### Debian-based (34 · x86-64)

| Name | Description | id |
|---|---|---|
| [Debian](https://www.debian.org/CD/http-ftp/#stable) | The universal operating system; stable, community-run. | `debian` |
| [Commodore OS](https://www.commodoreos.net/CommodoreOS.aspx) | Commodore-themed retro desktop based on Linux Mint. | `commodore-os` |
| [elementary OS](https://elementary.io/) | Ubuntu-based, macOS-like Pantheon desktop. | `elementary` |
| [Herizon Linux](https://jehorizon.com/herizon-linux/download/) | Debian 13 desktop with a built-in private, on-device AI assistant. | `herizon` |
| [Kali Linux](https://www.kali.org/get-kali/#kali-installer-images) | Penetration testing and security auditing; Purple adds defensive tools. | `kali` |
| [Kicksecure](https://www.kicksecure.com/) | Security-hardened Debian from the Whonix developers. | `kicksecure` |
| [Linux Mint](https://linuxmint.com/download.php) | Ubuntu-based classic desktop; LMDE is the Debian edition. | `linux-mint` |
| [LordOS](https://lordos.org/#download) | Debian-based OS with its own desktop, display server and Wayland compositor. | `lordos` |
| [MX Linux](https://mxlinux.org/download-links/) | Midweight Debian-based distro with handy MX tools. | `mx-linux` |
| [Parrot Security](https://parrotsec.org/download/) | Debian-based OS for security, privacy and development. | `parrot` |
| [Pop!_OS](https://pop.system76.com/) | System76's Ubuntu-based OS with the COSMIC desktop. | `pop-os` |
| [PureOS](https://pureos.net/) | Purism's FSF-endorsed, privacy-focused Debian derivative. | `pureos` |
| [OSGeoLive](https://live.osgeo.org/en/download.html) | Live system bundling open-source geospatial software. | `osgeolive` |
| [Q4OS](https://q4os.org/downloads1.html) | Lightweight Debian-based OS with Plasma or Trinity. | `q4os` |
| [Tails](https://tails.net/install/download/index.en.html) | Amnesic live OS that routes everything through Tor. | `tails` |
| [TrueNAS](https://www.truenas.com/download/) | ZFS-based network storage OS (Community Edition). | `truenas` |
| [Proxmox VE](https://www.proxmox.com/en/downloads) | Debian-based virtualization platform for KVM VMs and LXC containers. | `proxmox-ve` |
| [Ubuntu](https://ubuntu.com/download/desktop) | Canonical's popular desktop and server distribution. | `ubuntu` |
| [Ubuntu Studio](https://ubuntustudio.org/download/) | Ubuntu flavour for audio, video and graphics work. | `ubuntu-studio` |
| [Kubuntu](https://kubuntu.org/download/) | Official Ubuntu flavour with the KDE Plasma desktop. | `kubuntu` |
| [Xubuntu](https://xubuntu.org/download/) | Official Ubuntu flavour with the lightweight Xfce desktop. | `xubuntu` |
| [Lubuntu](https://lubuntu.me/downloads/) | Official Ubuntu flavour with LXQt, aimed at older hardware. | `lubuntu` |
| [Ubuntu MATE](https://ubuntu-mate.org/download/) | Official Ubuntu flavour with the traditional MATE desktop. | `ubuntu-mate` |
| [Ubuntu Budgie](https://ubuntubudgie.org/downloads/) | Official Ubuntu flavour with the modern Budgie desktop. | `ubuntu-budgie` |
| [Ubuntu Unity](https://ubuntuunity.org/download/) | Official Ubuntu flavour keeping the classic Unity desktop. | `ubuntu-unity` |
| [Ubuntu Cinnamon](https://ubuntucinnamon.org/download/) | Official Ubuntu flavour with the Cinnamon desktop. | `ubuntu-cinnamon` |
| [Edubuntu](https://edubuntu.org/download) | Official Ubuntu flavour packed with education software. | `edubuntu` |
| [UbuntuDDE](https://ubuntudde.com/download/) | Ubuntu remix with the Deepin desktop. | `ubuntudde` |
| [Wubuntu](https://wubuntu.org/download/) | Ubuntu-based distro styled to look like Windows. | `wubuntu` |
| [Ubuntu Touch](https://devices.ubuntu-touch.io/) | Community mobile Ubuntu for phones and tablets. | `ubuntu-touch` |
| [Vanilla OS](https://vanillaos.org/) | Immutable, Debian-based GNOME desktop. | `vanilla-os` |
| [Zorin OS](https://zorin.com/os/download/) | Polished Ubuntu-based desktop for Windows and macOS switchers. | `zorin` |
| [OpenMediaVault](https://www.openmediavault.org/download.html) | Debian-based network-attached storage (NAS) system. | `openmediavault` |
| [Whonix](https://www.whonix.org/wiki/Download) | Tor-isolated desktop delivered as a pair of virtual machines. | `whonix` |

### Fedora-based (8 · x86-64)

| Name | Description | id |
|---|---|---|
| [Fedora](https://fedoraproject.org/workstation/download) | Cutting-edge community distro sponsored by Red Hat. | `fedora` |
| [Fedora Kinoite](https://fedoraproject.org/atomic-desktops/kinoite/) | Immutable Fedora with KDE Plasma. | `fedora-kinoite` |
| [Fedora Silverblue](https://fedoraproject.org/atomic-desktops/silverblue/) | Immutable Fedora with GNOME. | `fedora-silverblue` |
| [AlmaLinux](https://almalinux.org/get-almalinux/) | Community, RHEL-compatible enterprise distribution. | `almalinux` |
| [Rocky Linux](https://rockylinux.org/download) | RHEL-compatible enterprise distribution, community-governed by the RESF. | `rocky` |
| [CentOS Stream](https://www.centos.org/download/) | Upstream development branch for the next RHEL minor release. | `centos-stream` |
| [Bazzite](https://bazzite.gg/) | Fedora Atomic-based gaming OS from Universal Blue. | `bazzite` |
| [Qubes OS](https://www.qubes-os.org/downloads/) | Security through isolation using Xen virtual machines. | `qubes` |

### BSD-based (4 · x86-64)

| Name | Description | id |
|---|---|---|
| [FreeBSD](https://www.freebsd.org/where/) | Performance-focused Unix-like OS for servers and desktops (not Linux). | `freebsd` |
| [OpenBSD](https://www.openbsd.org/faq/faq4.html#Download) | Security-focused, code-audited Unix-like OS (not Linux). | `openbsd` |
| [NetBSD](https://www.netbsd.org/releases/) | Highly portable Unix-like OS that runs on many platforms (not Linux). | `netbsd` |
| [OPNsense](https://opnsense.org/download/) | FreeBSD-based firewall and router platform (not Linux). | `opnsense` |

### Other (14 · x86-64)

| Name | Description | id |
|---|---|---|
| [Alpine Linux](https://www.alpinelinux.org/downloads/) | Small, security-oriented distro built on musl and BusyBox. | `alpine` |
| [Haiku](https://www.haiku-os.org/) | Open-source successor to BeOS (not Linux). | `haiku` |
| [Linux From Scratch](https://www.linuxfromscratch.org/index.html) | Step-by-step book for building Linux from source. | `lfs` |
| [NixOS](https://nixos.org/download/) | Declarative, reproducible system built on the Nix package manager. | `nixos` |
| [openSUSE](https://www.opensuse.org/) | Tumbleweed (rolling) and Leap (stable) from SUSE's community. | `opensuse` |
| [MINIX 3](https://www.minix3.org/) | Microkernel Unix-like OS for reliability research (not Linux). | `minix3` |
| [Redox OS](https://www.redox-os.org/) | Unix-like microkernel OS written in Rust (not Linux). | `redox` |
| [Slackware](http://www.slackware.com/getslack/) | The oldest surviving Linux distribution; simple and Unix-like. | `slackware` |
| [Gentoo](https://www.gentoo.org/downloads/) | Source-based distro built and tuned with the Portage package manager. | `gentoo` |
| [Puppy Linux](https://puppylinux-woof-ce.github.io/) | Tiny distro that runs entirely from RAM on old or modest PCs. | `puppy` |
| [OpenIndiana](https://www.openindiana.org/downloads/) | Community continuation of OpenSolaris on the illumos kernel (not Linux). | `openindiana` |
| [ReactOS](https://reactos.org/download/) | Open-source OS aiming for Windows app and driver compatibility (not Linux). | `reactos` |
| [FreeDOS](https://www.freedos.org/download/) | Free DOS-compatible OS for legacy software, games and BIOS updates. | `freedos` |
| [ChromeOS Flex](https://chromeenterprise.google/os/chromeosflex/) | Google's ChromeOS for ordinary PCs and Macs. | `chromeos-flex` |

### Raspberry Pi (16 · arm64)

| Name | Description | id |
|---|---|---|
| [Raspberry Pi OS](https://www.raspberrypi.com/software/) | Official Debian-based OS for Raspberry Pi. | `rpi-os` |
| [Pi-Apps](https://pi-apps.io/) | App store for Raspberry Pi OS. *(add-on for Raspberry Pi OS)* | `pi-apps` |
| [PiKISS](https://github.com/jmcerrejon/PiKISS) | Scripts that simplify installing software on a Pi. *(add-on for Raspberry Pi OS)* | `pikiss` |
| [DietPi](https://dietpi.com/#download) | Lightweight, optimized Debian for single-board computers. | `dietpi` |
| [Home Assistant OS](https://www.home-assistant.io/installation/) | Home automation appliance OS for Pi and PC. | `home-assistant` |
| [LibreELEC](https://libreelec.tv/downloads/) | Just-enough OS for the Kodi media centre. | `libreelec` |
| [Batocera](https://batocera.org/download) | Plug-and-play retro gaming OS for Pi and PC. | `batocera` |
| [FydeOS](https://fydeos.io/download/sbc/) | ChromiumOS-based OS with Android app support. | `fydeos` |
| [Lakka](https://www.lakka.tv/get/) | Turns a Pi into a retro console with RetroArch. | `lakka` |
| [Max2Play](https://www.max2play.com/en/) | Pi image for audio streaming and media playback. | `max2play` |
| [motionEyeOS](https://github.com/motioneye-project/motioneyeos) | Video surveillance OS for Pi cameras (archived). | `motioneyeos` |
| [OctoPi (OctoPrint)](https://octoprint.org/download/) | Pi image that runs OctoPrint to control 3D printers. | `octopi` |
| [Recalbox](https://www.recalbox.com/download/stable/rpi/) | Retro-gaming OS with a console-style interface. | `recalbox` |
| [RetroPie](https://retropie.org.uk/) | Retro-gaming setup built on EmulationStation and RetroArch. | `retropie` |
| [Ubuntu for Raspberry Pi](https://ubuntu.com/download/raspberry-pi) | Ubuntu Desktop and Server images for Raspberry Pi. | `ubuntu-rpi` |
| [Volumio](https://volumio.com/en/get-started/) | Audiophile music player OS. | `volumio` |

### Tools (7 · x86-64)

| Name | Description | id |
|---|---|---|
| [SystemRescue](https://www.system-rescue.org/Download/) | Live rescue system for repairing disks and systems. | `systemrescue` |
| [Clonezilla](https://clonezilla.org/downloads.php) | Disk imaging and cloning live system. | `clonezilla` |
| [Memtest86+](https://memtest.org/) | Bootable memory (RAM) tester. | `memtest86plus` |
| [GParted Live](https://gparted.org/download.php) | Live system for resizing and managing disk partitions. | `gparted` |
| [Rescuezilla](https://rescuezilla.com/download) | Point-and-click disk imaging and recovery (Clonezilla-compatible). | `rescuezilla` |
| [Rufus](https://rufus.ie/en/#download) | Windows utility for creating bootable USB drives. | `rufus` |
| [Ventoy](https://www.ventoy.net/en/download.html) | Boot many ISO files from one USB drive. | `ventoy` |
<!-- catalog:end -->

## Adding or fixing a distro

1. Write a function in `sources.py` that returns a `Result(version, released, [Download(label, url, arch)])`.
   Use the helpers `latest_dir`, `dir_files`, `gh_release`, `sf_files`, `imager_pick` and `page_scan`, and chain fallbacks with `first_of(...)`.
2. Register it in `SOURCES` and give it a one-line entry in `DESCRIPTIONS`.
3. Run `python backend/fetch_distros.py --catalog` to update the catalogue in this README.
4. Run `python backend/fetch_distros.py <id>` to try it.

Sites change their layouts, so expect a handler to need a tweak now and then.
The error text on the card says which URL failed.

## Tests

```bash
python -m unittest discover -s tests -v
```

The tests run the handlers offline against fixture responses (directory
listings, feeds, API JSON), and check that every source fails cleanly with no network.

## Layout

```
index.html  manifest.json  sw.js  README.md  APP.md
css/app.css
js/app.js  js/data.js  js/render.js  js/util.js
icons/
data/distros.json            ← written by the backend
backend/server.py            ← dashboard + /api
backend/fetch_distros.py     ← CLI
backend/distrodeck/          ← net.py (HTTP/parsers), model.py, sources.py, runner.py,
                                checksums.py, fixtures.py
tests/test_backend.py  tests/test_features.py  tests/test_recorded.py
tests/fixtures/              ← recorded responses (--record)
.github/workflows/check-distros.yml
```

## License

[Apache License 2.0](LICENSE). Distribution names and logos belong to their
respective projects. DistroDeck only links to their official downloads.

Source: <https://github.com/psiborg/DistroDeck>
