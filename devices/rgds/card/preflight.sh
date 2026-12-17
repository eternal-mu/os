#!/bin/bash
# Host-side checks on the finished card image, no root and no device. Spec: docs/rgds-card-boot.md section 4 "preflight.sh" + docs/image.md (7 partitions).
#   preflight.sh [--no-nonfree] [--sources SOURCES.txt] <rgds-card-*.img | .img.xz>
# One line per check ("PASS"/"FAIL"), exit 1 on the first failure: a failing preflight means no card is made. ONLY=gpt,loader,... runs some groups (tests use it).
# Groups: gpt loader esp boot kcfg modules devpack system data games licences
# Needs: sfdisk, mtools, dtc, mkimage, unsquashfs, zstd, cpio, modinfo (kmod), exfatprogs, python3.
set -uo pipefail
export PATH=$PATH:/usr/sbin:/sbin
HERE=$(cd "$(dirname "$0")" && pwd); REPO=$(cd "$HERE/../../.." && pwd)
NONFREE=1; SRC=""; SRC_GIVEN=0
while [ $# -gt 1 ] || [ "${1:-}" = --no-nonfree ]; do case $1 in --no-nonfree) NONFREE=0; shift;; --sources) SRC=$2; SRC_GIVEN=1; shift 2;; *) break;; esac; done
IMG=${1:?usage: preflight.sh [--no-nonfree] [--sources F] image.img[.xz]}
W=$(mktemp -d); trap 'find "${W:?}" -mindepth 1 -delete; rmdir "$W"' EXIT
case $IMG in *.xz) xz -dc "$IMG" > "$W/disk.img" || { echo "FAIL cannot unpack $IMG"; exit 1; }; D=$W/disk.img; [ -n "$SRC" ] || SRC=$(dirname "$IMG")/SOURCES.txt;; *) D=$IMG; [ -n "$SRC" ] || SRC=$(dirname "$IMG")/SOURCES.txt;; esac
[ "$NONFREE" = 1 ] || [ "$SRC_GIVEN" = 1 ] || SRC=$(dirname "$IMG")/SOURCES-no-nonfree.txt
want() { [ -z "${ONLY:-}" ] || case ",$ONLY," in *",$1,"*) return 0;; *) return 1;; esac; }
ok() { echo "PASS  $*"; }; bad() { echo "FAIL  $*"; exit 1; }
chk() { local m=$1; shift; if "$@" >/dev/null 2>&1; then ok "$m"; else bad "$m"; fi; }
NAMES="esp boot_a boot_b system_a system_b data games"
# ---- partition table -> $W/pt: "num start size name typeguid" (sectors), via sfdisk
sfdisk -J "$D" 2>/dev/null | python3 -I -c '
import json,sys
j=json.load(sys.stdin)["partitiontable"]
print("#", j["label"], j.get("firstlba",""), j.get("lastlba",""), j.get("sectorsize",512))
for i,p in enumerate(j["partitions"],1): print(i,p["start"],p["size"],p.get("name","-").replace(" ","_"),p["type"].upper(),p.get("attrs",""))' > "$W/pt" || bad "no readable GPT in $IMG"
read -r _ LABEL FIRST LAST SECT < <(head -1 "$W/pt"); DISK_SECT=$(( $(stat -c %s "$D") / 512 ))
pt() { awk -v n="$1" -v f="$2" '$1==n{print $f}' "$W/pt"; }       # pt <num> <field: 2 start 3 size 4 name 5 type>
pnum() { awk -v n="$1" '$4==n{print $1}' "$W/pt"; }                 # pnum <name>
pstart() { pt "$(pnum "$1")" 2; }
pbyte() { echo $(( $(pstart "$1") * 512 )); }
extract() { dd if="$D" of="$2" bs=512 skip="$(pstart "$1")" count="$(pt "$(pnum "$1")" 3)" status=none; }   # extract <name> <file>
rd() { dd if="$D" bs=1 skip="$1" count="$2" status=none; }          # rd <byte offset> <len>
hex() { od -An -tx1 | tr -d ' \n'; }
# ---- gpt
if want gpt; then
  chk "GPT: label is gpt" test "$LABEL" = gpt
  got=$(awk 'NR>1{print $4}' "$W/pt" | paste -sd' '); [ "$got" = "$NAMES" ] && ok "GPT names exactly: $NAMES" || bad "GPT names are '$got', want '$NAMES'"
  [ "$(pnum esp)" = 1 ] && [ "$(pnum boot_a)" = 2 ] && [ "$(pnum boot_b)" = 3 ] && ok "partitions 1/2/3 are esp/boot_a/boot_b (boot scripts address them by number)" || bad "partitions 1/2/3 are not esp/boot_a/boot_b"
  [ "$(pstart esp)" -ge 32768 ] && ok "esp starts at LBA $(pstart esp) (>= 32768: loader area LBA 64..32767 is free)" || bad "esp starts at LBA $(pstart esp), inside the loader area (needs >= 32768)"
  min=$(awk 'NR>1{print $2}' "$W/pt" | sort -n | head -1); [ "$min" -ge 32768 ] && ok "no partition starts below LBA 32768" || bad "a partition starts at LBA $min, inside the loader area"
  awk 'NR>1{print $2, $2+$3-1, $4}' "$W/pt" | sort -n | awk 'BEGIN{e=-1} {if($1<=e){print "overlap at " $3; exit 1} e=$2}' || bad "partitions overlap"; ok "partitions do not overlap"
  lastend=$(awk 'NR>1{e=$2+$3; if(e>m)m=e} END{print m}' "$W/pt"); [ "$lastend" -le "$LAST" ] && [ "$LAST" -lt "$DISK_SECT" ] && ok "no partition runs past the disk (last usable LBA $LAST, disk $DISK_SECT sectors)" || bad "a partition runs past the end of the image"
  [ "$(pnum games)" = 7 ] && [ "$(pstart games)" = "$(awk 'NR>1{print $2}' "$W/pt" | sort -n | tail -1)" ] && ok "games is partition 7 and the last one on the disk (first boot grows it)" || bad "games is not the last partition"
  [ "$(pt "$(pnum games)" 5)" = EBD0A0A2-B9E5-4433-87C0-68B6B72699C7 ] && ok "games has the Microsoft basic data type (Windows/macOS mount it)" || bad "games type GUID is not basic data"
  [ "$(pt "$(pnum data)" 3)" = $((4096*2048)) ] && ok "data is a fixed 4 GiB" || bad "data is $(pt "$(pnum data)" 3) sectors, want 8388608 (4 GiB)"
