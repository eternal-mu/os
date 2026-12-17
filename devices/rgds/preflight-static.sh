#!/bin/bash
# Static checks of the RG DS card files (runs in the builder; preflight.sh calls it).   preflight-static.sh <card dir with flash/eternalos and storage/eternalos>
# Each check prints PASS or FAIL; exit 1 if any FAIL. Born from the 2026-12-15 failures: a zstd initrd ignored by a kernel with only RD_LZO.
export PATH=$PATH:/usr/sbin:/sbin; CARD=$1; F=$CARD/flash/eternalos; S=$CARD/storage/eternalos; HERE=$(cd "$(dirname "$0")/../.." && pwd)
W=$(mktemp -d /work/tmp/pf.XXXXXX); fail=0
ok() { echo "PASS  $*"; }; bad() { echo "FAIL  $*"; fail=1; }
chk() { local msg=$1; shift; if "$@"; then ok "$msg"; else bad "$msg"; fi; }
for f in Image initrd.img devpack.sqfs boot.scr dtb/rk3568-anbernic-rg-ds.dtb; do [ -s "$F/$f" ] || bad "missing $F/$f"; done
[ -s "$S/system-arm64.img" ] || bad "missing $S/system-arm64.img"
# --- kernel config from the Image's IKCONFIG
python3 - "$F/Image" "$W/kcfg" <<'PY'
import sys,zlib
d=open(sys.argv[1],'rb').read(); i=d.find(b'IKCFG_ST')
open(sys.argv[2],'w').write(zlib.decompressobj(31).decompress(d[i+8:i+8+600000]).decode() if i>0 else '')
PY
[ -s "$W/kcfg" ] || bad "no IKCONFIG in the kernel Image"
cfg() { grep -q "^CONFIG_$1=y" "$W/kcfg"; }
for c in BLK_DEV_INITRD DEVTMPFS BLK_DEV_LOOP SQUASHFS OVERLAY_FS VFAT_FS EXT4_FS MMC_BLOCK DW_WATCHDOG; do chk "kernel config $c=y (built in: the initramfs loads no modules)" cfg $c; done
# --- initrd: format must be one this kernel unpacks (the 2026-12-15 failure: zstd initrd, kernel with only RD_LZO: ignored, ROCKNIX's own /init ran)
magic=$(head -c 6 "$F/initrd.img" | od -An -tx1 | tr -d ' \n')
case $magic in
  303730373031) fmt=none; need=BLK_DEV_INITRD;;
  28b52ffd*) fmt=zstd; need=RD_ZSTD;; 1f8b*) fmt=gzip; need=RD_GZIP;; fd377a58*) fmt=xz; need=RD_XZ;; 894c5a4f*) fmt=lzo; need=RD_LZO;; 425a68*) fmt=bzip2; need=RD_BZIP2;;
  04224d18*) fmt=lz4; need=RD_LZ4;; *) fmt=unknown; need=NONE;; esac
