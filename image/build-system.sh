#!/bin/bash
# The shared read-only system image: Debian 13 + sway/cage + Azahar + overlay -> $OUT/system-$ARCH.img (squashfs, zstd).
# No kernel, boot loader or firmware in it (per-device boot pieces carry those; see docs/image.md).
# Runs as a normal user with sudo on any Debian/Ubuntu host (the builder VM from tools/build-vm.sh); needs mmdebstrap, squashfs-tools.
#   ARCH=arm64|amd64  AZAHAR_DIR=<dir with 'azahar' (arch-matching ELF) and runtime-packages.txt>  [MELONDS_DIR=<dir with melonDS + runtime-packages.txt>] [APPLETS_DIR=<dir with the DS/DSi settings applets>] [OVERLAY=stage/overlay] [FIRSTBOOT_BIN=<firstboot/build.sh output>] [OUT] [T]
set -euo pipefail
HERE=$(cd "$(dirname "$0")/.." && pwd)
ARCH=${ARCH:-arm64}; OUT=${OUT:-/work/out}; T=${T:-/work/tmp}; OVERLAY=${OVERLAY:-$HERE/stage/overlay}
: "${APPLETS_DIR:=$([ -f /work/applets/eternalos-settings-ds.nds ] && echo /work/applets)}"   # optional: dir with eternalos-settings-{ds,dsi}.nds (settings-app/nds/build.sh output); installed read-only in /usr/share/eternalos/applets
: "${MELONDS_DIR:=$([ -x /work/melonds-$ARCH/melonDS ] && echo /work/melonds-$ARCH)}"   # optional: dir with melonDS + runtime-packages.txt (melonds/build.sh output); without it the image has the mode scripts but no DS/DSi emulator
: "${AZAHAR_DIR:?AZAHAR_DIR: dir with azahar + runtime-packages.txt (build it with image/build-azahar.sh)}"
mkdir -p "$OUT" "$T"
# Our own programs, staged as one tree and synced in below: sysbridge, OTA engine, USB bridge, test helpers, the adb daemon (EWDB_BIN, optional,
# default /work/ewdb/ewdbd-$ARCH), the eternalos-mode and sleep-hook links (modes/ and melonDS themselves are installed by the hook further down).
# The settings app CIA is NOT in this image: `tools/release check` forbids *.cia and an installed title's nand/sdmc paths, so it is installed from data
# (image/build-data.sh for the test disk; the installer/first-boot step for a device, not written yet).
FIRSTBOOT_BIN=${FIRSTBOOT_BIN:-$([ -f /work/firstboot/eternalos-firstboot ] && echo /work/firstboot/eternalos-firstboot)}
EWDB_BIN=${EWDB_BIN:-/work/ewdb/ewdbd-$ARCH}
X=$T/extra; [ -d "$X" ] && sudo find "${X:?}" -mindepth 1 -delete; mkdir -p "$X/opt/eternalos" "$X/opt/eternalos/tests" "$X/usr/local/bin" "$X/usr/lib/systemd/system-sleep"
cp_tree() { mkdir -p "$2"; tar -C "$1" --exclude __pycache__ --exclude tests -cf - . | tar -C "$2" -xf -; }
for d in sysbridge ota usbbridge; do cp_tree "$HERE/$d" "$X/opt/eternalos/$d"; done
mkdir -p "$X/opt/eternalos/tests"; cp "$HERE"/tests/guest/* "$X/opt/eternalos/tests/"; cp "$HERE/tests/guest/panelstat.py" "$HERE/tests/guest/swayfs.py" "$X/opt/eternalos/tests/"; chmod 755 "$X/opt/eternalos/sysbridge/sysbridge.py"
ln -s /opt/eternalos/modes/eternalos-mode "$X/usr/local/bin/eternalos-mode"; ln -s /opt/eternalos/modes/common/sleep-hook "$X/usr/lib/systemd/system-sleep/eternalos-modes"
[ -f "$EWDB_BIN" ] && { install -m755 "$EWDB_BIN" "$X/usr/local/bin/ewdbd"; for t in getprop logcat input screencap bugreportz; do ln -s ewdbd "$X/usr/local/bin/ewdb-$t"; done; }
pk=$( (grep -v '^#' "$HERE/image/packages.txt"; cat "$AZAHAR_DIR/runtime-packages.txt"; [ -z "$MELONDS_DIR" ] || cat "$MELONDS_DIR/runtime-packages.txt") | tr ' ' '\n' | grep -v '^$' | sort -u | paste -sd, -)
# hooks run inside the new root; overlay order: the repo's stage/overlay, then the shared-image overlay (fstab), Azahar, customize.sh
sudo mmdebstrap --mode=root --variant=minbase --architectures="$ARCH" --components=main --include="$pk" \
  --dpkgopt='path-exclude=/usr/share/doc/*' --dpkgopt='path-exclude=/usr/share/man/*' --dpkgopt='path-exclude=/usr/share/info/*' \
  --dpkgopt='path-exclude=/usr/share/locale/*' --dpkgopt='path-include=/usr/share/locale/locale.alias' \
  --customize-hook="sync-in '$OVERLAY' /" \
  --customize-hook="sync-in '$HERE/image/overlay' /" \
  --customize-hook="sync-in '$X' /" \
  --customize-hook="f=\"\$1/home/kiosk/.config/azahar-emu/qt-config.ini\"; grep -q '^layout_option=' \"\$f\" || cat '$HERE/image/qt-layout.ini' >> \"\$f\"" \
  --customize-hook="find \"\$1\" -xdev -exec chown -h 0:0 {} + 2>/dev/null; chmod 755 \"\$1\"" \
  --customize-hook="mkdir -p \"\$1/opt/azahar/usr/bin\" && cp '$AZAHAR_DIR/azahar' \"\$1/opt/azahar/usr/bin/azahar\" && chmod 755 \"\$1/opt/azahar/usr/bin/azahar\"" \
  --customize-hook="mkdir -p \"\$1/opt/eternalos/tools\" && cp '$HERE/tools/decrypt_cia.py' '$HERE/tools/install_cias.py' \"\$1/opt/eternalos/tools/\" && if [ -n '${FIRSTBOOT_BIN:-}' ]; then cp '${FIRSTBOOT_BIN:-}' \"\$1/opt/azahar/usr/bin/eternalos-firstboot\" && chmod 755 \"\$1/opt/azahar/usr/bin/eternalos-firstboot\"; fi" \
  --customize-hook="mkdir -p \"\$1/opt/eternalos\" && cp -R '$HERE/modes' \"\$1/opt/eternalos/modes\" && find \"\$1/opt/eternalos\" -name __pycache__ -type d -prune -exec find {} -delete \\; ; { [ -z '$APPLETS_DIR' ] || { mkdir -p \"\$1/usr/share/eternalos/applets\" && install -m 644 '$APPLETS_DIR'/eternalos-settings-ds.nds '$APPLETS_DIR'/eternalos-settings-dsi.nds \"\$1/usr/share/eternalos/applets/\"; }; }; { [ -z '$MELONDS_DIR' ] || { mkdir -p \"\$1/opt/melonds\" && install -m 755 '$MELONDS_DIR/melonDS' \"\$1/opt/melonds/melonDS\"; }; }" \
  --customize-hook="cp '$HERE/stage/customize.sh' \"\$1/customize.sh\" && chroot \"\$1\" /customize.sh && rm \"\$1/customize.sh\"" \
  --customize-hook="chroot \"\$1\" systemctl enable sysbridge.service NetworkManager.service && chroot \"\$1\" systemctl mask ModemManager.service NetworkManager-wait-online.service hostapd.service" \
  --customize-hook="mkdir -p \"\$1/data\" \"\$1/storage\" \"\$1/usr/lib/modules\" \"\$1/usr/lib/firmware\" \"\$1/usr/lib/eternalos-gpu\" && chroot \"\$1\" chown -R 1000:1000 /home/kiosk && chroot \"\$1\" apt-get clean && find \"\$1/var/lib/apt/lists\" -mindepth 1 -delete && rm -f \"\$1/etc/machine-id\" && : > \"\$1/etc/machine-id\"" \
  trixie - http://deb.debian.org/debian 2>"$T/mmdebstrap.log" | \
  mksquashfs - "$OUT/system-$ARCH.img" -tar -comp zstd -Xcompression-level 15 -b 256K -noappend -quiet -root-uid 0 -root-gid 0 -root-mode 755
python3 "$HERE/tools/release" check "$OUT/system-$ARCH.img" || { rm -f "$OUT/system-$ARCH.img"; echo "image holds forbidden files (Nintendo data or keys): removed"; exit 1; }
ls -l "$OUT/system-$ARCH.img"; sha256sum "$OUT/system-$ARCH.img" | tee "$OUT/system-$ARCH.img.sha256"