fi
# ---- loader (not in --no-nonfree images: nothing to boot without the Rockchip DDR blob)
if want loader; then
  if [ "$NONFREE" = 0 ]; then ok "loader: skipped (--no-nonfree: no idbloader, the card does not boot; supply the Rockchip DDR blob)"; else
    m=$(rd $((64*512)) 4 | hex); case $m in 524b4e53) ok "loader: Rockchip idblock header 'RKNS' at LBA 64 (mkimage -T rksd, what the ROCKNIX card on this device has)";; 3b8cdcfc) ok "loader: Rockchip idblock magic 0xfcdc8c3b at LBA 64";; *) bad "loader: no Rockchip idblock header at LBA 64 (got $m)";; esac
    [ "$(rd $((64*512+0x268)) 4 | hex)" = 00000000 ] && ok "loader: zero word at byte 0x268 of LBA 64 (rkimgtest)" || bad "loader: word at 0x268 of LBA 64 is not zero"
    [ "$(rd $((16384*512)) 4 | hex)" = d00dfeed ] && ok "loader: FIT magic d00dfeed (u-boot.itb) at LBA 16384" || bad "loader: no FIT at LBA 16384"
    [ "$(rd $((16383*512)) 512 | tr -d '\0' | wc -c)" = 0 ] && ok "loader: idbloader ends before LBA 16384 (gap is empty)" || bad "loader: data in the last sector before u-boot.itb (idbloader too big?)"
  fi
