#!/bin/bash
# The shared read-only system image: Debian 13 + sway/cage + Azahar + overlay -> $OUT/system-$ARCH.img (squashfs, zstd); DEV_TOOLS=1 adds image/packages-dev.txt (perf) and writes system-$ARCH-dev.img instead.
# No kernel, boot loader or firmware in it (per-device boot pieces carry those; see docs/image.md).
# Runs as a normal user with sudo on any Debian/Ubuntu host (the builder VM from tools/build-vm.sh); needs mmdebstrap, squashfs-tools.
#   ARCH=arm64|amd64  AZAHAR_DIR=<dir with 'azahar' (arch-matching ELF) and runtime-packages.txt>  [MELONDS_DIR=<dir with melonDS + runtime-packages.txt>] [APPLETS_DIR=<dir with the DS/DSi settings applets>] [TWILIGHT_DIR=<dir from image/fetch-twilight.sh: the TWiLight Menu++ home>] [HBMENU_DIR=<dir with boot.3dsx + VERSION>] [APP_DIR=<dir with eternalos-settings.cia + .manifest.json>] [OVERLAY=stage/overlay] FIRSTBOOT_BIN=<firstboot/build.sh output, required; ALLOW_NO_FIRSTBOOT=1 for a dev image without it> [OUT] [T]
set -euo pipefail
HERE=$(cd "$(dirname "$0")/.." && pwd)
ARCH=${ARCH:-arm64}; IMG=system-$ARCH${DEV_TOOLS:+-dev}   # DEV_TOOLS=1: a dev image with perf (image/packages-dev.txt, docs/performance.md D9), written under another name so nothing that picks up system-$ARCH.img can ship it
OUT=${OUT:-/work/out}; T=${T:-/work/tmp}; OVERLAY=${OVERLAY:-$HERE/stage/overlay}
: "${APPLETS_DIR:=$([ -f /work/applets/eternalos-settings-ds.nds ] && echo /work/applets)}"   # optional: dir with eternalos-settings-{ds,dsi}.nds (settings-app/nds/build.sh output) and, optionally, eternalos-games-{ds,dsi}.nds (gamescart/build.sh output: DS mode's Games cart); installed read-only in /usr/share/eternalos/applets
: "${HBMENU_DIR:=}"   # optional: dir with upstream's release boot.3dsx (unmodified, verified by tests/homebrew/verify-hbmenu.sh) and a VERSION file (tag, e.g. v2.4.4); installed read-only in /usr/share/eternalos/system/hbmenu, the factory copy of the 3DS apps home (the card copy and the signed-manifest updates shadow it)
: "${MELONDS_DIR:=$([ -x /work/melonds-$ARCH/melonDS ] && echo /work/melonds-$ARCH)}"   # optional: dir with melonDS + runtime-packages.txt (melonds/build.sh output); without it the image has the mode scripts but no DS/DSi emulator
: "${PPSSPP_DIR:=$([ -x /work/ppsspp-$ARCH/PPSSPPSDL ] && echo /work/ppsspp-$ARCH)}"   # optional, and only used for a device that offers the PSP home (the gate lines that stage modes/ empty it otherwise): ppsspp/build.sh output (PPSSPPSDL, PPSSPPHeadless, assets/, runtime-packages.txt)
: "${DSPERATE_DIR:=$([ -x /work/dsperate-$ARCH/dsperate ] && echo /work/dsperate-$ARCH)}"   # optional, and only used for a device that lists `dsperate-dsi` (the RG DS; the gate line empties it otherwise): dsperate/build.sh output (dsperate, runtime-packages.txt)
: "${OTHER_DIR:=$([ -x /work/other-$ARCH/bin/Other ] && echo /work/other-$ARCH)}"   # optional, and only used for a device that offers the Other home (x86-64 only, dropped for ARCH=arm64): other/container-build.sh output (dist/: bin/Other, share/Other/, runtime-packages.txt); the gate lines that stage modes/ empty it otherwise
: "${MUPEN64PLUS_DIR:=$([ -x /work/mupen64plus-$ARCH/mupen64plus ] && echo /work/mupen64plus-$ARCH)}"   # optional: mupen64plus/build.sh output (N64; mupen64plus, lib/, plugins/, data/, runtime-packages.txt)
: "${RETROARCH_DIR:=$([ -x /work/retroarch-$ARCH/retroarch ] && echo /work/retroarch-$ARCH)}"   # optional: retroarch/build.sh output (retroarch, cores/, runtime-packages.txt); without it the image has no classic console games
: "${TWILIGHT_DIR:=$([ -f /work/twilight/BOOT.NDS ] && echo /work/twilight)}"   # optional: dir from image/fetch-twilight.sh (unmodified TWiLight Menu++ release); without it the TWiLight home shows as "needs files"
: "${AZAHAR_DIR:?AZAHAR_DIR: dir with azahar + runtime-packages.txt (build it with image/build-azahar.sh)}"
mkdir -p "$OUT" "$T"
# Our own programs, staged as one tree and synced in below: sysbridge, OTA engine, USB bridge, test helpers, the adb daemon (EWDB_BIN, optional,
# default /work/ewdb/ewdbd-$ARCH), the eternalos-mode and sleep-hook links (modes/ and melonDS themselves are installed by the hook further down).
# The EternalOS settings app CIA (APP_DIR: eternalos-settings.cia + eternalos-settings.manifest.json from settings-app/3ds/build.sh) rides in the image as
# /usr/share/eternalos/applets/3ds/{eternalos-settings.cia,manifest.json}; eternalos-applets.service installs it into the data partition on first boot and again
# whenever a later system image ships a different build (docs/image.md "Applets"). `tools/release check --manifest` accepts it by provenance only.
# No manifest, no CIA: the image then has no settings app and the check below refuses any stray .cia.
APP_DIR=${APP_DIR:-$([ -f /work/app/eternalos-settings.manifest.json ] && echo /work/app || true)}
# The forwarder template (FWD_DIR: forwarder.tpl from forwarder/build.sh; an NCCH by content, named .tpl so the release guard's *.cxi rule needs no exception) rides as
# /usr/share/eternalos/forwarder/forwarder.tpl: games/forwarder.py patches a copy per DS/DSi/.3dsx game. No template, no forwarder tiles (the games sync works without).
FWD_DIR=${FWD_DIR:-$([ -f /work/forwarder/forwarder.tpl ] && echo /work/forwarder || true)}
# Boot splash (stage/splash): the program, its LD_PRELOAD hand-over library and the default splash.conf + images (qemu's two heads; a device layer carries its own).
# Built here, not in a container: needs gcc, libdrm-dev, libwlroots-0.18-dev, python3-pil on the builder (tools/build-vm.sh installs them).
FIRSTBOOT_BIN=${FIRSTBOOT_BIN:-$([ -f /work/firstboot/eternalos-firstboot ] && echo /work/firstboot/eternalos-firstboot || true)}
# The first-start client is not optional: without it the 3DS files Connect copied are never installed and `.firstboot-installed` is never written (docs/firstboot.md;
# fulltest.14 shipped without it). Refuse; ALLOW_NO_FIRSTBOOT=1 is the explicit dev flag (a test disk that never runs first start).
[ -n "${ALLOW_NO_FIRSTBOOT:-}" ] || [ -f "${FIRSTBOOT_BIN:-}" ] || { echo "build-system: no first-start client (eternalos-firstboot: FIRSTBOOT_BIN='${FIRSTBOOT_BIN:-}', default /work/firstboot/eternalos-firstboot); build it with firstboot/build.sh, or set ALLOW_NO_FIRSTBOOT=1 for a dev image" >&2; exit 1; }
[ -f "${FIRSTBOOT_BIN:-}" ] || FIRSTBOOT_BIN=
EWDB_BIN=${EWDB_BIN:-/work/ewdb/ewdbd-$ARCH}
X=$T/extra; [ -d "$X" ] && sudo find "${X:?}" -mindepth 1 -delete; mkdir -p "$X/opt/eternalos" "$X/opt/eternalos/tests" "$X/usr/local/bin" "$X/usr/lib/systemd/system-sleep"
cp_tree() { mkdir -p "$2"; tar -C "$1" --exclude __pycache__ --exclude tests --exclude '._*' --exclude .DS_Store -cf - . | tar -C "$2" -xf -; }
for d in sysbridge ota usbbridge games saves themes music; do cp_tree "$HERE/$d" "$X/opt/eternalos/$d"; done
# modes/ as installed under /opt/eternalos/modes (the hook below copies $MS). The device decides which homes the image offers: devices/$IMAGE_DEVICE/device.json
# `capabilities` lists them (`psp-home`, `other-home`; the RG DS lists `psp-home` only, the Other home is too slow there, and a device file that is missing offers none). tools/home_gate.py
# takes every home the device does not offer, its origin and its emulator section out of the staged modes.json, and prints on one line the emulator sections that stay; PPSSPP and
# Other are installed only for those (tests/unit/test_homes_gate.py); DSperate (the DSi home's second backend, docs/dsperate-home.md) is a section gated on its own capability, `dsperate-dsi`.
MS=$T/modes-stage; [ -d "$MS" ] && find "${MS:?}" -mindepth 1 -delete; mkdir -p "$MS"; cp -R "$HERE/modes/." "$MS/"
IMAGE_DEVICE=${IMAGE_DEVICE:-rgds}
GATED=$(python3 "$HERE/tools/home_gate.py" "$MS/modes.json" "$HERE/devices/$IMAGE_DEVICE/device.json")
case " $GATED " in *" ppsspp "*) ;; *) PPSSPP_DIR=;; esac; case " $GATED " in *" other "*) ;; *) OTHER_DIR=;; esac; [ "$ARCH" = amd64 ] || OTHER_DIR=; case " $GATED " in *" dsperate "*) ;; *) DSPERATE_DIR=;; esac
# System keys, every device: each key profile where buttons.service reads it (--devices /opt/eternalos/devices), and logind leaves the power key to
# that daemon (its default HandlePowerKey=poweroff shut the RG DS down on a short press instead of sleeping).
for f in "$HERE"/devices/*/buttons.toml; do install -Dm644 "$f" "$X/opt/eternalos/devices/$(basename "$(dirname "$f")")/buttons.toml"; done
mkdir -p "$X/etc/systemd/logind.conf.d"; printf '[Login]\nHandlePowerKey=ignore\nHandlePowerKeyLongPress=ignore\nInhibitDelayMaxSec=5\n' > "$X/etc/systemd/logind.conf.d/eternalos.conf"
mkdir -p "$X/opt/eternalos/settings-app" && cp "$HERE/settings-app/titles.conf" "$X/opt/eternalos/settings-app/"   # ota/applets.py reads the title-id range from here
SPL=$T/splash-out; [ -d "$SPL" ] && sudo find "${SPL:?}" -mindepth 1 -delete; mkdir -p "$SPL"
if [ -n "${SPLASH_IN_DOCKER:-}" ]; then   # the builder is not Debian trixie (a GitHub Ubuntu runner has no libwlroots-0.18-dev): same script in stage/splash/Dockerfile's trixie image
  docker build -q -t eternalos-splash-build -f "$HERE/stage/splash/Dockerfile" "$HERE/stage/splash" >/dev/null
  docker run --rm -v "$HERE:/repo:ro" -v "$SPL:/out" eternalos-splash-build /repo/stage/splash/build.sh "/repo/devices/${SPLASH_DEVICE:-qemu}.screens.toml" /out >/dev/null
else "$HERE/stage/splash/build.sh" "$HERE/devices/${SPLASH_DEVICE:-qemu}.screens.toml" "$SPL" >/dev/null; fi
for f in usr/local/bin/eternalos-splash usr/local/bin/eternalos-transition usr/local/lib/eternalos-splash.so etc/eternalos/splash.conf usr/share/eternalos/splash-top.bin usr/share/eternalos/splash-bottom.bin; do install -Dm755 "$SPL/$f" "$X/$f"; done   # not screens.json/sway.conf: the device layer owns the screen map
chmod 644 "$X/etc/eternalos/splash.conf" "$X"/usr/share/eternalos/splash-*.bin "$X/usr/local/lib/eternalos-splash.so"
# bug-report endpoint: build config (ETERNALOS_REPORT_URL, ETERNALOS_REPORT_ANON_KEY; ETERNALOS_REPORT_REQUIRE=1 fails the build without them), never a file in the repo
python3 "$HERE/tools/gen-report-config.py" "$X/etc/eternalos/report.json" ${ETERNALOS_REPORT_REQUIRE:+--require}
mkdir -p "$X/opt/eternalos/tests"; cp "$HERE"/tests/guest/* "$X/opt/eternalos/tests/"; cp "$HERE/tests/guest/panelstat.py" "$HERE/tests/guest/swayfs.py" "$X/opt/eternalos/tests/"; chmod 755 "$X/opt/eternalos/sysbridge/sysbridge.py"
ln -s /opt/eternalos/modes/eternalos-mode "$X/usr/local/bin/eternalos-mode"; ln -s /opt/eternalos/modes/common/sleep-hook "$X/usr/lib/systemd/system-sleep/eternalos-modes"
[ -f "$EWDB_BIN" ] && { install -m755 "$EWDB_BIN" "$X/usr/local/bin/ewdbd"; for t in getprop logcat input screencap bugreportz; do ln -s ewdbd "$X/usr/local/bin/ewdb-$t"; done; }
# third-party licences (docs/licences.md): one table, the build stops when a shipped package or card download has no entry; the folder rides in the image
# at /usr/share/eternalos/licences and storage.sh copies it to the ETERNALOS volume as licences/
python3 "$HERE/tools/gen-licences" --out "$X/usr/share/eternalos/licences" --packages "$HERE/image/packages.txt" --packages "$AZAHAR_DIR/runtime-packages.txt" \
  ${MELONDS_DIR:+--packages "$MELONDS_DIR/runtime-packages.txt"} ${PPSSPP_DIR:+--packages "$PPSSPP_DIR/runtime-packages.txt"} ${OTHER_DIR:+--packages "$OTHER_DIR/runtime-packages.txt"} ${DSPERATE_DIR:+--packages "$DSPERATE_DIR/runtime-packages.txt"} ${RETROARCH_DIR:+--packages "$RETROARCH_DIR/runtime-packages.txt"} ${MUPEN64PLUS_DIR:+--packages "$MUPEN64PLUS_DIR/runtime-packages.txt"} --pins "$HERE/devices/rgds/card/pins.txt"
pk=$( (grep -v '^#' "$HERE/image/packages.txt"; [ -z "${DEV_TOOLS:-}" ] || grep -v '^#' "$HERE/image/packages-dev.txt"; cat "$AZAHAR_DIR/runtime-packages.txt"; [ -z "$MELONDS_DIR" ] || cat "$MELONDS_DIR/runtime-packages.txt"; [ -z "$PPSSPP_DIR" ] || cat "$PPSSPP_DIR/runtime-packages.txt"; [ -z "$OTHER_DIR" ] || cat "$OTHER_DIR/runtime-packages.txt"; [ -z "$DSPERATE_DIR" ] || cat "$DSPERATE_DIR/runtime-packages.txt"; [ -z "$RETROARCH_DIR" ] || cat "$RETROARCH_DIR/runtime-packages.txt"; [ -z "$MUPEN64PLUS_DIR" ] || cat "$MUPEN64PLUS_DIR/runtime-packages.txt") | tr ' ' '\n' | grep -v '^$' | sort -u | paste -sd, -)
# hooks run inside the new root; overlay order: the repo's stage/overlay, then the shared-image overlay (fstab), Azahar, customize.sh
# Debian comes from one snapshot.debian.org timestamp (image/debian-snapshot, also read by tools/source-release.py), so the GPL source bundle fetches the
# sources of exactly these binaries. The image's dpkg status is kept beside it ($OUT/system-$ARCH.img.dpkg-status = source-release.py --image-packages).
SNAPSHOT=${DEBIAN_SNAPSHOT:-$(grep -v '^#' "$HERE/image/debian-snapshot" | head -1 | tr -d '[:space:]')}
[[ "$SNAPSHOT" =~ ^[0-9]{8}T[0-9]{6}Z$ ]] || { echo "image/debian-snapshot is not a YYYYMMDDTHHMMSSZ timestamp: '$SNAPSHOT'" >&2; exit 1; }
sudo mmdebstrap --mode=root --aptopt='Acquire::Check-Valid-Until "false";' --variant=minbase --architectures="$ARCH" --components=main --include="$pk" \
  --dpkgopt='path-exclude=/usr/share/doc/*' --dpkgopt='path-include=/usr/share/doc/*/copyright' --dpkgopt='path-exclude=/usr/share/man/*' --dpkgopt='path-exclude=/usr/share/info/*' \
  --dpkgopt='path-exclude=/usr/share/locale/*' --dpkgopt='path-include=/usr/share/locale/locale.alias' \
  --customize-hook="sync-in '$OVERLAY' /" \
  --customize-hook="sync-in '$HERE/image/overlay' /" \
  --customize-hook="sync-in '$X' /" \
  --customize-hook="f=\"\$1/home/kiosk/.config/azahar-emu/qt-config.ini\"; grep -q '^layout_option=' \"\$f\" || cat '$HERE/image/qt-layout.ini' >> \"\$f\"" \
  --customize-hook="find \"\$1\" -xdev -exec chown -h 0:0 {} + 2>/dev/null; chmod 755 \"\$1\"" \
  --customize-hook="mkdir -p \"\$1/opt/azahar/usr/bin\" && cp '$AZAHAR_DIR/azahar' \"\$1/opt/azahar/usr/bin/azahar\" && chmod 755 \"\$1/opt/azahar/usr/bin/azahar\"" \
  --customize-hook="mkdir -p \"\$1/opt/eternalos/tools\" && cp '$HERE/tools/decrypt_cia.py' '$HERE/tools/install_cias.py' '$HERE/tools/install_app.py' '$HERE/tools/install_applets.py' '$HERE/tools/dsi_import.py' '$HERE/tools/home_layout.py' \"\$1/opt/eternalos/tools/\"; { [ -z '${FWD_DIR:-}' ] || { mkdir -p \"\$1/usr/share/eternalos/forwarder\" && install -m 644 '${FWD_DIR:-}/forwarder.tpl' \"\$1/usr/share/eternalos/forwarder/\"; }; } && { [ -z '${APP_DIR:-}' ] || { mkdir -p \"\$1/usr/share/eternalos/applets/3ds\" && install -m 644 '${APP_DIR:-}/eternalos-settings.cia' \"\$1/usr/share/eternalos/applets/3ds/\" && install -m 644 '${APP_DIR:-}/eternalos-settings.manifest.json' \"\$1/usr/share/eternalos/applets/3ds/manifest.json\"; }; } && if [ -n '${FIRSTBOOT_BIN:-}' ]; then cp '${FIRSTBOOT_BIN:-}' \"\$1/opt/azahar/usr/bin/eternalos-firstboot\" && chmod 755 \"\$1/opt/azahar/usr/bin/eternalos-firstboot\"; fi" \
  --customize-hook="mkdir -p \"\$1/opt/eternalos\" && cp -R '$MS' \"\$1/opt/eternalos/modes\" && find \"\$1/opt/eternalos\" -name __pycache__ -type d -prune -exec find {} -delete \\; ; { [ ! -f '$HERE/connect/index.html' ] || '$HERE/image/install-connect.sh' '$HERE/connect' \"\$1\"; }; { [ -z '$APPLETS_DIR' ] || { mkdir -p \"\$1/usr/share/eternalos/applets\" && install -m 644 '$APPLETS_DIR'/eternalos-settings-ds.nds '$APPLETS_DIR'/eternalos-settings-dsi.nds \"\$1/usr/share/eternalos/applets/\" && for g in '$APPLETS_DIR'/eternalos-games-ds.nds '$APPLETS_DIR'/eternalos-games-dsi.nds; do [ ! -f \"\$g\" ] || install -m 644 \"\$g\" \"\$1/usr/share/eternalos/applets/\"; done; }; }; { [ -z '$RETROARCH_DIR' ] || { mkdir -p \"\$1/opt/retroarch/cores\" \"\$1/opt/retroarch/shaders\" && install -m 755 '$RETROARCH_DIR/retroarch' \"\$1/opt/retroarch/retroarch\" && install -m 644 '$RETROARCH_DIR'/cores/*.so \"\$1/opt/retroarch/cores/\" && install -m 644 '$HERE'/retroarch/shaders/* \"\$1/opt/retroarch/shaders/\" && { [ ! -d '$RETROARCH_DIR/system' ] || cp -R '$RETROARCH_DIR/system' \"\$1/opt/retroarch/system\"; }; }; }; { [ -z '$MUPEN64PLUS_DIR' ] || { mkdir -p \"\$1/opt/mupen64plus\" && cp -R '$MUPEN64PLUS_DIR'/lib '$MUPEN64PLUS_DIR'/plugins '$MUPEN64PLUS_DIR'/data \"\$1/opt/mupen64plus/\" && install -m 755 '$MUPEN64PLUS_DIR/mupen64plus' \"\$1/opt/mupen64plus/mupen64plus\"; }; }; { [ -z '${DSPERATE_DIR:-}' ] || { mkdir -p \"\$1/opt/dsperate\" && install -m 755 '${DSPERATE_DIR:-}/dsperate' \"\$1/opt/dsperate/dsperate\"; }; }; { [ -z '${PPSSPP_DIR:-}' ] || { mkdir -p \"\$1/opt/ppsspp\" && cp -R '${PPSSPP_DIR:-}'/. \"\$1/opt/ppsspp/\" && rm -f \"\$1/opt/ppsspp/runtime-packages.txt\" && chmod 755 \"\$1/opt/ppsspp/PPSSPPSDL\" \"\$1/opt/ppsspp/PPSSPPHeadless\"; }; }; { [ -z '${OTHER_DIR:-}' ] || { mkdir -p \"\$1/opt/other\" && cp -R '${OTHER_DIR:-}'/. \"\$1/opt/other/\" && rm -f \"\$1/opt/other/runtime-packages.txt\" && chmod 755 \"\$1/opt/other/bin/Other\"; }; }; { [ -z '$MELONDS_DIR' ] || { mkdir -p \"\$1/opt/melonds\" && install -m 755 '$MELONDS_DIR/melonDS' \"\$1/opt/melonds/melonDS\"; }; }; { [ -z '$HBMENU_DIR' ] || { mkdir -p \"\$1/usr/share/eternalos/system/hbmenu\" && install -m 644 '$HBMENU_DIR/boot.3dsx' \"\$1/usr/share/eternalos/system/hbmenu/boot.3dsx\" && { [ ! -f '$HBMENU_DIR/VERSION' ] || install -m 644 '$HBMENU_DIR/VERSION' \"\$1/usr/share/eternalos/system/hbmenu/VERSION\"; }; }; }; { [ -z '$TWILIGHT_DIR' ] || { mkdir -p \"\$1/usr/share/eternalos/twilight\" && cp -R '$TWILIGHT_DIR'/. \"\$1/usr/share/eternalos/twilight/\" && chmod -R go-w \"\$1/usr/share/eternalos/twilight\"; }; }" \
  --customize-hook="cp '$HERE/stage/customize.sh' \"\$1/customize.sh\" && chroot \"\$1\" /customize.sh && rm \"\$1/customize.sh\"" \
  --customize-hook="chroot \"\$1\" systemctl enable sysbridge.service buttons.service eternalos-rescue.service NetworkManager.service && chroot \"\$1\" systemctl mask ModemManager.service NetworkManager-wait-online.service hostapd.service" \
  --customize-hook="mkdir -p \"\$1/data\" \"\$1/storage\" \"\$1/usr/lib/modules\" \"\$1/usr/lib/firmware\" \"\$1/usr/lib/eternalos-gpu\" && chroot \"\$1\" chown -R 1000:1000 /home/kiosk && chroot \"\$1\" apt-get clean && find \"\$1/var/lib/apt/lists\" -mindepth 1 -delete && rm -f \"\$1/etc/machine-id\" && : > \"\$1/etc/machine-id\"" \
  --customize-hook="cp \"\$1/var/lib/dpkg/status\" '$OUT/$IMG.img.dpkg-status'" \
  trixie - "http://snapshot.debian.org/archive/debian/$SNAPSHOT/" 2>"$T/mmdebstrap.log" | \
  mksquashfs - "$OUT/$IMG.img" -tar -comp zstd -Xcompression-level 15 -b 256K -noappend -quiet -root-uid 0 -root-gid 0 -root-mode 755
python3 "$HERE/tools/release" check ${DEV_TOOLS:+--allow-dev-tools} ${APP_DIR:+--manifest "$APP_DIR/eternalos-settings.manifest.json"} "$OUT/$IMG.img" || { rm -f "$OUT/$IMG.img"; echo "image holds forbidden files (Nintendo data or keys): removed"; exit 1; }
[ -z "${APP_DIR:-}" ] || cp "$APP_DIR/eternalos-settings.manifest.json" "$OUT/$IMG.img.applets.json"   # the same-build manifest, beside the image: the card preflight and a release build check against it
ls -l "$OUT/$IMG.img"; sha256sum "$OUT/$IMG.img" | tee "$OUT/$IMG.img.sha256"