chk "initrd format '$fmt' is accepted by the kernel (needs CONFIG_$need)" cfg $need
if [ $fmt = none ]; then (cd "$W" && mkdir cpio && cd cpio && cpio -idm --quiet < "$F/initrd.img" 2>/dev/null); cpio -tv < "$F/initrd.img" > "$W/list" 2>/dev/null
elif [ $fmt = zstd ]; then (cd "$W" && mkdir cpio && cd cpio && zstd -dc "$F/initrd.img" | cpio -idm --quiet 2>/dev/null); zstd -dc "$F/initrd.img" | cpio -tv > "$W/list" 2>/dev/null; fi
R=$W/cpio
chk "/init exists in the initrd, mode 0755" bash -c "grep -E '^-rwxr-xr-x.* init\$' '$W/list' >/dev/null"
sh_line=$(head -1 "$R/init" 2>/dev/null); interp=$(echo "$sh_line" | sed -n 's/^#! *\([^ ]*\).*/\1/p')
chk "/init interpreter '$interp' is in the initrd" test -x "$R$interp"
chk "initrd busybox is static (no ELF interpreter)" bash -c "! readelf -l '$R/bin/busybox' 2>/dev/null | grep -q INTERP"
"$R/bin/busybox" --list > "$W/applets" 2>/dev/null
# every command word /init uses is an applet, a shell builtin, a function it defines, or a path inside the initrd
defs=$(sed -n 's/^ *\([a-z_]*\)() *{.*/\1/p;s/.*; \([a-z_]*\)() *{.*/\1/p' "$R/init" | sort -u | tr '\n' ' ')
used=$(sed -e 's/#.*//' -e "s/'[^']*'//g" -e 's/"[^"]*"//g' "$R/init" | sed -E 's/for [a-z_0-9]+ in/for/; s/case [^ ]+ in/case/' | grep -oE '(^|[;&|({]|\$\(|then|do|else|\|\|)[[:space:]]*[a-z][a-z0-9_.-]*([[:space:]]|;|$)' | sed -E 's/[[:space:];]+$//' | sed -E 's/^[;&|({$]*[[:space:]]*//;s/^(then|do|else)[[:space:]]*//;s/^\|\|[[:space:]]*//' | grep -vE '=$|^[a-z]$|^(g0|ne)$' | sort -u)
builtins=" if then else elif fi for do done while case esac in function cd echo test read exec export set shift return local eval break continue true false exit unset wait trap type umask [ [[ "
missing=""; for w in $used; do case " $defs " in *" $w "*) continue;; esac; case "$builtins" in *" $w "*) continue;; esac; grep -qx "$w" "$W/applets" || missing="$missing $w"; done
# words that are env assignments or loop variables are filtered by the regex needing a letter start and no '=' follow; show what is left
[ -z "$missing" ] && ok "every command /init calls is a busybox applet, builtin or function" || bad "commands in /init that are no applet/builtin/function:$missing"
# modules /init would load
if [ -s "$R/etc/modules.load" ]; then while read -r m; do [ -f "$R/lib/modules/$m" ] || bad "modules.load names $m, not in the initrd"; done < "$R/etc/modules.load"; fi
chk "modules.load lists only files present (or is empty: filesystems built in)" bash -c "[ ! -s '$R/etc/modules.load' ] || ! while read -r m; do [ -f '$R/lib/modules/\$m' ] || echo x; done < '$R/etc/modules.load' | grep -q x"
# --- system image compression vs kernel
comp=$(unsquashfs -s "$S/system-arm64.img" 2>/dev/null | sed -n 's/^Compression \(.*\)/\1/p'); case $comp in zstd) c=SQUASHFS_ZSTD;; xz) c=SQUASHFS_XZ;; gzip) c=SQUASHFS_ZLIB;; lzo) c=SQUASHFS_LZO;; lz4) c=SQUASHFS_LZ4;; *) c=NONE;; esac
chk "system image squashfs compression '$comp' (CONFIG_$c)" cfg $c
d=$(unsquashfs -s "$F/devpack.sqfs" 2>/dev/null | sed -n 's/^Compression \(.*\)/\1/p'); case $d in zstd) c=SQUASHFS_ZSTD;; xz) c=SQUASHFS_XZ;; *) c=NONE;; esac
chk "devpack squashfs compression '$d' (CONFIG_$c)" cfg $c
# --- boot.scr and its command line
mkimage -l "$F/boot.scr" > "$W/mk" 2>&1; chk "boot.scr is a valid U-Boot script image" grep -q 'Script' "$W/mk"
tail -c +73 "$F/boot.scr" | strings -n 4 > "$W/body"; grep 'setenv bootargs' "$W/body" | head -1 > "$W/bargs"
chk "boot.scr command line has rdinit=/init" grep -q 'rdinit=/init' "$W/bargs"
chk "boot.scr command line has console=tty0" grep -q 'console=tty0' "$W/bargs"
chk "boot.scr restores extlinux.conf (fatwrite) before arming the watchdog (mw.l) and booting" bash -c "grep -n fatwrite '$W/body' | head -1 | cut -d: -f1 > '$W/a'; grep -n 'mw.l 0xfe600000' '$W/body' | head -1 | cut -d: -f1 > '$W/b'; grep -n '^ *booti' '$W/body' | tail -1 | cut -d: -f1 > '$W/c'; [ -s '$W/a' ] && [ -s '$W/b' ] && [ \$(cat '$W/a') -lt \$(cat '$W/b') ] && [ \$(cat '$W/b') -lt \$(cat '$W/c') ]"
chk "boot.scr has the wdt mode (systemd.mask=kiosk.service) for the first, GPU-free hang test" bash -c "grep -q 'mode}\" = wdt' '$W/body' && grep -q 'systemd.mask=kiosk.service' '$W/body'"
chk "boot.scr reserves the ramoops region (pstore keeps the last kernel log across a panic)" grep -q "ramoops@7ff00000" "$W/body"
chk "boot.scr matches devices/rgds/boot/boot-rocknix.cmd" bash -c "cmp -s <(tail -c +73 '$F/boot.scr' | head -c \$(stat -c %s '$HERE/devices/rgds/boot/boot-rocknix.cmd')) '$HERE/devices/rgds/boot/boot-rocknix.cmd'"
# --- libmali: every NEEDED of the Vulkan driver resolves inside the devpack's eternalos-gpu dir or the system image (the 2026-12-15 failure: libmali-hook.so.1 missing)
mkdir -p "$W/gpu"; unsquashfs -q -f -d "$W/gpu" "$F/devpack.sqfs" usr/lib/eternalos-gpu >/dev/null 2>&1
if [ -f "$W/gpu/usr/lib/eternalos-gpu/libMaliVulkan.so.1" ]; then
  unsquashfs -ll "$S/system-arm64.img" 2>/dev/null | sed -E 's/ -> .*//' | awk '{print $NF}' | sed 's|.*/||' > "$W/sysbase"; miss=""
  for n in $(readelf -d "$W/gpu/usr/lib/eternalos-gpu/libMaliVulkan.so.1" "$W"/gpu/usr/lib/eternalos-gpu/libmali.so.1 2>/dev/null | sed -n 's/.*NEEDED.*\[\(.*\)\]/\1/p' | sort -u); do
    [ -e "$W/gpu/usr/lib/eternalos-gpu/$n" ] || grep -qx "$n" "$W/sysbase" || miss="$miss $n"; done
  [ -z "$miss" ] && ok "libmali libraries resolve (eternalos-gpu + system image)" || bad "libmali NEEDED not found:$miss"