fi
FAT() { echo "$D@@$(pbyte "$1")"; }
# ---- esp
if want esp; then
  e=$(FAT esp); chk "esp: FAT, label ETERNALESP" bash -c "mlabel -s -i '$e' :: | grep -q ETERNALESP"
  mcopy -i "$e" ::boot.scr "$W/boot.scr" 2>/dev/null || bad "esp: boot.scr missing"; mkimage -l "$W/boot.scr" > "$W/mk" 2>&1; grep -q 'Script' "$W/mk" && grep -q 'eternalos-boot' "$W/mk" && ok "esp: boot.scr is a U-Boot script named eternalos-boot" || bad "esp: boot.scr is not a script named eternalos-boot"
  mcopy -i "$e" ::eternalos/env.txt "$W/env" 2>/dev/null || bad "esp: eternalos/env.txt missing"; grep -q '^boot_slot=a' "$W/env" && grep -q '^boot_try=' "$W/env" && grep -q '^boot_ok=' "$W/env" && ok "esp: eternalos/env.txt has boot_slot=a boot_try boot_ok" || bad "esp: eternalos/env.txt lacks boot_slot=a/boot_try/boot_ok"
  [ "$(tr -d '\r' < "$W/env" | sort | tr '\n' ' ')" = "boot_ok=1 boot_slot=a boot_try=3 " ] && ok "esp: eternalos/env.txt is exactly the fresh state (slot a, 3 tries, confirmed)" || bad "esp: eternalos/env.txt is not the fresh a/3/confirmed state"
  chk "esp: the built boot.scr passes the slot-logic scenarios (fresh, update + fallback, confirm, corrupt env, empty slot b; host U-Boot interpreter)" python3 -I "$REPO/devices/rgds/card/check-bootscr.py" "$W/boot.scr"
  strings -n 4 "$W/boot.scr" | grep 'setenv bootargs' | head -1 > "$W/bargs"; grep -q 'eternalos.wdt=1' "$W/bargs" && grep -q 'watchdog.handle_boot_enabled=0' "$W/bargs" && grep -qE 'panic=[1-9]' "$W/bargs" && ok "esp: boot.scr kernel arguments arm the watchdog (eternalos.wdt=1 watchdog.handle_boot_enabled=0 panic=5)" || bad "esp: boot.scr kernel arguments lack eternalos.wdt=1 / watchdog.handle_boot_enabled=0 / panic=N (a hung card would never reset)"
  grep -aq 'eternalos.slot=${boot_slot}' "$W/boot.scr" && ! grep -aqE '(^|;) *sysboot ' "$W/boot.scr" && ok "esp: boot.scr boots straight from boot_<slot> and names eternalos.slot (no extlinux expansion needed)" || bad "esp: boot.scr uses sysboot or lacks eternalos.slot=\${boot_slot}"
  mdir -b -i "$e" ::licences 2>/dev/null | grep -qi README && ok "esp: licences/ folder (readable in a card reader)" || bad "esp: no licences/ folder"
  mdir -b -i "$e" :: > "$W/esp.ls" 2>/dev/null; if grep -q -E '::/(KERNEL|SYSTEM|device_trees)$' "$W/esp.ls"; then bad "esp: holds ROCKNIX image files"; fi
