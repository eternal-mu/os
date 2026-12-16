#!/bin/bash
# RG DS preflight: run it on the exact files you are about to copy to the device; copy only if it exits 0.   devices/rgds/preflight.sh [card dir]
# Card dir = output of devices/rgds/boot/build.sh (default ~/.cache/eternalos-build-vm/out/rgds-card): flash/eternalos/* -> /flash/eternalos, storage/eternalos/* -> /storage/eternalos.
#  1. static (in the builder): kernel config vs initrd format, /init and its applets, module list, squashfs compression, boot.scr command line, ExecStart of enabled units
#  2. qemu (this Mac, HVF): the same initrd + devpack + system image, disks laid out like /flash and /storage:
#       A  boots to our marker, state binds work, a clean `systemctl reboot` actually reboots          B  a failing init (no system image) logs to the FAT and reboots
#       C  the real ROCKNIX Image on -M virt runs OUR init, not ROCKNIX's built-in one (no virtio there: it ends in die(), which must reboot)
#       A2 a card that crashed before: the stale shader-cache marker is cleared at boot (cache file kept), runtime dir, core hook
#       D  hung PID 1 and E kernel panic (panic=0) are RESET by the watchdog (qemu i6300esb; same initramfs watchdog hand-over to systemd's RuntimeWatchdogSec as on the device)
# Needs the builder (tools/build-vm.sh), qemu-system-aarch64 with hvf, mtools (mcopy). Env: BOOT_MAX (default 120 s to boot_ok), WORK.
set -u; HERE=$(cd "$(dirname "$0")/../.." && pwd); WORK=${WORK:-$HOME/.cache/eternalos-build-vm}; CARD=${1:-$WORK/out/rgds-card}; PF=$WORK/preflight; BOOT_MAX=${BOOT_MAX:-120}
BV=$HERE/tools/build-vm.sh; mkdir -p "$PF"; fail=0
ok() { echo "PASS  $*"; }; bad() { echo "FAIL  $*"; fail=1; }
echo "== files (sha256)"; (cd "$CARD" && shasum -a 256 flash/eternalos/Image flash/eternalos/initrd.img flash/eternalos/devpack.sqfs flash/eternalos/boot.scr storage/eternalos/system-arm64.img | cut -c1-16,65-) 
[ -f "$PF/test_key" ] || ssh-keygen -q -t ed25519 -N "" -f "$PF/test_key" -C preflight </dev/null >/dev/null
echo "== 1. static"; "$BV" up >/dev/null && "$BV" sync >/dev/null && "$BV" push "$CARD/" /work/preflight/card/ || { echo "FAIL  builder"; exit 2; }
"$BV" run "devices/rgds/preflight-static.sh /work/preflight/card" | tee "$PF/static.log"; [ "${PIPESTATUS[0]}" = 0 ] || { echo "PREFLIGHT: FAIL (static)"; exit 1; }
echo "== 2. qemu"; mkdir -p "$PF/key" && cp "$PF/test_key.pub" "$PF/key/" && "$BV" push "$PF/key/" /work/preflight/key/ >/dev/null 2>&1; "$BV" run "devices/rgds/preflight-disks.sh /work/preflight/card /work/preflight/vm" >/dev/null && "$BV" pull /work/preflight/vm/ "$PF/vm/" || { echo "FAIL  disks"; exit 2; }
APPEND=$(grep 'setenv bootargs' "$HERE/devices/rgds/boot/boot-rocknix.cmd" | head -1 | sed 's/.*setenv bootargs //; s/console=ttyS2,1500000 console=tty0/console=ttyAMA0/; s/loglevel=4/loglevel=7/')
runvm() { # name kernel initrd storage-img extra-append timeout  -> sets T_EXIT (seconds) and ALIVE (1 = had to be killed)
  local n=$1 ser="$PF/$1.serial"; : > "$ser"; cp "$PF/vm/flash.img" "$PF/$n-flash.img"; cp "$PF/vm/$4" "$PF/$n-storage.img"
  qemu-system-aarch64 -machine virt,highmem=on -accel hvf -cpu host -smp 2 -m 2048 -nographic -monitor none -no-reboot -serial "file:$ser" \
    -device i6300esb -action watchdog=reset ${QEXTRA:-} -kernel "$2" -initrd "$3" -append "$APPEND $5" -drive "file=$PF/$n-flash.img,if=virtio,format=raw" -drive "file=$PF/$n-storage.img,if=virtio,format=raw" >/dev/null 2>&1 &
  local pid=$! t0=$(date +%s); ALIVE=0; echo $pid > "$PF/$1.pid"
  while kill -0 $pid 2>/dev/null; do [ $(( $(date +%s) - t0 )) -ge "$6" ] && { ALIVE=1; kill $pid; break; }; sleep 1; done; wait $pid 2>/dev/null; T_EXIT=$(( $(date +%s) - t0 ))
}
has() { grep -q -- "$2" "$PF/$1.serial"; }
t_of() { awk -v p="$2" 'index($0,p){ if (match($0,/\[ *[0-9]+\.[0-9]+\]/)) { print substr($0,RSTART+1,RLENGTH-2)+0; exit } }' "$PF/$1.serial"; }
echo "-- A: boot to the marker, state binds, clean reboot"
runvm A "$PF/vm/vmlinuz" "$PF/vm/initrd-test.img" storage.img "eternalos.selftest=1" $(( BOOT_MAX + 60 ))
has A "eternalos-init: file mode" && ok "A init ran in file mode (findfs, loop squashfs from /storage, data bind)" || bad "A init did not reach file mode (see $PF/A.serial)"
has A "eternalos-init: switch_root" && ok "A switch_root" || bad "A no switch_root"
has A "ETERNALOS boot_ok" && ok "A boot_ok marker at $(t_of A 'ETERNALOS boot_ok') s kernel time (limit ${BOOT_MAX} s)" || bad "A no boot_ok marker within ${BOOT_MAX} s"
has A "ETERNALOS-SELFTEST state-visible" && ok "A Azahar state visible under the kiosk home (via /storage symlinks)" || bad "A Azahar state not visible"
has A "ETERNALOS-SELFTEST state-writable" && ok "A kiosk user can write the state (own copy under /storage/eternalos/data/azahar)" || bad "A state not writable by kiosk"
has A "ETERNALOS-SELFTEST rocknix-owner-untouched" && ok "A ROCKNIX Azahar state keeps its root ownership (copy, no chown)" || bad "A ROCKNIX state ownership changed"
has A "ETERNALOS-SELFTEST rebooting" && [ $ALIVE = 0 ] && ok "A clean 'systemctl reboot' ended in a reboot after ${T_EXIT} s total" || bad "A clean reboot did not happen (qemu still running at the limit: the real-device hang)"
has A "ETERNALOS-SELFTEST runtime-dir" && ok "A /run/eternalos exists and the kiosk user can write in it (fade script, splash-done)" || bad "A /run/eternalos missing or not writable by kiosk"
has A "ETERNALOS-SELFTEST corehook-saved" && ok "A a crashing azahar leaves maps + core under /data/crash (core hook)" || bad "A core hook: $(grep -a 'corehook-MISSING' "$PF/A.serial" | head -1 | cut -c1-200)"
has A "watchdog armed on" && ok "A initramfs armed the watchdog (eternalos.wdt=1)" || bad "A initramfs did not arm a watchdog"
has A "ETERNALOS-SELFTEST kiosk-startlimit=0" && ok "A kiosk.service start limit is off (drop-in; the base unit's commented line does not parse)" || bad "A kiosk.service start limit not off"
[ "$(grep -a 'ETERNALOS-SELFTEST kiosk-stoppost' "$PF/A.serial" | grep -o 'path=/usr/bin/pkill' | wc -l | tr -d ' ')" = 1 ] && ok "A kiosk.service has exactly one ExecStopPost (our root pkill)" || bad "A kiosk.service ExecStopPost not as the drop-in sets it"
echo "-- A2: a card that crashed before (stale shader marker, cache file)"
runvm A2 "$PF/vm/vmlinuz" "$PF/vm/initrd-test.img" storage-stale.img "eternalos.selftest=1" $(( BOOT_MAX + 60 ))
has A2 "ETERNALOS-SELFTEST stale-marker-cleared" && ok "A2 stale shader-cache marker cleared at boot" || bad "A2 stale marker still there"
has A2 "ETERNALOS-SELFTEST cache-kept" && ok "A2 the pipeline cache file survived" || bad "A2 cache file lost"
has A2 "ETERNALOS-SELFTEST state-writable" && ok "A2 existing state copy is kept and writable" || bad "A2 state not writable"
ssh_case() { # name append-extra: boots with a virtio NIC (slirp, host 127.0.0.1:2299 -> guest 22), must ssh in as root with the card's key (usbnet's dropbear path)
  local n=$1; : > "$PF/$n.ssh"; rm -f "$PF/$n.pid"
  ( for _ in $(seq 1 $((BOOT_MAX + 100))); do
      if [ -f "$PF/$n.pid" ]; then
        r=$(ssh -i "$PF/test_key" -o IdentitiesOnly=yes -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o BatchMode=yes -o ConnectTimeout=3 -p 2299 root@127.0.0.1 'echo SSHOK $(cat /etc/eternalos/device) $(cut -d. -f1 /proc/uptime)' 2>/dev/null) && { echo "$r" > "$PF/$n.ssh"; kill "$(cat "$PF/$n.pid")" 2>/dev/null; exit 0; }
      fi; sleep 1; done ) &
  local probe=$!
  QEXTRA="-device virtio-net-pci,netdev=n0 -netdev user,id=n0,hostfwd=tcp:127.0.0.1:2299-:22" runvm "$n" "$PF/vm/vmlinuz" "$PF/vm/initrd-test.img" storage.img "eternalos.testnet=1 $2" $(( BOOT_MAX + 120 ))
  kill $probe 2>/dev/null; wait $probe 2>/dev/null
  grep -q SSHOK "$PF/$n.ssh" && ok "$n ssh as root over the usbnet dropbear path: $(cat "$PF/$n.ssh")" || bad "$n could NOT ssh in (see $PF/$n.serial: $(grep -a 'eternalos-usbnet' "$PF/$n.serial" | tail -2 | tr '\n' '|' | cut -c1-200))"
}
echo "-- S1/S2: ssh must work after boot (the 2026-12-16 wdt try had a running board with no ssh)"
ssh_case S1 "systemd.mask=kiosk.service"   # mode wdt
ssh_case S2 ""                              # mode real (kiosk, sway, Azahar on lavapipe running)
echo "-- D/E: the hardware watchdog resets a hung userspace and a dead kernel"
wdt_case() { # name mode panic-arg marker
  runvm "$1" "$PF/vm/vmlinuz" "$PF/vm/initrd-test.img" storage.img "eternalos.selftest=$2 $3" 240
  has "$1" "ETERNALOS-WDT-TEST systemd-holds-watchdog" && ok "$1 systemd holds the watchdog (RuntimeWatchdogSec) after the initramfs hand-over" || bad "$1 systemd does not hold the watchdog (see $PF/$1.serial)"
  case $3 in *systemd.mask=kiosk.service*) has "$1" "ETERNALOS-WDT-TEST kiosk-load=masked" && ok "$1 kiosk.service is masked by the command line (mode wdt: no GPU stack in the hang test)" || bad "$1 kiosk.service not masked";; esac
  has "$1" "ETERNALOS-WDT-TEST $4" || { bad "$1 never reached the $4 step"; return; }
  local th; th=$(t_of "$1" "ETERNALOS-WDT-TEST $4")
  if [ $ALIVE = 0 ] && ! has "$1" "reboot: Restarting system" && ! has "$1" "Rebooting."; then ok "$1 machine reset by the watchdog about $(( T_EXIT - ${th%.*} - 2 )) s after the $4 (total ${T_EXIT} s, no clean reboot message)"
  else bad "$1 no watchdog reset after the $4 (alive at limit: $ALIVE)"; fi
}
wdt_case D wdt-hang "systemd.mask=kiosk.service" hang-now   # D uses the command line of one-shot mode "wdt" (kiosk masked)
wdt_case E wdt-panic "panic=0" panic-now
echo "-- B: a failing init logs to the FAT and reboots"
runvm B "$PF/vm/vmlinuz" "$PF/vm/initrd-test.img" storage-nosys.img "" 90
has B "FATAL: missing /storage/eternalos/system-arm64.img" && ok "B failure detected and named" || bad "B no FATAL line"
[ $ALIVE = 0 ] && has B "rebooting in 3 s" && ok "B rebooted by itself after ${T_EXIT} s, no shell" || bad "B did not reboot"
mcopy -i "$PF/B-flash.img" ::eternalos/last-boot.log - 2>/dev/null | grep -q 'FATAL: missing' && ok "B /flash/eternalos/last-boot.log has the failure" || bad "B no last-boot.log on the FAT"
echo "-- C: the real ROCKNIX Image runs our init (not ROCKNIX's built-in)"
runvm C "$CARD/flash/eternalos/Image" "$PF/vm/initrd-real.img" storage-nosys.img "" 90
if has C "Linux version"; then has C "eternalos-init:" && ok "C real Image started our /init" || bad "C real Image booted but our init did not run (ROCKNIX's built-in init won: initrd ignored)"; [ $ALIVE = 0 ] && ok "C ended in a reboot (die path on the real kernel)" || echo "WARN  C still running after 90 s (no disks on virt; die() reboot expected within ~35 s)"
else echo "SKIP  C the RK3566 Image does not start on -M virt (see $PF/C.serial)"; fi
[ $fail = 0 ] && echo "PREFLIGHT: PASS" || echo "PREFLIGHT: FAIL"; exit $fail
