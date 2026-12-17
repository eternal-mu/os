#!/bin/bash
# Boot piece for the Anbernic RG DS (RK3568, U-Boot + extlinux). NOT FLASHED: tester holding the device is another one; built here, untested on hardware.
# Kernel, modules, firmware, device tree, U-Boot and libmali all come from ROCKNIX's RK3566 "Specific" image (RG DS is in it): libmali
# (the only working Vulkan on the RG DS, docs/gpu.md) needs ROCKNIX's out-of-tree mali_kbase.ko, which is built for ROCKNIX's own kernel
# (7.3.5), so the kernel comes from there too, not from Debian (Debian's 7.3.4 has the DTB but not that module).
# Outputs in $OUT: boot-rgds.img (FAT, boot_a/boot_b), esp-rgds.img (FAT, partition 1: boot.scr + slot env), uboot-rgds.bin (raw, SD LBA 64..32767).
# Licences: kernel GPL-2.0; U-Boot GPL-2.0+; idbloader holds Rockchip's proprietary rkbin DDR init (redistributable by Rockchip's terms, not reviewed here);
# libmali is Arm proprietary (EULA LES-PRE-20769): this recipe fetches it at build time and it must not go into a public download.
set -euo pipefail
HERE=${HERE:-$(cd "$(dirname "$0")/../../.." && pwd)}; . "$HERE/image/boot-lib.sh"
D=$HERE/devices/rgds/boot; W=$T/rk; P=$T/boot-rgds; L=$P/layer
REL=${ROCKNIX_REL:-20261202}; IMG=${ROCKNIX_IMG:-ROCKNIX-RK3566.aarch64-20261201-Specific.img.gz}
URL=https://github.com/ROCKNIX/distribution/releases/download/$REL/$IMG
[ -d "$P" ] && find "${P:?}" -mindepth 1 -delete; mkdir -p "$W" "$P/piece" "$P/esp/eternalos" "$L/etc/vulkan/icd.d" "$L/etc/systemd/system/kiosk.service.d" "$L/etc/tmpfiles.d" "$L/etc/eternalos" "$L/usr/lib/eternalos-gpu"
# 1. the ROCKNIX image (about 1.4 GB download, 2.2 GB unpacked, kept in $W; sha256 from the release)
if [ ! -f "$W/rocknix.img" ]; then
  curl -fsSL "$URL.sha256" > "$W/img.sha256" || true
  curl -fsSL "$URL" | tee >(sha256sum | cut -d' ' -f1 > "$W/got.sha256") | zcat > "$W/rocknix.img"; sleep 1
  grep -q "$(cut -d' ' -f1 "$W/got.sha256")" "$W/img.sha256" && echo "ROCKNIX image sha256 ok" || echo "WARNING: could not match the .sha256 of the compressed image (check $W/img.sha256 vs $W/got.sha256)"