fi
# ---- boot_a
if want boot || want kcfg || want modules || want devpack; then b=$(FAT boot_a); mcopy -i "$b" ::Image "$W/Image" 2>/dev/null; fi
if want boot; then
  chk "boot_a: FAT, label ETERNALBOOT" bash -c "mlabel -s -i '$b' :: | grep -q ETERNALBOOT"
  [ -s "$W/Image" ] || bad "boot_a: Image missing"; [ "$(dd if="$W/Image" bs=1 skip=56 count=4 status=none)" = ARMd ] && ok "boot_a: Image is an ARM64 kernel (ARMd magic at 0x38)" || bad "boot_a: Image has no ARM64 magic"
  mcopy -i "$b" ::dtb/rk3568-anbernic-rg-ds.dtb "$W/rg.dtb" 2>/dev/null || bad "boot_a: dtb/rk3568-anbernic-rg-ds.dtb missing"; dtc -I dtb -O dts "$W/rg.dtb" > "$W/rg.dts" 2>/dev/null
  grep -q '"anbernic,rg-ds"' "$W/rg.dts" && ok "boot_a: dtb compatible anbernic,rg-ds" || bad "boot_a: dtb is not an RG DS tree"
  [ "$(grep -c 'rocknix,generic-dsi' "$W/rg.dts")" -ge 2 ] && ok "boot_a: dtb has both DSI panels (2 x rocknix,generic-dsi)" || bad "boot_a: dtb lacks the two DSI panel nodes"
  [ "$(grep -c 'goodix,gt911' "$W/rg.dts")" -ge 2 ] && ok "boot_a: dtb has both Goodix touch controllers" || bad "boot_a: dtb lacks two goodix,gt911 nodes"
  mcopy -i "$b" ::initrd.img "$W/initrd" 2>/dev/null || bad "boot_a: initrd.img missing"; [ "$(head -c 4 "$W/initrd" | hex)" = 28b52ffd ] && ok "boot_a: initrd.img is zstd (kernel needs RD_ZSTD: checked under kcfg)" || bad "boot_a: initrd.img is not zstd"
  zstd -dc "$W/initrd" 2>/dev/null | cpio -t 2>/dev/null > "$W/ird.ls"; grep -qx init "$W/ird.ls" && grep -q 'bin/busybox' "$W/ird.ls" && ok "boot_a: initrd has /init and busybox" || bad "boot_a: initrd has no /init or busybox"
  mcopy -i "$b" ::extlinux/extlinux.conf "$W/ext" 2>/dev/null || bad "boot_a: extlinux/extlinux.conf missing"
  grep -q 'eternalos.slot=' "$W/ext" && ok "boot_a: extlinux.conf names eternalos.slot" || bad "boot_a: extlinux.conf has no eternalos.slot"
  for k in LINUX INITRD FDT; do f=$(sed -n "s|^ *$k  *||p" "$W/ext" | head -1); [ -n "$f" ] && mdir -b -i "$b" "::$f" >/dev/null 2>&1 && ok "boot_a: extlinux $k $f exists" || bad "boot_a: extlinux $k '$f' does not exist"; done
  mcopy -i "$b" ::kver "$W/kver" 2>/dev/null && [ -s "$W/kver" ] && ok "boot_a: kver $(cat "$W/kver")" || bad "boot_a: kver missing"
  mdir -b -i "$b" ::licences 2>/dev/null | grep -qi README && ok "boot_a: licences/ folder" || bad "boot_a: no licences/ folder"
  mdir -b -i "$b" :: > "$W/boot.ls" 2>/dev/null; if grep -q -E '::/(KERNEL|SYSTEM|device_trees)$' "$W/boot.ls"; then bad "boot_a: holds ROCKNIX image files"; fi; ok "boot_a: no ROCKNIX image files"
fi
# ---- kernel config (IKCONFIG inside Image)
if want kcfg; then
  [ -s "$W/Image" ] || bad "kcfg: no Image"
  python3 -I - "$W/Image" "$W/kcfg" <<'PY'
import sys,zlib
d=open(sys.argv[1],'rb').read(); i=d.find(b'IKCFG_ST')
open(sys.argv[2],'w').write(zlib.decompressobj(31).decompress(d[i+8:i+8+900000]).decode() if i>0 else '')
PY
  [ -s "$W/kcfg" ] || bad "kcfg: no embedded config (IKCONFIG) in Image"
  for c in BLK_DEV_INITRD RD_ZSTD DEVTMPFS BLK_DEV_LOOP SQUASHFS SQUASHFS_ZSTD OVERLAY_FS VFAT_FS EXFAT_FS EXT4_FS MMC_BLOCK MMC_DW_ROCKCHIP DRM_ROCKCHIP ROCKCHIP_VOP2 DRM_MIPI_DSI DRM_DW_MIPI_DSI TOUCHSCREEN_GOODIX; do
    grep -q "^CONFIG_$c=y" "$W/kcfg" && ok "kernel config $c=y" || bad "kernel config $c is not =y (built in: the initramfs loads almost no modules)"; done
  grep -q '^CONFIG_RTW88_8821CS=[ym]' "$W/kcfg" && ok "kernel config RTW88_8821CS (RG DS Wi-Fi)" || bad "kernel config RTW88_8821CS missing"
