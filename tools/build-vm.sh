#!/bin/bash
# Build host for the shared image: a Debian 13 arm64 VM under qemu (hvf on Apple silicon, kvm on Linux arm64, tcg elsewhere:
# slow). Needs only qemu-system-aarch64, qemu-img, curl, python3, ssh, rsync on the host; no Docker, no root.
#   tools/build-vm.sh up                 create (first time) and boot the builder, wait for ssh
#   tools/build-vm.sh run CMD...         run a command in the builder (cwd /work/repo)
#   tools/build-vm.sh sync               rsync this repo (and PRIVATE_SRC, see below) into /work/repo in the builder
#   tools/build-vm.sh push LOCAL REMOTE   copy a local dir (trailing slash: its contents) into the builder
#   tools/build-vm.sh pull REMOTE LOCAL  copy a file or dir out of the builder
#   tools/build-vm.sh image ARCH         sync + run image/build-all.sh in the builder; artifacts land in $OUT
#   tools/build-vm.sh down | destroy     power off | power off and delete the builder disk (keeps the downloaded base image)
# Env: AZAHAR_OUT (dir with azahar + runtime-packages.txt, arm64), MELONDS_OUT (dir with melonDS + runtime-packages.txt, melonds/build.sh), APP_CIA (eternalos-settings.cia; its eternalos-settings.manifest.json must sit beside it), EWDB_OUT (dir with ewdbd-arm64, third_party/ewdb/build.sh), APPLETS_OUT (dir with eternalos-settings-{ds,dsi}.nds), PRIMED_OUT (dir holding a primed azahar-emu user dir, test disks only), FWD_OUT (dir with forwarder.tpl, forwarder/build.sh), FIRSTBOOT_BIN (firstboot/build.sh's eternalos-firstboot.stripped), PRIVATE_SRC (dir with fixes/ america/ game/, test only), WORK (default ~/.cache/eternalos-build-vm: base image, builder disk, ssh key), OUT (default $WORK/out), CPUS, MEM, DISK.
# The builder keeps big temporary trees on a tmpfs (/work/tmp, MEM-backed), so its disk stays small (about 2 GB real).
set -euo pipefail
HERE=$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)
WORK=${WORK:-$HOME/.cache/eternalos-build-vm}; OUT=${OUT:-$WORK/out}
CPUS=${CPUS:-6}; MEM=${MEM:-9G}; DISK=${DISK:-8G}; PORT=${SSH_PORT:-2222}; SEED_PORT=${SEED_PORT:-8765}   # SEED_PORT: another session's VM may already serve its own seed (and key) on 8765
BASE_URL=${BASE_URL:-https://cloud.debian.org/images/cloud/trixie/latest/debian-13-genericcloud-arm64.qcow2}
BASE=$WORK/base-arm64.qcow2; DISKF=$WORK/builder.qcow2; KEY=$WORK/id_ed25519
SSH=(ssh -i "$KEY" -p "$PORT" -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR -o ConnectTimeout=5 build@127.0.0.1)
mkdir -p "$WORK" "$OUT"

firmware() { # edk2 aarch64 UEFI code + a private writable vars file (both 64 MiB for qemu's virt pflash)
  for d in /opt/homebrew/share/qemu /usr/local/share/qemu /usr/share/qemu /usr/share/AAVMF; do
    for c in edk2-aarch64-code.fd AAVMF_CODE.fd; do [ -f "$d/$c" ] && CODE=$d/$c; done
    for v in edk2-arm-vars.fd AAVMF_VARS.fd; do [ -f "$d/$v" ] && VARS_SRC=$d/$v; done
  done
  [ -n "${CODE:-}" ] && [ -n "${VARS_SRC:-}" ] || { echo "no edk2 aarch64 firmware found"; exit 1; }
  [ -f "$WORK/vars.fd" ] || cp "$VARS_SRC" "$WORK/vars.fd"
}
accel() { case "$(uname -s)" in Darwin) echo hvf;; Linux) [ "$(uname -m)" = aarch64 ] && [ -w /dev/kvm ] && echo kvm || echo tcg;; *) echo tcg;; esac; }