else bad "no libMaliVulkan.so.1 in the devpack"; fi
chk "panfrost is blacklisted in the devpack (libmali needs mali_kbase alone)" bash -c "unsquashfs -cat '$F/devpack.sqfs' etc/modprobe.d/eternalos-gpu.conf 2>/dev/null | grep -q 'blacklist panfrost'"
if ! cfg USER_NS; then chk "no uid-mapped mounts in the devpack scripts (kernel has no USER_NS)" bash -c "! unsquashfs -cat '$F/devpack.sqfs' etc/eternalos/state.sh etc/eternalos/selftest.sh 2>/dev/null | grep -q idmap"; fi
chk "devpack never chowns ROCKNIX's /storage tree" bash -c "! unsquashfs -cat '$F/devpack.sqfs' etc/eternalos/state.sh etc/eternalos/usbnet.sh 2>/dev/null | grep -E 'chown' | grep -qE '/storage/(\\.config|games-internal|roms)'"
chk "libmali can open /dev/dma_heap/system as the kiosk user (tmpfiles rule in the devpack)" bash -c "unsquashfs -cat '$F/devpack.sqfs' etc/tmpfiles.d/eternalos-dmaheap.conf 2>/dev/null | grep -q 'dma_heap/system 0660 root video'"
chk "sway.conf backgrounds (if any) exist in the devpack (the devpack overlays only /etc; main's sway.conf has none since the KMS splash)" bash -c "c=\$(unsquashfs -cat '$F/devpack.sqfs' etc/eternalos/sway.conf); l=\$(unsquashfs -ll '$F/devpack.sqfs' 2>/dev/null); for b in \$(echo \"\$c\" | sed -n 's/^output .* bg \\(\\/[^ ]*\\).*/\\1/p'); do echo \"\$l\" | grep -q \"\${b#/}\" || exit 1; done"
chk "Mali Wayland WSI layer (VK_KHR_wayland_surface) is in the devpack and resolves" bash -c "unsquashfs -ll '$F/devpack.sqfs' 2>/dev/null | grep -q etc/vulkan/implicit_layer.d/VkLayer_window_system_integration.json && unsquashfs -ll '$F/devpack.sqfs' 2>/dev/null | grep -q usr/lib/eternalos-gpu/libVkLayer_window_system_integration.so"
# --- watchdog (in-guest hang/panic must end in a reset): driver built in, device node in the dtb, initramfs arms it, boot.scr asks for it, systemd takes it over
cat_dp() { unsquashfs -cat "$F/devpack.sqfs" "$@" 2>/dev/null; }
chk "watchdog: initrd busybox has the 'watchdog' applet" grep -qx watchdog "$W/applets"
chk "watchdog: /init arms it when the command line has eternalos.wdt=1" grep -q 'eternalos.wdt=1' "$R/init"
chk "watchdog: boot.scr command line has eternalos.wdt=1 (initramfs arms /dev/watchdog0) and panic=N (a panic reboots)" bash -c "grep -q 'eternalos.wdt=1' '$W/bargs' && grep -qE 'panic=[1-9]' '$W/bargs'"
chk "watchdog: the dtb has an enabled snps,dw-wdt node (RK3568 watchdog, driver CONFIG_DW_WATCHDOG=y)" bash -c "dtc -I dtb -O dts '$F/dtb/rk3568-anbernic-rg-ds.dtb' 2>/dev/null | awk '/watchdog@/{n=1} n&&/compatible/{print} n&&/status/{print} /};/{n=0}' | grep -q 'snps,dw-wdt'"
chk "watchdog: systemd takes it over: RuntimeWatchdogSec=60 and RebootWatchdogSec in the devpack" bash -c "c=\$(unsquashfs -cat '$F/devpack.sqfs' etc/systemd/system.conf.d/eternalos-watchdog.conf 2>/dev/null); echo \"\$c\" | grep -q '^RuntimeWatchdogSec=60' && echo \"\$c\" | grep -q '^RebootWatchdogSec='"
chk "watchdog: the card's own boot.cmd and extlinux.conf carry eternalos.wdt=1 watchdog.handle_boot_enabled=0 panic=5 (same words as the bench boot.scr)" bash -c "for f in '$HERE/devices/rgds/boot/boot.cmd' '$HERE/devices/rgds/boot/extlinux.conf'; do grep -q 'eternalos.wdt=1 watchdog.handle_boot_enabled=0 ' \$f && grep -q 'panic=5' \$f || exit 1; done"
chk "watchdog: the release layer (devices/rgds/layer, the shipped card) carries eternalos-watchdog.conf, not only the bench build" grep -q '^RuntimeWatchdogSec=60' "$HERE/devices/rgds/layer/etc/systemd/system.conf.d/eternalos-watchdog.conf"
chk "watchdog: kernel WATCHDOG_NOWAYOUT is not set (with it a magic close cannot stop the timer: the sleep hook would not protect a suspend)" bash -c "! grep -q '^CONFIG_WATCHDOG_NOWAYOUT=y' '$W/kcfg'"
chk "watchdog: the dtb's dw-wdt node has a resets line (the driver's stop() only stops the counter through it; without it a close leaves it counting)" bash -c "dtc -I dtb -O dts '$F/dtb/rk3568-anbernic-rg-ds.dtb' 2>/dev/null | awk '/watchdog@/{n=1} n&&/resets/{f=1} /};/{n=0} END{exit !f}'"
chk "watchdog: the devpack carries the sleep hook (closes before suspend, reopens after resume) and its ensure timer" bash -c "unsquashfs -cat '$F/devpack.sqfs' etc/systemd/system-sleep/eternalos-watchdog 2>/dev/null | grep -q 'RuntimeWatchdogUSec' && unsquashfs -cat '$F/devpack.sqfs' etc/systemd/system/eternalos-watchdog-ensure.timer 2>/dev/null | grep -q OnUnitActiveSec"
chk "watchdog: nothing in the system image's system.conf.d overrides RuntimeWatchdogSec" bash -c "! unsquashfs -cat '$S/system-arm64.img' etc/systemd/system.conf 2>/dev/null | grep -qE '^RuntimeWatchdogSec=(0|)\$'"
# --- runtime dirs and scripts the fade / session / Azahar wrapper use (the 2026-12-15 failure: /run/eternalos did not exist, the fade never ran, windows stayed at opacity 0)
mkdir -p "$W/rt"; unsquashfs -q -f -d "$W/rt/sys" "$S/system-arm64.img" usr/local/bin etc/eternalos etc/tmpfiles.d usr/lib/tmpfiles.d etc/systemd/system >/dev/null 2>&1; unsquashfs -q -f -d "$W/rt/dev" "$F/devpack.sqfs" etc >/dev/null 2>&1
cat "$W"/rt/sys/usr/local/bin/eternalos-* "$W"/rt/dev/etc/eternalos/*.sh "$W/rt/dev/etc/eternalos/sway.conf" 2>/dev/null | sed -e 's/#.*//' | grep -oE '/run/[A-Za-z0-9_.-]+/' | sort -u | grep -vE '^/run/(user|eternalos|systemd|lock|eternalos-test)/$' > "$W/rundirs"
miss=""; for d in $(cat "$W/rundirs"); do n=${d#/run/}; n=${n%/}
  grep -rqsE "^[dD][+!-]* +/run/$n( |\$)" "$W"/rt/dev/etc/tmpfiles.d "$W"/rt/sys/etc/tmpfiles.d "$W"/rt/sys/usr/lib/tmpfiles.d || grep -rqs "^RuntimeDirectory=.*\b$n\b" "$W"/rt/dev/etc/systemd "$W"/rt/sys/etc/systemd || miss="$miss $d"; done
[ -z "$miss" ] && ok "every /run/<dir> the fade/session/Azahar scripts and sway.conf use is created at boot (tmpfiles.d or RuntimeDirectory=): $(tr '\n' ' ' < "$W/rundirs")" || bad "runtime dirs used but never created:$miss"
chk "/run/eternalos is world-writable at boot (the kiosk user's fade script writes splash.log/splash-done there)" bash -c "grep -rqsE '^d +/run/eternalos +0?777 ' '$W'/rt/dev/etc/tmpfiles.d"
miss=""; for x in $(sed -n 's/^exec \([^ ]*\).*/\1/p' "$W/rt/dev/etc/eternalos/sway.conf"); do [ -e "$W/rt/dev$x" ] || [ -e "$W/rt$x" ] || [ -e "$W/rt/sys$x" ] || miss="$miss $x"; done
[ -z "$miss" ] && ok "every 'exec' in sway.conf exists in the image or devpack ($(sed -n 's/^exec \([^ ]*\).*/\1/p' "$W/rt/dev/etc/eternalos/sway.conf" | tr '\n' ' '))" || bad "sway.conf exec targets missing:$miss"
# Azahar starts through eternalos-boot -> eternalos-mode -> swaymsg exec eternalos-azahar: the RG DS layer reaches it through the hooks in the shared eternalos-azahar (/etc/eternalos/azahar.env, /etc/eternalos/pre-azahar)
if grep -q 'etc/eternalos/azahar.env' "$W/rt/sys/usr/local/bin/eternalos-azahar" && grep -q 'etc/eternalos/pre-azahar' "$W/rt/sys/usr/local/bin/eternalos-azahar" && grep -qx 'LD_LIBRARY_PATH=/usr/lib/eternalos-gpu' "$W/rt/dev/etc/eternalos/azahar.env" && [ -x "$W/rt/dev/etc/eternalos/pre-azahar" ] && grep -q 'clear-shader-flag' "$W/rt/dev/etc/eternalos/pre-azahar"; then ok "Azahar (via eternalos-mode) gets the eternalos-gpu library path and the stale-marker clear from the devpack hooks; the system image's eternalos-azahar reads them"; else bad "Azahar device hooks missing: shared eternalos-azahar lacks the hook lines, or the devpack has no /etc/eternalos/azahar.env + pre-azahar"; fi
for sc in azahar-run clear-shader-flag corehook state selftest; do chk "devpack has an executable /etc/eternalos/$sc.sh" test -x "$W/rt/dev/etc/eternalos/$sc.sh"; done
chk "sway-only Mali EGL/GBM dir: libEGL.so.1, libGLESv2.so.2, libgbm.so.1 -> libmali.so.1 (which exists)" bash -c "cd '$W/gpu/usr/lib/eternalos-gpu' && for n in libEGL.so.1 libGLESv2.so.2 libgbm.so.1; do [ \"\$(readlink egl/\$n)\" = ../libmali.so.1 ] || exit 1; done; [ -e libmali.so.1 ]"
chk "kiosk drop-in: egl dir first in sway's LD_LIBRARY_PATH, Azahar's azahar.env narrows it to /usr/lib/eternalos-gpu" bash -c "cat '$W/rt/dev/etc/systemd/system/kiosk.service.d/gpu.conf' | grep -q '^Environment=LD_LIBRARY_PATH=/usr/lib/eternalos-gpu/egl:/usr/lib/eternalos-gpu\$' && grep -q '^LD_LIBRARY_PATH=/usr/lib/eternalos-gpu\$' '$W/rt/dev/etc/eternalos/azahar.env'"
chk "kiosk drop-in: start limit off, root pkill, cores enabled (the base unit's trailing-comment line does not parse)" bash -c "g='$W/rt/dev/etc/systemd/system/kiosk.service.d/gpu.conf'; grep -q '^StartLimitIntervalSec=0\$' \$g && grep -q '^ExecStopPost=-+/usr/bin/pkill' \$g && grep -q '^LimitCORE=infinity' \$g"
chk "core_pattern pipes to /etc/eternalos/corehook.sh (sysctl.d in the devpack)" bash -c "cat '$W/rt/dev/etc/sysctl.d/99-eternalos-core.conf' | grep -q '^kernel.core_pattern=|/etc/eternalos/corehook.sh '"
chk "eternalos-state.sh clears the stale shader-cache marker (our state copy only)" bash -c "grep -q 'clear-shader-flag.sh \"\$U\"' '$W/rt/dev/etc/eternalos/state.sh'"
# --- every ExecStart of an enabled unit exists in system image + devpack
unsquashfs -ll "$S/system-arm64.img" 2>/dev/null | sed 's/ -> .*//' | awk '{print "/" $NF}' | sed 's|^/squashfs-root||' > "$W/sysfiles"
unsquashfs -ll "$F/devpack.sqfs" 2>/dev/null | sed 's/ -> .*//' | awk '{print "/" $NF}' | sed 's|^/squashfs-root||' > "$W/devfiles"
# sway and wlroots import EGL/GLES/GBM from whatever libEGL.so.1/libGLESv2.so.2/libgbm.so.1 come first: here the egl links -> libmali.so.1, so libmali must define every one of those symbols (unresolved symbol = sway does not start)
mkdir -p "$W/sw"; unsquashfs -q -f -d "$W/sw" "$S/system-arm64.img" usr/bin/sway $(grep -E '/libwlroots[^/]*\.so$' "$W/sysfiles" | sed 's|^/||') >/dev/null 2>&1
nm -D --defined-only "$W/gpu/usr/lib/eternalos-gpu/libmali.so.1" 2>/dev/null | awk '{print $3}' | sort -u > "$W/mali.def"
find "$W/sw" -type f \( -name sway -o -name 'libwlroots*' \) | while read -r f; do nm -D --undefined-only "$f" | awk '{print $2}' | sed 's/@.*//'; done | grep -E '^(egl|gl[A-Z]|gbm_)' | sort -u > "$W/sway.need"
miss=$(comm -13 "$W/mali.def" "$W/sway.need" | tr '\n' ' ')
if [ -s "$W/sway.need" ] && [ -s "$W/mali.def" ]; then [ -z "$miss" ] && ok "libmali defines all $(wc -l < "$W/sway.need") EGL/GLES/GBM symbols sway and wlroots import" || bad "libmali lacks symbols sway/wlroots import: $miss"; else bad "could not list sway's EGL/GLES/GBM symbols (sway/wlroots/libmali missing?)"; fi
mkdir -p "$W/sysx" "$W/devx"; unsquashfs -q -f -d "$W/sysx" "$S/system-arm64.img" etc/systemd usr/lib/systemd/system etc/eternalos >/dev/null 2>&1; unsquashfs -q -f -d "$W/devx" "$F/devpack.sqfs" etc >/dev/null 2>&1
python3 - "$W" > "$W/units.out" <<'PY'
import os,sys,re
W=sys.argv[1]; files=set(open(W+'/sysfiles').read().split('\n'))|set(open(W+'/devfiles').read().split('\n'))
roots=[W+'/devx/etc/systemd/system',W+'/sysx/etc/systemd/system',W+'/sysx/usr/lib/systemd/system']
def norm(x):
    for a in ('/sbin/','/bin/','/lib/'):
        if x.startswith(a): return '/usr'+x
    return x
def unit(n):
    for r in roots:
        p=os.path.join(r,n)
        if os.path.lexists(p): return p
enabled={}
for r in roots[:2]:
    for dp,dn,fn in os.walk(r):
        if dp.endswith('.wants') or dp.endswith('.requires'):
            for f in fn: enabled[f]=1
masked={f for f in os.listdir(roots[0]) if os.path.islink(os.path.join(roots[0],f)) and os.readlink(os.path.join(roots[0],f))=='/dev/null'} if os.path.isdir(roots[0]) else set()
bad=0
for n in sorted(enabled):
    if n in masked: continue
    p=unit(n)
    if not p: continue
    for l in open(p,errors='ignore'):
        m=re.match(r'\s*Exec(Start|StartPre)\s*=\s*[-@:+!]*\s*(/\S+)',l)
        if m and norm(m.group(2)) not in files:
            print('FAIL  %s: %s does not exist in the system image or devpack'%(n,m.group(2))); bad=1
print('UNITS-OK' if not bad else 'UNITS-BAD')
PY
grep -E '^FAIL' "$W/units.out"; if grep -q UNITS-OK "$W/units.out"; then ok "every ExecStart of an enabled unit exists (masked units skipped)"; else fail=1; fi
# the rescue listener (USB port 2222, status/logs/reboot) is in the devpack and enabled: it must exist in every mode, independent of sysbridge/kiosk/eternalos-ssh
if grep -qx '/etc/eternalos/rescue/rescue.py' "$W/devfiles" && grep -qx '/etc/eternalos/rescue/report.py' "$W/devfiles" && [ -L "$W/devx/etc/systemd/system/multi-user.target.wants/eternalos-rescue.service" ] && grep -q '^ExecStart=/etc/eternalos/rescue/rescue.py serve' "$W/devx/etc/systemd/system/eternalos-rescue.service"; then ok "rescue listener (eternalos-rescue.service, rescue.py + scrubber) is in the devpack and enabled"; else bad "rescue listener missing from the devpack (eternalos-rescue.service / rescue.py / report.py)"; fi
# bench tries are silent: the flag file /flash/eternalos/bench-mute (made by tryboot.sh, never shipped in the card) mutes every playback control from a unit that runs before sysbridge and the kiosk
if grep -qx '/etc/eternalos/bench-mute.sh' "$W/devfiles" && [ -L "$W/devx/etc/systemd/system/multi-user.target.wants/eternalos-bench-mute.service" ] && grep -q '^Before=sysbridge.service kiosk.service' "$W/devx/etc/systemd/system/eternalos-bench-mute.service" && grep -q 'bench-mute' "$F/tryboot.sh"; then ok "bench-mute unit enabled before sysbridge/kiosk, tryboot.sh creates the flag"; else bad "bench-mute unit / tryboot.sh flag missing"; fi
if grep -qx '/etc/eternalos/bench-report.sh' "$W/devfiles" && [ -L "$W/devx/etc/systemd/system/multi-user.target.wants/eternalos-bench-report.service" ] && grep -q 'unmanaged-devices=interface-name:usb0' "$W/devx/etc/NetworkManager/conf.d/90-eternalos-usb.conf"; then ok "bench-report unit enabled; NetworkManager leaves usb0 alone"; else bad "bench-report unit or NetworkManager unmanaged-usb0 missing"; fi
if grep -qx '/etc/eternalos/bench-failsafe.sh' "$W/devfiles" && [ -L "$W/devx/etc/systemd/system/multi-user.target.wants/eternalos-bench-failsafe.service" ] && grep -q '^Before=eternalos-usbnet.service' "$W/devx/etc/systemd/system/eternalos-bench-failsafe.service" && grep -q 'bench-failsafe' "$F/tryboot.sh"; then ok "bench failsafe unit enabled before usbnet/sysbridge/kiosk; tryboot.sh writes its minutes"; else bad "bench failsafe unit / tryboot.sh minutes missing"; fi
if grep -qx '/etc/eternalos/bench-hostkey.sh' "$W/devfiles" && [ -L "$W/devx/etc/systemd/system/multi-user.target.wants/eternalos-bench-hostkey.service" ] && grep -q '^Before=eternalos-usbnet.service sysbridge.service' "$W/devx/etc/systemd/system/eternalos-bench-hostkey.service"; then ok "bench hostkey unit enabled before usbnet/sysbridge (our dropbear shows ROCKNIX's host key)"; else bad "bench hostkey unit missing"; fi
[ ! -e "$F/bench-failsafe" ] && ok "the card itself carries no bench-failsafe flag" || bad "card ships a bench-failsafe flag"
[ ! -e "$F/bench-mute" ] && ok "the card itself carries no bench-mute flag (never a public default)" || bad "card ships a bench-mute flag"
# --- device check 2 findings (2026-12-16): a stale devpack answered display.panels {} (screens.json had no size_mm), ota_unavailable (no ota.json), mapped both touch controllers to the bottom panel
chk "devpack screens.json has size_mm for both panels (display.panels is {} without it)" bash -c "unsquashfs -cat '$F/devpack.sqfs' etc/eternalos/screens.json 2>/dev/null | jq -e '.top.size_mm and .bottom.size_mm' >/dev/null"
chk "devpack ships ota.json (beta) and its release file (Updates page: no ota_unavailable)" bash -c "unsquashfs -cat '$F/devpack.sqfs' etc/eternalos/ota.json 2>/dev/null | jq -e '.channel_default==\"beta\"' >/dev/null && unsquashfs -cat '$F/devpack.sqfs' etc/eternalos/ota-release.json 2>/dev/null | jq -e .build >/dev/null"
chk "devpack maps the two Goodix controllers by I2C path (udev WL_OUTPUT rules), not by name" bash -c "unsquashfs -cat '$F/devpack.sqfs' etc/udev/rules.d/71-eternalos-touch.rules 2>/dev/null | grep -q WL_OUTPUT"
chk "devpack device.json declares the pad (Azahar/melonDS/RetroArch controller mapping)" bash -c "unsquashfs -cat '$F/devpack.sqfs' etc/eternalos/device.json 2>/dev/null | jq -e '.pad.clone' >/dev/null"
find "${W:?}" -mindepth 1 -delete; rmdir "$W"
[ $fail = 0 ] && echo "STATIC: PASS" || echo "STATIC: FAIL"; exit $fail