fi
# ---- devpack: modules (vermagic) and layer content
if want modules || want devpack; then mcopy -i "$b" ::devpack.sqfs "$W/devpack.sqfs" 2>/dev/null || bad "boot_a: devpack.sqfs missing"; mcopy -i "$b" ::kver "$W/kver" 2>/dev/null; KVER=$(cat "$W/kver" 2>/dev/null); fi
if want modules; then
  [ -n "${KVER:-}" ] || bad "modules: no kver"; [ "$(head -c 4 "$W/devpack.sqfs")" = hsqs ] && ok "devpack.sqfs is a squashfs" || bad "devpack.sqfs is not a squashfs"
  mkdir -p "$W/dp"; unsquashfs -q -f -d "$W/dp" "$W/devpack.sqfs" "usr/lib/modules/$KVER" >/dev/null 2>&1 || bad "devpack: no usr/lib/modules/$KVER"
  [ -f "$W/dp/usr/lib/modules/$KVER/modules.dep" ] && ok "devpack: modules.dep for $KVER (depmod ran)" || bad "devpack: no modules.dep for $KVER"
  find "$W/dp/usr/lib/modules/$KVER" -name 'mali_kbase.ko*' > "$W/kbase.ls"; [ -s "$W/kbase.ls" ] && ok "devpack: mali_kbase.ko present" || bad "devpack: mali_kbase.ko missing (no Vulkan)"
  n=0; while read -r ko; do vm=$(modinfo -F vermagic "$ko" 2>/dev/null | awk '{print $1}'); [ "$vm" = "$KVER" ] || bad "module $(basename "$ko") vermagic '$vm' != kernel $KVER (a module for another kernel)"; n=$((n+1)); done < <(find "$W/dp/usr/lib/modules/$KVER" -name '*.ko' | sort)
  ok "devpack: $n module(s), vermagic == $KVER (mali_kbase.ko and all others)"
fi
if want devpack; then
  unsquashfs -ll "$W/devpack.sqfs" 2>/dev/null | sed 's/ -> .*//' | awk '{print $NF}' | sed 's|^squashfs-root/||' > "$W/dp.ls"
  has() { grep -qx "$1" "$W/dp.ls"; }
  has etc/eternalos/device && ok "devpack: etc/eternalos/device" || bad "devpack: etc/eternalos/device missing"
  has etc/eternalos/storage.sh && has etc/systemd/system/eternalos-storage.service && ok "devpack: storage service (mounts games at /storage/eternalos, grows it on first boot)" || bad "devpack: storage service missing"
  has usr/lib/firmware/rtw88/rtw8821c_fw.bin && has usr/lib/firmware/rtl_bt/rtl8821cs_fw.bin && ok "devpack: Realtek Wi-Fi and BT firmware" || bad "devpack: Realtek firmware missing"
  has usr/lib/firmware/LICENCE.rtlwifi-firmware.txt && ok "devpack: Realtek licence next to the firmware" || bad "devpack: Realtek licence text missing next to the firmware"
  has etc/eternalos/licences/README.txt && ok "devpack: etc/eternalos/licences/ index" || bad "devpack: etc/eternalos/licences/README.txt missing"
  unsquashfs -cat "$W/devpack.sqfs" etc/eternalos/ota.json > "$W/ota.json" 2>/dev/null; unsquashfs -cat "$W/devpack.sqfs" etc/eternalos/ota-release.json > "$W/ota-release.json" 2>/dev/null
  chk "devpack: ota.json has the A/B boot control (uboot: system_a/b + boot_a/b by GPT name, esp) and a release file" python3 -I -c "
import json,sys
c=json.load(open(sys.argv[1])); b=c['bootctl']; t=b['targets']
assert b['type']=='uboot' and sorted(t)==['boot_a','boot_b','system_a','system_b'] and all(v=='/dev/disk/by-partlabel/'+k for k,v in t.items())
assert b['esp']=='/dev/disk/by-partlabel/esp' and c['channel_default']=='beta' and json.load(open(sys.argv[2]))['build']>=1" "$W/ota.json" "$W/ota-release.json"
  # B1: a card built for a release version carries that release's version and build (the numbers the manifest gets), or it offers its own release as an update. A hand build (VERSION unset or no release) is not checked.
  if python3 -I "$REPO/tools/ci-release" release-file --version "${VERSION:-}" --rc-base "${RC_BUILD_BASE:-100}" --out "$W/ota-release.want" >/dev/null 2>&1; then
    chk "devpack: ota-release.json is $(tr -d '\n' < "$W/ota-release.want") (this release's version and OTA build, B1)" python3 -I -c "