up() {
  if "${SSH[@]}" true 2>/dev/null; then echo "builder already up"; return; fi
  [ -f "$BASE" ] || curl -fsSL -o "$BASE.part" "$BASE_URL" && { [ -f "$BASE" ] || mv "$BASE.part" "$BASE"; }
  [ -f "$KEY" ] || ssh-keygen -q -t ed25519 -N '' -f "$KEY"
  local fresh=0
  if [ ! -f "$DISKF" ]; then qemu-img create -q -f qcow2 -b "$BASE" -F qcow2 "$DISKF" "$DISK"; fresh=1; fi
  firmware
  # cloud-init NoCloud seed over HTTP from the host (qemu user-net gateway 10.0.2.2): no ISO tools needed
  local seed=$WORK/seed; mkdir -p "$seed"
  cat > "$seed/meta-data" <<M
instance-id: eternalos-builder-1
local-hostname: eternalos-builder
M
  cat > "$seed/user-data" <<U
#cloud-config
users:
  - name: build
    sudo: ALL=(ALL) NOPASSWD:ALL
    shell: /bin/bash
    ssh_authorized_keys: ["$(cat "$KEY.pub")"]
package_update: true
packages: [mmdebstrap, squashfs-tools, rsync, dosfstools, e2fsprogs, fdisk, gdisk, mtools, python3, python3-cryptography,
  busybox-static, kmod, qemu-utils, u-boot-tools, mtools, grub-efi-arm64-bin, grub-common, xz-utils, zstd, cpio, binutils, ca-certificates, curl, jq, exfatprogs,
  gcc, libc6-dev, pkg-config, libdrm-dev, libwlroots-0.18-dev, libwayland-dev, libwayland-bin, wayland-protocols, python3-pil]   # the last row builds stage/splash (image/build-system.sh)
runcmd:
  - mkdir -p /work/tmp /work/repo /work/out
  - mount -t tmpfs -o size=6g tmpfs /work/tmp
  - chown -R build:build /work
  - touch /var/lib/eternalos-ready
U
  python3 -m http.server "$SEED_PORT" --bind 127.0.0.1 -d "$seed" >/dev/null 2>&1 & local hp=$!
  trap 'kill $hp 2>/dev/null || true' RETURN
  qemu-system-aarch64 -machine virt,gic-version=3 -accel "$(accel)" -cpu host -smp "$CPUS" -m "$MEM" -name eternalos-builder \
    -drive if=pflash,format=raw,readonly=on,file="$CODE" -drive if=pflash,format=raw,file="$WORK/vars.fd" \
    -drive file="$DISKF",if=virtio,format=qcow2,discard=unmap \
    -netdev user,id=n0,hostfwd=tcp:127.0.0.1:$PORT-:22 -device virtio-net-pci,netdev=n0 \
    -smbios "type=1,serial=ds=nocloud;s=http://10.0.2.2:$SEED_PORT/" \
    -display none -serial file:"$WORK/builder-serial.log" -daemonize -pidfile "$WORK/qemu.pid"
  echo -n "waiting for ssh "; for _ in $(seq 1 120); do "${SSH[@]}" true 2>/dev/null && break; echo -n .; sleep 3; done; echo
  "${SSH[@]}" 'while [ ! -e /var/lib/eternalos-ready ]; do sleep 2; done; mountpoint -q /work/tmp || sudo mount -t tmpfs -o size=6g tmpfs /work/tmp; sudo chown build:build /work/tmp'
  echo "builder up ($([ $fresh = 1 ] && echo fresh || echo reused))"
}
run() { "${SSH[@]}" "cd /work/repo 2>/dev/null; $*"; }
sync() {
  "${SSH[@]}" "mkdir -p /work/azahar-arm64 /work/private /work/repo" && rsync -a --delete -e "ssh -i $KEY -p $PORT -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR" \
    --exclude .git --exclude 'rust/target' --exclude build --exclude /out "$HERE/" build@127.0.0.1:/work/repo/
  local rs=(rsync -a -e "ssh -i $KEY -p $PORT -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR")
  # Azahar built for the guest arch (azahar + runtime-packages.txt), see image/build-azahar.sh
  [ -n "${AZAHAR_OUT:-}" ] && "${rs[@]}" "$AZAHAR_OUT/azahar" "$AZAHAR_OUT/runtime-packages.txt" build@127.0.0.1:/work/azahar-arm64/ 2>/dev/null || true
  # DS/DSi modes (melonDS + its runtime package list), the settings app CIA, the adb daemon: inputs of image/build-system.sh
  [ -n "${MELONDS_OUT:-}" ] && "${SSH[@]}" "mkdir -p /work/melonds-arm64" && "${rs[@]}" "$MELONDS_OUT/melonDS" "$MELONDS_OUT/runtime-packages.txt" build@127.0.0.1:/work/melonds-arm64/
  [ -n "${RETROARCH_OUT:-}" ] && "${SSH[@]}" "mkdir -p /work/retroarch-arm64" && "${rs[@]}" --delete "$RETROARCH_OUT/" build@127.0.0.1:/work/retroarch-arm64/   # retroarch/build.sh output (retroarch, cores/, runtime-packages.txt)
  [ -n "${APP_CIA:-}" ] && "${SSH[@]}" "mkdir -p /work/app" && "${rs[@]}" "$APP_CIA" build@127.0.0.1:/work/app/eternalos-settings.cia && "${rs[@]}" "${APP_CIA%.cia}.manifest.json" build@127.0.0.1:/work/app/eternalos-settings.manifest.json   # the build manifest sits beside the CIA (settings-app/3ds/build.sh); image/build-system.sh refuses a CIA without it
  [ -n "${EWDB_OUT:-}" ] && "${SSH[@]}" "mkdir -p /work/ewdb" && "${rs[@]}" "$EWDB_OUT/ewdbd-arm64" build@127.0.0.1:/work/ewdb/
  [ -n "${APPLETS_OUT:-}" ] && { a=("$APPLETS_OUT/eternalos-settings-ds.nds" "$APPLETS_OUT/eternalos-settings-dsi.nds"); for f in eternalos-games-ds.nds eternalos-games-dsi.nds; do [ ! -f "$APPLETS_OUT/$f" ] || a+=("$APPLETS_OUT/$f"); done; "${SSH[@]}" "mkdir -p /work/applets" && "${rs[@]}" "${a[@]}" build@127.0.0.1:/work/applets/; }   # settings-app/nds/build.sh output, plus gamescart/build.sh's Games carts when present (the mailbox gate only serves carts in the image's applet folder)
  [ -n "${PRIMED_OUT:-}" ] && "${SSH[@]}" "mkdir -p /work/primed" && "${rs[@]}" "$PRIMED_OUT/azahar-emu" build@127.0.0.1:/work/primed/   # TEST ONLY: a primed Azahar user dir (image/build-data.sh)
  [ -n "${FWD_OUT:-}" ] && "${SSH[@]}" "mkdir -p /work/forwarder" && "${rs[@]}" "$FWD_OUT/forwarder.tpl" build@127.0.0.1:/work/forwarder/   # forwarder/build.sh output (the DS forwarders' template, docs/forwarders.md)
  [ -n "${FIRSTBOOT_BIN:-}" ] && "${SSH[@]}" "mkdir -p /work/firstboot" && "${rs[@]}" "$FIRSTBOOT_BIN" build@127.0.0.1:/work/firstboot/eternalos-firstboot   # firstboot/build.sh output (the stripped client)
  # TEST ONLY: the user's own files (fixes/ america/ game/) go to /work/private in the builder and from there into the test disk's data partition
  [ -n "${PRIVATE_SRC:-}" ] && "${rs[@]}" --exclude re "$PRIVATE_SRC/" build@127.0.0.1:/work/private/ || true
}
push() { "${SSH[@]}" "mkdir -p $2" && rsync -a --delete -e "ssh -i $KEY -p $PORT -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR" "$1" "build@127.0.0.1:$2"; }
pull() { rsync -a -e "ssh -i $KEY -p $PORT -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR" "build@127.0.0.1:$1" "$2"; }
down() { "${SSH[@]}" 'sudo poweroff' 2>/dev/null || true; [ -f "$WORK/qemu.pid" ] && for _ in $(seq 1 40); do kill -0 "$(cat "$WORK/qemu.pid")" 2>/dev/null || break; sleep 0.5; done; }
case "${1:-}" in
  up) up;;
  run) shift; run "$@";;
  sync) sync;;
  pull) pull "$2" "$3";;
  push) push "$2" "$3";;
  image) up; sync; run "ARCH=${2:-arm64} image/build-all.sh"; pull "/work/out/" "$OUT/";;
  down) down;;
  destroy) down; rm -f "$DISKF" "$WORK/vars.fd"; echo "builder disk deleted";;
  *) sed -n 2,12p "$0"; exit 2;;
esac