fi
P1=$(fdisk -l "$W/rocknix.img" | awk '/rocknix.img1/{print $2}'); O=$((P1*512))
# 2. U-Boot: everything between the GPT and the first partition: idbloader at LBA 64, u-boot.itb at LBA 16384
dd if="$W/rocknix.img" of="$OUT/uboot-rgds.bin" bs=512 skip=64 count=$((P1-64)) status=none
# 3. kernel, device tree, and the squashfs that holds modules, firmware, libmali
mcopy -i "$W/rocknix.img@@$O" -n ::KERNEL "$P/piece/Image"; mcopy -i "$W/rocknix.img@@$O" -n ::SYSTEM "$W/SYSTEM"
mkdir -p "$P/piece/dtb"; mcopy -i "$W/rocknix.img@@$O" -n ::device_trees/rk3568-anbernic-rg-ds.dtb "$P/piece/dtb/rk3568-anbernic-rg-ds.dtb"
find "$W/rocknix.img" -delete
unsquashfs -ll "$W/SYSTEM" | awk '{print $NF}' | sed 's|^squashfs-root/||' | grep -E '^usr/lib/(libmali|libMali|libVkLayer_window_system_integration)|^usr/share/vulkan/implicit_layer.d/VkLayer_window_system_integration.json|^usr/lib/kernel-overlays/base/lib/(modules|firmware)(/|$)' > "$W/want.txt"
unsquashfs -q -f -d "$W/sys" -e "$W/want.txt" "$W/SYSTEM" >/dev/null; find "$W/SYSTEM" -delete
OV=$W/sys/usr/lib/kernel-overlays/base/lib; KVER=$(ls "$OV/modules")
mkdir -p "$L/usr/lib/modules"; cp -a "$OV/modules/$KVER" "$L/usr/lib/modules/$KVER"; cp -a "$OV/firmware" "$L/usr/lib/firmware"
cp -a "$W"/sys/usr/lib/libmali* "$W"/sys/usr/lib/libMali* "$W"/sys/usr/lib/libVkLayer_window_system_integration.so "$L/usr/lib/eternalos-gpu/"
# Arm's window-system-integration layer gives the Mali Vulkan driver VK_KHR_wayland_surface (libmali itself has no Wayland WSI); ROCKNIX ships it as an implicit layer
mkdir -p "$L/etc/vulkan/implicit_layer.d"; cp "$W/sys/usr/share/vulkan/implicit_layer.d/VkLayer_window_system_integration.json" "$L/etc/vulkan/implicit_layer.d/"
# the extract keeps only the versioned files: make the sonames the loader asks for (libmali-hook.so.1, libmali.so.1)
for f in "$L"/usr/lib/eternalos-gpu/*.so.*.*; do b=$(basename "$f"); so=${b%.*.*}; [ -e "$L/usr/lib/eternalos-gpu/$so" ] || ln -s "$b" "$L/usr/lib/eternalos-gpu/$so"; done
# sway (wlroots GLES2 on gbm) needs an EGL/GBM that talks to the Mali kernel driver: Mesa's has no GPU here (panfrost is blacklisted) and falls back to llvmpipe, which crashed sway
# when Azahar's first buffer arrived. libmali.so.1 is its own EGL + GLESv2 + GBM; these links live in their own dir that only sway's library path starts with (Azahar keeps
# /usr/lib/eternalos-gpu alone: Vulkan through libmali, Qt and the rest from the system)
mkdir -p "$L/usr/lib/eternalos-gpu/egl"; for n in libEGL.so.1 libGLESv2.so.2 libgbm.so.1; do ln -sf ../libmali.so.1 "$L/usr/lib/eternalos-gpu/egl/$n"; done
find "${W:?}/sys" -mindepth 1 -delete; rmdir "$W/sys"
# 4. device layer: screens map (matches touch by I2C path), libmali ICD + library path for the kiosk session, console name
python3 "$HERE/tools/screens_conf.py" "$HERE/devices/rgds.screens.toml" "$L"
printf '{"file_format_version":"1.0.0","ICD":{"library_path":"/usr/lib/eternalos-gpu/libMaliVulkan.so.1","api_version":"1.3.276"}}\n' > "$L/etc/vulkan/icd.d/mali.json"
# kiosk.service drop-in: sway-only Mali EGL/GBM first in the library path (eternalos-azahar-run.sh narrows it to /usr/lib/eternalos-gpu for Azahar); the base unit's
# "StartLimitIntervalSec=0   # comment" line does not parse (systemd has no trailing comments), so the default start limit (5 in 10 s) would end a crash loop in a black screen: set it here;
# the base ExecStopPost pkill dies with "Failed to set up PAM session" under User=kiosk: run it as root (+); cores of azahar/sway go to /etc/eternalos/corehook.sh;
# /data/kiosk.env (optional, over ssh) can override any of this without a rebuild (e.g. WLR_RENDERER_ALLOW_SOFTWARE=1)
printf '[Unit]\nStartLimitIntervalSec=0\n[Service]\nEnvironment=LD_LIBRARY_PATH=/usr/lib/eternalos-gpu/egl:/usr/lib/eternalos-gpu\nEnvironment=VK_ICD_FILENAMES=/etc/vulkan/icd.d/mali.json\nEnvironmentFile=-/data/kiosk.env\nLimitCORE=infinity\nExecStopPost=\nExecStopPost=-+/usr/bin/python3 /opt/eternalos/sysbridge/crashwatch.py unit kiosk\nExecStopPost=-+/usr/bin/pkill -KILL -u kiosk -x azahar\n' > "$L/etc/systemd/system/kiosk.service.d/gpu.conf"
echo 'L+ /dev/ttyS0 - - - - ttyS2' > "$L/etc/tmpfiles.d/eternalos-console.conf"; echo rgds > "$L/etc/eternalos/device"
# libmali allocates from /dev/dma_heap/system, which is root-only (0600) by default: without this the kiosk user's vkCreateDevice fails (ErrorOutOfHostMemory)
echo 'z /dev/dma_heap/system 0660 root video -' > "$L/etc/tmpfiles.d/eternalos-dmaheap.conf"
# runtime dir of the fade script / splash hand-over / sysbridge helpers (/run/eternalos/{splash.log,splash-done,azahar-start,azahar-run.log}): the splash unit that owns it via RuntimeDirectory= is masked
# here, and the kiosk user's fade script cannot mkdir under /run, so it never ran and every window stayed at opacity 0 (black). World-writable like that unit made it.
printf 'd /run/eternalos 0777 root root -\nd /data/crash 0755 root root -\n' > "$L/etc/tmpfiles.d/eternalos-runtime.conf"
# the Connect roots on the data partition (games, music, transfer, system, art, themes, screenshots): Connect writes fail with "root directory missing" without them (roots-tmpfiles.py)
python3 "$HERE/devices/rgds/boot/roots-tmpfiles.py" "$HERE/devices/rgds/device.json" > "$L/etc/tmpfiles.d/eternalos-roots.conf"
mkdir -p "$L/etc/sysctl.d"; echo 'kernel.core_pattern=|/etc/eternalos/corehook.sh %p %e %s %t' > "$L/etc/sysctl.d/99-eternalos-core.conf"
# sway's background is /usr/share/eternalos/splash-{top,bottom}.png; the shared build only renders them on the Mac (tools/splash_render.py needs rsvg-convert + PIL, not in the builder):
# plain #0B0814 panels (the splash colour, no mark) so sway has no config error and no swaynag bar. The devpack only overlays /etc and three /usr/lib dirs, so they live in
# /etc/eternalos and the generated sway.conf is pointed at them
mkdir -p "$L/etc/eternalos"; python3 - "$L/etc/eternalos" <<'PY'
import sys, zlib, struct
def png(w, h, rgb):
    raw = b''.join(b'\x00' + bytes(rgb) * w for _ in range(h))
    def ch(t, d): return struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d) & 0xffffffff)
    return b'\x89PNG\r\n\x1a\n' + ch(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0)) + ch(b'IDAT', zlib.compress(raw, 9)) + ch(b'IEND', b'')
for n in ('top', 'bottom'): open(sys.argv[1] + '/splash-' + n + '.png', 'wb').write(png(640, 480, (0x0B, 0x08, 0x14)))
PY
sed -i 's#/usr/share/eternalos/splash-#/etc/eternalos/splash-#' "$L/etc/eternalos/sway.conf"
# firstframe (HOME-drawn marker -> OTA boot health) reads the first word as the grim output: the RG DS panels are DSI-2 (top) and DSI-1 (bottom), not the qemu Virtual-1.
# The splash service stays masked below; only firstframe reads this file here. On a device HOME draws about 2800 non-black bytes at 6 % scale on DSI-2.
cat > "$L/etc/eternalos/splash.conf" <<'SPLASH'
DSI-2 640x480 0 0 /usr/share/eternalos/splash-top.bin
DSI-1 640x480 0 1 /usr/share/eternalos/splash-bottom.bin
SPLASH
mkdir -p "$L/etc/systemd/system.conf.d"; printf '[Manager]\nRuntimeWatchdogSec=30\nRebootWatchdogSec=2min\n' > "$L/etc/systemd/system.conf.d/eternalos-watchdog.conf"   # systemd takes over the dw_wdt the initramfs armed
# USB network + ssh + boot_ok for file mode (same gadget as ROCKNIX's /usr/bin/usbgadget: NCM, 1d6b:0104, 169.254.170.2/16 + fe80::2, udhcpd for the host),
# so the bench lease and `ssh rgds-rocknix` reach our image the same way. Root login by key only; keys = ROCKNIX's /storage/.ssh/authorized_keys.
mkdir -p "$L/etc/eternalos" "$L/etc/systemd/system/multi-user.target.wants"
cp "$D/eternalos-usbnet.sh" "$L/etc/eternalos/usbnet.sh"; chmod 755 "$L/etc/eternalos/usbnet.sh"
printf '[Unit]\nDescription=EternalOS USB network gadget, ssh, boot_ok mark\nAfter=local-fs.target\n[Service]\nType=simple\nExecStart=/etc/eternalos/usbnet.sh\nRestart=no\n[Install]\nWantedBy=multi-user.target\n' > "$L/etc/systemd/system/eternalos-usbnet.service"
# rescue listener (sysbridge/rescue.py, stage/overlay/etc/systemd/system/eternalos-rescue.service): status/logs/reboot over the USB link on port 2222 in EVERY mode, even with
# sysbridge, the kiosk or eternalos-ssh dead. The devpack carries its own copy (and the scrubber it imports) so an older shared system image cannot leave a boot without it.
mkdir -p "$L/etc/eternalos/rescue"; cp "$HERE/sysbridge/rescue.py" "$HERE/sysbridge/report.py" "$L/etc/eternalos/rescue/"; chmod 755 "$L/etc/eternalos/rescue/rescue.py"
sed 's#/opt/eternalos/sysbridge/#/etc/eternalos/rescue/#' "$HERE/stage/overlay/etc/systemd/system/eternalos-rescue.service" > "$L/etc/systemd/system/eternalos-rescue.service"
ln -sf /etc/systemd/system/eternalos-rescue.service "$L/etc/systemd/system/multi-user.target.wants/eternalos-rescue.service"
cp "$D/eternalos-state.sh" "$L/etc/eternalos/state.sh"; cp "$D/eternalos-selftest.sh" "$L/etc/eternalos/selftest.sh"; chmod 755 "$L/etc/eternalos/state.sh" "$L/etc/eternalos/selftest.sh"
cp "$D/eternalos-clear-shader-flag.sh" "$L/etc/eternalos/clear-shader-flag.sh"; cp "$D/eternalos-azahar-run.sh" "$L/etc/eternalos/azahar-run.sh"; cp "$D/eternalos-corehook.sh" "$L/etc/eternalos/corehook.sh"
cp "$D/eternalos-selftest-wdt.sh" "$L/etc/eternalos/selftest-wdt.sh"; chmod 755 "$L/etc/eternalos/selftest-wdt.sh"
chmod 755 "$L/etc/eternalos/clear-shader-flag.sh" "$L/etc/eternalos/azahar-run.sh" "$L/etc/eternalos/corehook.sh"
printf '[Unit]\nDescription=EternalOS: ROCKNIX Azahar state under the kiosk user (own writable copy, ROCKNIX tree untouched)\nAfter=local-fs.target\nBefore=kiosk.service\n[Service]\nType=oneshot\nRemainAfterExit=yes\nExecStart=/etc/eternalos/state.sh\n[Install]\nWantedBy=multi-user.target\n' > "$L/etc/systemd/system/eternalos-state.service"
ln -sf /etc/systemd/system/eternalos-state.service "$L/etc/systemd/system/multi-user.target.wants/eternalos-state.service"
# Azahar is started by eternalos-mode (sway conf: eternalos-boot -> eternalos-mode --boot -> swaymsg exec eternalos-azahar dual), so there is no sway.conf line to point at a wrapper any more. The shared
# /usr/local/bin/eternalos-azahar sources /etc/eternalos/azahar.env and runs /etc/eternalos/pre-azahar when they exist: this is where the RG DS layer says what its Azahar needs
#  - azahar.env: Azahar gets the Mali Vulkan libraries only (/usr/lib/eternalos-gpu; the sway-only EGL/GBM dir stays out of its path), then /data/azahar.env (bench experiments, written over ssh)
#  - pre-azahar: clear a stale "shader cache load crashed" marker before every start (no "Shader Cache Crash" dialog)
mkdir -p "$L/etc/eternalos"
cat > "$L/etc/eternalos/azahar.env" <<'ENV'
LD_LIBRARY_PATH=/usr/lib/eternalos-gpu
export LD_LIBRARY_PATH
[ -r /data/azahar.env ] && . /data/azahar.env
ENV
cat > "$L/etc/eternalos/pre-azahar" <<'PRE'
#!/bin/sh
[ -x /etc/eternalos/clear-shader-flag.sh ] && /etc/eternalos/clear-shader-flag.sh 2>&1 | while read -r l; do echo "pre-azahar: $l" >&2; done
exit 0
PRE
chmod 755 "$L/etc/eternalos/pre-azahar"
# Device profile: the shared image ships the generic one as /etc/eternalos/device.json (About said "Device: qemu-vm", fake battery, mixer card "Intel"); the devpack's /etc
# overlays it with the RG DS profile. The system keys (daemon, key profiles, logind power key) ride in the shared image (image/build-system.sh).
cp "$HERE/devices/rgds/device.json" "$L/etc/eternalos/device.json"
# Updates page: the check works against the test host (devices/rgds/ota.json, no slots yet); without this file every ota.* answered ota_unavailable (device check 2)
cp "$HERE/devices/rgds/ota.json" "$L/etc/eternalos/ota.json"; cp "$HERE/devices/rgds/ota-release.json" "$L/etc/eternalos/ota-release.json"
# bench tries: /flash/eternalos/bench-mute (a flag file tryboot.sh creates, never built into the card) mutes every playback control before the session and for 2 minutes after
cp "$D/eternalos-bench-mute.sh" "$L/etc/eternalos/bench-mute.sh"; chmod 755 "$L/etc/eternalos/bench-mute.sh"
printf '[Unit]\nDescription=EternalOS: bench tries mute every playback control (flag /flash/eternalos/bench-mute)\nAfter=local-fs.target\nBefore=sysbridge.service kiosk.service\nConditionPathExists=/run/eternalos/boot/eternalos/bench-mute\n[Service]\nType=simple\nExecStart=/etc/eternalos/bench-mute.sh\nKillMode=process\n[Install]\nWantedBy=multi-user.target\n' > "$L/etc/systemd/system/eternalos-bench-mute.service"
ln -sf /etc/systemd/system/eternalos-bench-mute.service "$L/etc/systemd/system/multi-user.target.wants/eternalos-bench-mute.service"
# bench tries: our dropbear answers with ROCKNIX's own ssh host key (read from /storage/.cache/ssh, never written there) so the bench lease, which pins that key, accepts it
cp "$D/eternalos-bench-hostkey.sh" "$L/etc/eternalos/bench-hostkey.sh"; chmod 755 "$L/etc/eternalos/bench-hostkey.sh"
printf '[Unit]\nDescription=EternalOS: bench tries use the ROCKNIX ssh host key (flag /flash/eternalos/bench-mute)\nDefaultDependencies=no\nAfter=local-fs.target\nBefore=eternalos-usbnet.service sysbridge.service\nConditionPathExists=/run/eternalos/boot/eternalos/bench-mute\n[Service]\nType=oneshot\nExecStart=/etc/eternalos/bench-hostkey.sh\n[Install]\nWantedBy=multi-user.target\n' > "$L/etc/systemd/system/eternalos-bench-hostkey.service"
ln -sf /etc/systemd/system/eternalos-bench-hostkey.service "$L/etc/systemd/system/multi-user.target.wants/eternalos-bench-hostkey.service"
# bench failsafe: /flash/eternalos/bench-failsafe (seconds of uptime; tryboot.sh writes it, never built into the card) reboots this boot to ROCKNIX after that long unless /run/eternalos/failsafe-disarm exists
cp "$D/eternalos-bench-failsafe.sh" "$L/etc/eternalos/bench-failsafe.sh"; chmod 755 "$L/etc/eternalos/bench-failsafe.sh"
printf '[Unit]\nDescription=EternalOS: bench failsafe, reboot to ROCKNIX after N seconds unless disarmed (flag /flash/eternalos/bench-failsafe)\nDefaultDependencies=no\nAfter=local-fs.target\nBefore=eternalos-usbnet.service sysbridge.service kiosk.service\nConditionPathExists=/run/eternalos/boot/eternalos/bench-failsafe\n[Service]\nType=simple\nExecStart=/etc/eternalos/bench-failsafe.sh\nKillMode=process\nRestart=always\nRestartSec=2\n[Install]\nWantedBy=multi-user.target\n' > "$L/etc/systemd/system/eternalos-bench-failsafe.service"
ln -sf /etc/systemd/system/eternalos-bench-failsafe.service "$L/etc/systemd/system/multi-user.target.wants/eternalos-bench-failsafe.service"
cp "$D/eternalos-bench-report.sh" "$L/etc/eternalos/bench-report.sh"; chmod 755 "$L/etc/eternalos/bench-report.sh"
printf '[Unit]\nDescription=EternalOS: bench tries write a state snapshot to /flash/eternalos/bench-report.log (flag /flash/eternalos/bench-mute)\nAfter=local-fs.target\nConditionPathExists=/run/eternalos/boot/eternalos/bench-mute\n[Service]\nType=simple\nExecStart=/etc/eternalos/bench-report.sh\nKillMode=process\n[Install]\nWantedBy=multi-user.target\n' > "$L/etc/systemd/system/eternalos-bench-report.service"
ln -sf /etc/systemd/system/eternalos-bench-report.service "$L/etc/systemd/system/multi-user.target.wants/eternalos-bench-report.service"
# the gadget interface is ours (eternalos-usbnet.sh sets address and dhcp): NetworkManager must not flush or reconfigure it
mkdir -p "$L/etc/NetworkManager/conf.d"; printf '[keyfile]\nunmanaged-devices=interface-name:usb0;interface-name:usb1\n' > "$L/etc/NetworkManager/conf.d/90-eternalos-usb.conf"
ln -sf /dev/null "$L/etc/systemd/system/eternalos-splash.service"   # masked on purpose: the shared image now carries stage/splash (qemu two-head splash.conf), but nobody has driven it on this panel pair's DRM yet; remove this line, add rgds' own /etc/eternalos/splash.conf (tools/splash_render.py devices/rgds.screens.toml) and test on the device
ln -sf /etc/systemd/system/eternalos-usbnet.service "$L/etc/systemd/system/multi-user.target.wants/eternalos-usbnet.service"
mkdir -p "$L/etc/modprobe.d"; printf "blacklist panfrost\ninstall panfrost /bin/false\n" > "$L/etc/modprobe.d/eternalos-gpu.conf"   # libmali needs mali_kbase, not panfrost (ROCKNIX swaps them with gpudriver)
mkdir -p "$L/etc/modules-load.d"; echo mali_kbase > "$L/etc/modules-load.d/eternalos-gpu.conf"   # libmali needs this kernel module (ROCKNIX loads it from its `gpudriver` script)
make_devpack "$P/piece/devpack.sqfs" "$L"
# 5. initramfs (modules not built into ROCKNIX's kernel, if any; see modules.txt) and the boot files
mkdir -p "$P/kroot/usr/lib"; cp -a "$L/usr/lib/modules" "$P/kroot/usr/lib/"
INITRD_COMP=none "$HERE/image/mkinitramfs.sh" "$P/kroot" "$KVER" "$D/modules.txt" "$P/piece/initrd.img"
mkdir -p "$P/piece/extlinux"; cp "$D/extlinux.conf" "$P/piece/extlinux/extlinux.conf"; cp "$D/eternalos-boot.conf" "$P/piece/"; echo "$KVER" > "$P/piece/kver"
BOOT_MIB=${BOOT_MIB:-256}; make_fat "$OUT/boot-rgds.img" "$BOOT_MIB" ETERNALBOOT "$P/piece"
# 6. partition 1: boot.scr (slot logic) + the slot env file
mkimage -A arm64 -O linux -T script -C none -n eternalos-boot -d "$D/boot.cmd" "$P/esp/boot.scr" >/dev/null
printf 'boot_slot=a\nboot_try=3\nboot_ok=1\n' > "$P/esp/eternalos/env.txt"; make_fat "$OUT/esp-rgds.img" 64 ETERNALESP "$P/esp"
# 7. file layout for a card that already runs ROCKNIX (devices/rgds.md "Own image next to ROCKNIX"): $OUT/rgds-card/flash/eternalos/ goes into the
#    FAT partition (label ROCKNIX, /flash), $OUT/rgds-card/storage/eternalos/ into /storage (system-arm64.img is copied there by tools/rgds-card.sh).
#    eternalos/boot.scr + eternalos/tryboot.sh: the one-shot (devices/rgds.md). Nothing here changes ROCKNIX's own files; tryboot.sh does, on the device, later.
C=$OUT/rgds-card; [ -d "$C" ] && find "${C:?}" -mindepth 1 -delete; mkdir -p "$C/flash/eternalos" "$C/storage/eternalos"
cp -a "$P/piece/Image" "$P/piece/initrd.img" "$P/piece/devpack.sqfs" "$P/piece/dtb" "$P/piece/kver" "$P/piece/eternalos-boot.conf" "$C/flash/eternalos/"
mkimage -A arm64 -O linux -T script -C none -n eternalos-rocknix -d "$D/boot-rocknix.cmd" "$C/flash/eternalos/boot.scr" >/dev/null; cp "$D/tryboot.sh" "$C/flash/eternalos/"
find "${P:?}" -mindepth 1 -delete; ls -l "$OUT"/boot-rgds.img "$OUT"/esp-rgds.img "$OUT"/uboot-rgds.bin