import json,sys; assert json.load(open(sys.argv[1]))==json.load(open(sys.argv[2]))" "$W/ota-release.json" "$W/ota-release.want"
  else echo "SKIP  devpack: ota-release.json check (VERSION '${VERSION:-}' is not a release version: hand build)"; fi
  has etc/eternalos/screens.json && ok "devpack: screens map" || bad "devpack: screens map missing"
  # the RG DS device layer (devices/rgds/layer/install.sh, shared with the bench build): without it the card boots as qemu-vm, never confirms a slot, has no Mali EGL for sway
  for f in etc/eternalos/device.json etc/eternalos/splash.conf etc/eternalos/azahar.env etc/eternalos/pre-azahar etc/eternalos/clear-shader-flag.sh etc/systemd/system/kiosk.service.d/gpu.conf \
           etc/tmpfiles.d/eternalos-roots.conf etc/tmpfiles.d/eternalos-dmaheap.conf etc/tmpfiles.d/eternalos-runtime.conf etc/modprobe.d/eternalos-gpu.conf etc/modules-load.d/eternalos-gpu.conf \
           etc/vulkan/icd.d/mali.json usr/lib/eternalos-gpu/egl/libEGL.so.1 usr/lib/eternalos-gpu/egl/libGLESv2.so.2 usr/lib/eternalos-gpu/egl/libgbm.so.1; do has "$f" && ok "devpack: $f" || bad "devpack: RG DS layer file $f missing"; done
  mkdir -p "$W/lay"; for f in device.json splash.conf azahar.env; do unsquashfs -cat "$W/devpack.sqfs" etc/eternalos/$f > "$W/lay/$f" 2>/dev/null || true; done
  unsquashfs -cat "$W/devpack.sqfs" etc/systemd/system/kiosk.service.d/gpu.conf > "$W/lay/gpu.conf" 2>/dev/null || true
  grep -q '"name": "rgds"' "$W/lay/device.json" && ok "devpack: device.json is the RG DS profile" || bad "devpack: device.json is not the RG DS profile (the card would say qemu-vm)"
  grep -q '^DSI-2 ' "$W/lay/splash.conf" && grep -q '^DSI-1 ' "$W/lay/splash.conf" && ok "devpack: splash.conf names DSI-2 and DSI-1 (A/B boot health can confirm the slot)" || bad "devpack: splash.conf does not name DSI-2/DSI-1"
  grep -q 'LD_LIBRARY_PATH=/usr/lib/eternalos-gpu/egl:/usr/lib/eternalos-gpu$' "$W/lay/gpu.conf" && ok "devpack: kiosk drop-in gives sway the Mali EGL (usr/lib/eternalos-gpu/egl first)" || bad "devpack: kiosk drop-in lacks the Mali EGL path for sway"
  grep -q '^LD_LIBRARY_PATH=/usr/lib/eternalos-gpu$' "$W/lay/azahar.env" && ok "devpack: azahar.env (Mali Vulkan libraries only)" || bad "devpack: azahar.env missing or wrong"
  has usr/lib/eternalos-gpu/libVkLayer_window_system_integration.so && has etc/vulkan/implicit_layer.d/VkLayer_window_system_integration.json && ok "devpack: Vulkan WSI layer (.so + implicit layer json)" || bad "devpack: Vulkan WSI layer missing (Azahar has no Wayland surface)"
  unsquashfs -cat "$W/devpack.sqfs" etc/vulkan/implicit_layer.d/VkLayer_window_system_integration.json 2>/dev/null | grep -q '"library_path": "/usr/lib/eternalos-gpu/libVkLayer_window_system_integration.so"' && ok "devpack: WSI layer json points at the installed library" || bad "devpack: WSI layer json library_path is wrong"
  unsquashfs -cat "$W/devpack.sqfs" etc/systemd/system.conf.d/eternalos-watchdog.conf 2>/dev/null > "$W/wdt.conf"; grep -q '^RuntimeWatchdogSec=60$' "$W/wdt.conf" && grep -q '^RebootWatchdogSec=60$' "$W/wdt.conf" && ok "devpack: systemd takes over the watchdog (RuntimeWatchdogSec=60, RebootWatchdogSec=60): a hung card resets by itself" || bad "devpack: etc/systemd/system.conf.d/eternalos-watchdog.conf missing or wrong (a hang would sit until the user holds power)"
  unsquashfs -cat "$W/devpack.sqfs" etc/systemd/system-sleep/eternalos-watchdog 2>/dev/null | grep -q RuntimeWatchdogUSec && has etc/systemd/system/eternalos-watchdog-ensure.timer && has etc/systemd/system/timers.target.wants/eternalos-watchdog-ensure.timer && ok "devpack: watchdog sleep hook + ensure timer (a sleep longer than the 60 s timeout does not reset the card)" || bad "devpack: etc/systemd/system-sleep/eternalos-watchdog or its ensure timer missing (a long sleep could reset the card on resume)"
  has etc/eternalos/licences/Vulkan-WSI-layer-MIT.txt && ok "licences: Vulkan-WSI-layer-MIT.txt" || bad "licences: Vulkan-WSI-layer-MIT.txt missing"
  # bench-only pieces (USB gadget + ssh, rescue, ROCKNIX state copy, bench flags/failsafe) and anything ROCKNIX-derived must not be on a shipped card
  for f in etc/eternalos/usbnet.sh etc/systemd/system/eternalos-usbnet.service etc/eternalos/rescue/rescue.py etc/eternalos/state.sh etc/eternalos/selftest.sh etc/eternalos/azahar-run.sh etc/eternalos/corehook.sh etc/eternalos/bench-failsafe.sh \
           etc/eternalos/bench-mute.sh etc/eternalos/bench-hostkey.sh etc/eternalos/bench-report.sh ; do has "$f" && bad "devpack: bench-only file $f is in the shipped card" || true; done
  grep -qE '^etc/eternalos/(usbnet|bench-)|eternalos-bench-' "$W/dp.ls" && bad "devpack: a bench unit is in the shipped card" || ok "devpack: no bench-only pieces (usbnet, ssh, rescue, bench flags/failsafe)"
  if [ "$NONFREE" = 1 ]; then
    has usr/lib/eternalos-gpu/libMaliVulkan.so.1 && has usr/lib/eternalos-gpu/libmali.so.1 && ok "devpack: libmali (libMaliVulkan.so.1, libmali.so.1)" || bad "devpack: libmali missing"
    has usr/lib/eternalos-gpu/LES-PRE-20769.txt && has etc/eternalos/licences/Arm-Mali-EULA-LES-PRE-20769.txt && ok "devpack: Arm EULA LES-PRE-20769 next to libmali and in the licences folder" || bad "devpack: Arm EULA text missing"
    has etc/eternalos/licences/Rockchip-DDR-blob.txt && ok "devpack: Rockchip DDR blob notice in the licences folder" || bad "devpack: Rockchip DDR notice missing"
  else ok "devpack: libmali/Rockchip notice skipped (--no-nonfree)"; fi
  for l in U-Boot-GPL-2.0.txt TF-A-BSD-3-Clause.rst Linux-COPYING.txt Realtek-firmware-LICENCE.rtlwifi-firmware.txt; do [ "$NONFREE" = 0 ] && case $l in U-Boot*|TF-A*) continue;; esac; has "etc/eternalos/licences/$l" && ok "licences: $l" || bad "licences: $l missing"; done
fi
# ---- system_a
if want system; then
  [ "$(rd "$(pbyte system_a)" 4)" = hsqs ] && ok "system_a: squashfs magic" || bad "system_a: no squashfs at the start of the partition"
  extract system_a "$W/sys.sqfs"; unsquashfs -s "$W/sys.sqfs" > "$W/sys.s" 2>&1 || bad "system_a: unsquashfs cannot read it"; ok "system_a: readable ($(sed -n 's/^Compression //p' "$W/sys.s"))"
  unsquashfs -ll "$W/sys.sqfs" 2>/dev/null | sed 's/ -> .*//' | awk '{print $NF}' > "$W/sys.ls"; grep -q 'opt/azahar/usr/bin/azahar$' "$W/sys.ls" && ok "system_a: Azahar present" || bad "system_a: no Azahar binary"
  grep -q 'opt/azahar/usr/bin/eternalos-firstboot$' "$W/sys.ls" && ok "system_a: first-start client present (3DS files Connect copied get installed)" || bad "system_a: no opt/azahar/usr/bin/eternalos-firstboot (first start would never install the 3DS files)"
  grep -q 'etc/eternalos/ota-pubkeys$' "$W/sys.ls" && ok "system_a: OTA public key file present (updates are refused without it)" || bad "system_a: no etc/eternalos/ota-pubkeys"
  # our own settings-app CIA is accepted only by the manifest of the build that made this system image (image/build-system.sh writes it beside the image as system-arm64.img.applets.json; the card build keeps it in input/ next to the system image); without one a .cia is refused
  AM=${APPLETS_MANIFEST:-$(dirname "$IMG")/input/system-arm64.img.applets.json}; MANIFEST_ARGS=(); [ -f "$AM" ] && MANIFEST_ARGS=(--manifest "$AM")
  if python3 -I "$REPO/tools/release" check "${MANIFEST_ARGS[@]}" "$W/sys.sqfs" > "$W/rel" 2>&1; then ok "system_a: no forbidden files (tools/release check: Nintendo data, keys)"; else head -5 "$W/rel"; bad "system_a: forbidden files (tools/release check)"; fi
  [ "$(unsquashfs -ll "$W/sys.sqfs" 2>/dev/null | grep -c -i -E 'ROCKNIX|rocknix')" = 0 ] && ok "system_a: no ROCKNIX files" || bad "system_a: contains ROCKNIX files"
  [ "$(rd "$(pbyte boot_b)" 16 | tr -d '\0' | wc -c)" = 0 ] && ok "boot_b: empty (the first update fills it; boot.scr treats an empty slot as unbootable)" || bad "boot_b: not empty"
  [ "$(rd "$(pbyte system_b)" 16 | tr -d '\0' | wc -c)" = 0 ] && ok "system_b: empty (the OTA streams into it)" || bad "system_b: not empty"
fi
# ---- data (ext4) and games (exFAT)
if want data; then
  [ "$(rd $(( $(pbyte data) + 1080 )) 2 | hex)" = 53ef ] && ok "data: ext4 superblock magic" || bad "data: no ext4"
  [ "$(rd $(( $(pbyte data) + 1144 )) 16 | tr -d '\0')" = eternalos-data ] && ok "data: ext4 label eternalos-data" || bad "data: label is not eternalos-data"
fi
if want games; then
  [ "$(rd $(( $(pbyte games) + 3 )) 8)" = "EXFAT   " ] && ok "games: exFAT boot sector" || bad "games: not exFAT"
  extract games "$W/games.img"; l=$(exfatlabel "$W/games.img" 2>/dev/null | tail -1 | sed 's/^label: //'); [ "$l" = ETERNALOS ] && ok "games: volume label ETERNALOS" || bad "games: volume label is '$l', want ETERNALOS"
  [ "$(pnum games)" = "$(awk 'NR>1{print $1}' "$W/pt" | sort -n | tail -1)" ] && ok "games: last partition" || bad "games: not the last partition"
fi
# ---- licences and source list
if want licences; then
  [ -s "$SRC" ] || bad "licences: no SOURCES.txt at $SRC"
  miss=""; while IFS='|' read -r id file sha url lic use; do case $id in ''|'#'*) continue;; esac
    [ "$NONFREE" = 0 ] && case $id in rkbin|libmali) continue;; esac
    grep -q "^pin $id " "$SRC" || miss="$miss $id"; done < "$HERE/pins.txt"
  [ -z "$miss" ] && ok "licences: SOURCES.txt lists every pin ($(grep -c '^pin ' "$SRC") entries)" || bad "licences: SOURCES.txt lacks:$miss"
  if [ "$NONFREE" = 1 ]; then grep -q '^pin rkbin ' "$SRC" && grep -q '^pin libmali ' "$SRC" && grep -q 'LES-PRE-20769' "$SRC" && ok "licences: SOURCES.txt lists the Rockchip DDR blob and libmali (with the Arm licence id)" || bad "licences: SOURCES.txt does not list rkbin and libmali"; fi
fi
echo "preflight: all selected checks passed"
