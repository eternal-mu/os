#!/bin/bash
# The RG DS device layer: what the devpack of EVERY RG DS image carries, written into a layer directory that make_devpack (image/boot-lib.sh) turns into devpack.sqfs.
# ONE source for both builds, so the shipped card and the bench path cannot drift apart again (rc3, 2026-12-17: the card build had only part of this and would not have reached HOME):
#   devices/rgds/card/assemble.sh   -> install.sh LAYER             the release card
#   devices/rgds/boot/build.sh      -> install.sh LAYER --bench     the ROCKNIX-hosted bench build: the same layer plus the bench pieces below
# usage: install.sh LAYER_DIR [--bench]
#
# Release layer (this script + the static files under devices/rgds/layer/etc/, copied as they are):
#   etc/eternalos/device.json            the RG DS profile (the shared image carries the qemu-vm one)
#   etc/eternalos/screens.json, sway.conf, splash-{top,bottom}.png   screens map (touch by I2C path); sway's background is plain #0B0814 (see below)
#   etc/eternalos/splash.conf            DSI-2 top / DSI-1 bottom: firstframe reads it, HOME draws the marker, A/B health confirms the slot (without it the boot is never confirmed and boot.cmd falls back to the empty slot b after 3 boots)
#   etc/eternalos/azahar.env, pre-azahar, etc/eternalos/clear-shader-flag.sh   Azahar gets the Mali Vulkan libraries only; a stale "shader cache load crashed" marker is cleared before each start
#   etc/systemd/system/kiosk.service.d/gpu.conf   sway gets the Mali EGL/GBM (usr/lib/eternalos-gpu/egl first in LD_LIBRARY_PATH): sway on llvmpipe crashed when Azahar's first buffer arrived
#   etc/tmpfiles.d/eternalos-{roots,runtime,dmaheap,console}.conf   Connect roots on /data, /run/eternalos + /data/crash, /dev/dma_heap/system 0660 (libmali), console name
#   etc/modprobe.d/eternalos-gpu.conf, etc/modules-load.d/eternalos-gpu.conf   panfrost blacklisted, mali_kbase loaded
#   etc/vulkan/icd.d/mali.json, usr/lib/eternalos-gpu/egl/{libEGL.so.1,libGLESv2.so.2,libgbm.so.1}   the libmali ICD and the sway-only links into libmali.so.1
#   etc/systemd/system.conf.d/eternalos-watchdog.conf   systemd takes over the watchdog the initramfs armed (eternalos.wdt=1 on the command line): a hang or panic resets the card
#   etc/systemd/system-sleep/eternalos-watchdog (+ eternalos-watchdog-ensure.{service,timer})   closes that watchdog before suspend and reopens it after resume (a sleep longer than 60 s must not reset the card)
#   etc/eternalos/device; eternalos-splash.service masked
# Not here, because each build brings its own: libmali + kernel modules + firmware (card: gpu.sh/kernel.sh/firmware.sh; bench: ROCKNIX's), the Vulkan WSI layer (.so + json; card: wsi.sh, built from
# upstream ARM source; bench: ROCKNIX's copy, which must never ship), etc/eternalos/ota.json (card: A/B block; bench: the test host).
# Bench only (--bench; never in the release card): USB gadget + ssh (eternalos-usbnet), the rescue listener, the ROCKNIX Azahar state copy, selftests, bench mute / ssh host key / failsafe / report,
# the core-dump hook (+ LimitCORE), the NetworkManager rule for usb0.
set -euo pipefail
HERE=${HERE:-$(cd "$(dirname "$0")/../../.." && pwd)}
D=$HERE/devices/rgds/boot; LAYERSRC=$HERE/devices/rgds/layer
L=${1:?usage: install.sh LAYER_DIR [--bench]}; BENCH=0; [ "${2:-}" = --bench ] && BENCH=1
mkdir -p "$L/etc" "$L/usr/lib/eternalos-gpu/egl" "$L/etc/eternalos" "$L/etc/eternalos" "$L/etc/systemd/system"
cp -a "$LAYERSRC/etc/." "$L/etc/"
echo rgds > "$L/etc/eternalos/device"
# sway (wlroots GLES2 on gbm) needs an EGL/GBM that talks to the Mali kernel driver: Mesa's has no GPU here (panfrost is blacklisted) and falls back to llvmpipe, which crashed sway
# when Azahar's first buffer arrived. libmali.so.1 is its own EGL + GLESv2 + GBM; these links live in their own dir that only sway's library path starts with (Azahar keeps
# /usr/lib/eternalos-gpu alone via azahar.env: Vulkan through libmali, Qt and the rest from the system)
for n in libEGL.so.1 libGLESv2.so.2 libgbm.so.1; do ln -sf ../libmali.so.1 "$L/usr/lib/eternalos-gpu/egl/$n"; done
# screens map (matches touch by I2C path) and sway.conf
python3 "$HERE/tools/screens_conf.py" "$HERE/devices/rgds.screens.toml" "$L"
# kiosk.service drop-in (static, etc/systemd/system/kiosk.service.d/gpu.conf): the base unit's "StartLimitIntervalSec=0   # comment" line does not parse (systemd has no trailing comments), so the
# default start limit (5 in 10 s) would end a crash loop in a black screen: set it here; the base ExecStopPost pkill dies with "Failed to set up PAM session" under User=kiosk: run it as root (+);
# /data/kiosk.env (optional, over ssh) can override any of this without a rebuild (e.g. WLR_RENDERER_ALLOW_SOFTWARE=1)
# the Connect roots on the data partition (games, music, transfer, system, art, themes, screenshots): Connect writes fail with "root directory missing" without them (roots-tmpfiles.py)
python3 "$D/roots-tmpfiles.py" "$HERE/devices/rgds/device.json" > "$L/etc/tmpfiles.d/eternalos-roots.conf"
# /dev/dma_heap/system is root-only (0600) by default: without eternalos-dmaheap.conf the kiosk user's vkCreateDevice fails (ErrorOutOfHostMemory). /run/eternalos (eternalos-runtime.conf): runtime dir of the
# fade script / splash hand-over / sysbridge helpers; the splash unit that owns it via RuntimeDirectory= is masked below and the kiosk user cannot mkdir under /run, so without it the fade script never
# ran and every window stayed at opacity 0 (black).
# sway's background is /usr/share/eternalos/splash-{top,bottom}.png; the shared build only renders them on the Mac (tools/splash_render.py needs rsvg-convert + PIL, not in the builder):
# plain #0B0814 panels (the splash colour, no mark) so sway has no config error and no swaynag bar. The devpack only overlays /etc and three /usr/lib dirs, so they live in
# /etc/eternalos and the generated sway.conf is pointed at them
python3 - "$L/etc/eternalos" <<'PY'
import sys, zlib, struct
def png(w, h, rgb):
    raw = b''.join(b'\x00' + bytes(rgb) * w for _ in range(h))
    def ch(t, d): return struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d) & 0xffffffff)
    return b'\x89PNG\r\n\x1a\n' + ch(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0)) + ch(b'IDAT', zlib.compress(raw, 9)) + ch(b'IEND', b'')
for n in ('top', 'bottom'): open(sys.argv[1] + '/splash-' + n + '.png', 'wb').write(png(640, 480, (0x0B, 0x08, 0x14)))
PY
sed 's#/usr/share/eternalos/splash-#/etc/eternalos/splash-#' "$L/etc/eternalos/sway.conf" > "$L/etc/eternalos/sway.conf.new" && mv "$L/etc/eternalos/sway.conf.new" "$L/etc/eternalos/sway.conf"
# splash.conf (static): firstframe (HOME-drawn marker -> OTA boot health) reads the first word as the grim output: the RG DS panels are DSI-2 (top) and DSI-1 (bottom), not the qemu Virtual-1.
# The splash service stays masked; only firstframe reads this file. On a device HOME draws about 2800 non-black bytes at 6 % scale on DSI-2.
ln -sf /dev/null "$L/etc/systemd/system/eternalos-splash.service"   # masked on purpose: the shared image carries stage/splash (qemu two-head splash.conf), but nobody has driven it on this panel pair's DRM yet
# Azahar is started by eternalos-mode (sway conf: eternalos-boot -> eternalos-mode --boot -> swaymsg exec eternalos-azahar dual). The shared /usr/local/bin/eternalos-azahar sources /etc/eternalos/azahar.env and runs
# /etc/eternalos/pre-azahar when they exist: this is where the RG DS layer says what its Azahar needs (static files)
#  - azahar.env: the Mali Vulkan libraries only (/usr/lib/eternalos-gpu; the sway-only EGL/GBM dir stays out of its path), then /data/azahar.env (experiments, written over ssh)
#  - pre-azahar: clear a stale "shader cache load crashed" marker before every start (no "Shader Cache Crash" dialog)
cp "$D/eternalos-clear-shader-flag.sh" "$L/etc/eternalos/clear-shader-flag.sh"; chmod 755 "$L/etc/eternalos/clear-shader-flag.sh" "$L/etc/eternalos/pre-azahar"
# Device profile: the shared image ships the generic one as /etc/eternalos/device.json (About said "Device: qemu-vm", fake battery, mixer card "Intel"); the devpack's /etc
# overlays it with the RG DS profile. The system keys (daemon, key profiles, logind power key) ride in the shared image (image/build-system.sh).
cp "$HERE/devices/rgds/device.json" "$L/etc/eternalos/device.json"
[ "$BENCH" = 1 ] || exit 0

# ---------------------------------------------------------------------------------------------------- bench only (never in the release card)
# File mode has no exFAT ETERNALOS volume: /storage/eternalos is a directory on ROCKNIX's ext4 /storage (bind-mounted), so first boot's files check must not demand a mount point
# (without this: "Card storage not ready", fulltest.17). The release card keeps the strict default: its volume is a real mount.
printf '{"storage": {"path": "/storage/eternalos", "need_mount": false}}\n' > "$L/etc/eternalos/firstboot.json"
mkdir -p "$L/etc/systemd/system/multi-user.target.wants"
# USB network + ssh + boot_ok for file mode (same gadget as ROCKNIX's /usr/bin/usbgadget: NCM, 1d6b:0104, 169.254.170.2/16 + fe80::2, udhcpd for the host),
# so the bench lease and `ssh rgds-rocknix` reach our image the same way. Root login by key only; keys = ROCKNIX's /storage/.ssh/authorized_keys.
mkdir -p "$L/etc/eternalos" "$L/etc/systemd/system/multi-user.target.wants"
cp "$D/eternalos-usbnet.sh" "$L/etc/eternalos/usbnet.sh"; chmod 755 "$L/etc/eternalos/usbnet.sh"
printf '[Unit]\nDescription=EternalOS USB network gadget, ssh, boot_ok mark\nAfter=local-fs.target\n[Service]\nType=simple\nExecStart=/etc/eternalos/usbnet.sh\nRestart=no\n[Install]\nWantedBy=multi-user.target\n' > "$L/etc/systemd/system/eternalos-usbnet.service"
# rescue listener (sysbridge/rescue.py, stage/overlay/etc/systemd/system/eternalos-rescue.service): status/logs/reboot over the USB link on port 2222 in EVERY mode, even with
# sysbridge, the kiosk or eternalos-ssh dead. The devpack carries its own copy (and the scrubber it imports) so an older shared system image cannot leave a boot without it.
mkdir -p "$L/etc/eternalos/rescue"; cp "$HERE/sysbridge/rescue.py" "$HERE/sysbridge/report.py" "$HERE/sysbridge/crashwatch.py" "$L/etc/eternalos/rescue/"; chmod 755 "$L/etc/eternalos/rescue/rescue.py"
sed 's#/opt/eternalos/sysbridge/#/etc/eternalos/rescue/#' "$HERE/stage/overlay/etc/systemd/system/eternalos-rescue.service" > "$L/etc/systemd/system/eternalos-rescue.service"
ln -sf /etc/systemd/system/eternalos-rescue.service "$L/etc/systemd/system/multi-user.target.wants/eternalos-rescue.service"
cp "$D/eternalos-state.sh" "$L/etc/eternalos/state.sh"; cp "$D/eternalos-selftest.sh" "$L/etc/eternalos/selftest.sh"; chmod 755 "$L/etc/eternalos/state.sh" "$L/etc/eternalos/selftest.sh"
cp "$D/eternalos-azahar-run.sh" "$L/etc/eternalos/azahar-run.sh"; cp "$D/eternalos-corehook.sh" "$L/etc/eternalos/corehook.sh"
cp "$D/eternalos-selftest-wdt.sh" "$L/etc/eternalos/selftest-wdt.sh"; chmod 755 "$L/etc/eternalos/selftest-wdt.sh"
chmod 755 "$L/etc/eternalos/azahar-run.sh" "$L/etc/eternalos/corehook.sh"
printf '[Unit]\nDescription=EternalOS: ROCKNIX Azahar state under the kiosk user (own writable copy, ROCKNIX tree untouched)\nAfter=local-fs.target\nBefore=kiosk.service\n[Service]\nType=oneshot\nRemainAfterExit=yes\nExecStart=/etc/eternalos/state.sh\n[Install]\nWantedBy=multi-user.target\n' > "$L/etc/systemd/system/eternalos-state.service"
ln -sf /etc/systemd/system/eternalos-state.service "$L/etc/systemd/system/multi-user.target.wants/eternalos-state.service"
# cores of azahar/sway go to /etc/eternalos/corehook.sh (bench only: up to 400 MB each on /data; a release card writes none); azahar-run.sh is the older bench wrapper (kept for the bench tests)
mkdir -p "$L/etc/sysctl.d"; echo 'kernel.core_pattern=|/etc/eternalos/corehook.sh %p %e %s %t' > "$L/etc/sysctl.d/99-eternalos-core.conf"
printf '[Service]\nLimitCORE=infinity\nExecStartPre=+/etc/eternalos/state.sh own\n' > "$L/etc/systemd/system/kiosk.service.d/zz-bench-core.conf"
# the kernel's static usermode helper (/sbin/usermode-helper) is missing from the image: without it the core_pattern pipe above never starts ("pipe failed")
mkdir -p "$L/etc/eternalos/usbin"; printf '#!/bin/sh\n# the kernel runs this as "/sbin/usermode-helper <args>" and, for a script, drops the real program name: an absolute first word is that program, a core dump (pid first) is the hook\ncase $1 in /*) exec "$@";; *) exec "${USERMODE_HELPER_CORE:-/etc/eternalos/corehook.sh}" "$@";; esac\n' > "$L/etc/eternalos/usbin/usermode-helper"; chmod 755 "$L/etc/eternalos/usbin/usermode-helper"
cp "$D/eternalos-usermodehelper.sh" "$L/etc/eternalos/usermodehelper.sh"; chmod 755 "$L/etc/eternalos/usermodehelper.sh"
printf '[Unit]\nDescription=EternalOS: usermode helper for core dumps (overlay on /usr/sbin)\nAfter=local-fs.target\nBefore=sysbridge.service kiosk.service\n[Service]\nType=oneshot\nRemainAfterExit=yes\nExecStart=/etc/eternalos/usermodehelper.sh\n[Install]\nWantedBy=multi-user.target\n' > "$L/etc/systemd/system/eternalos-usermodehelper.service"
ln -sf /etc/systemd/system/eternalos-usermodehelper.service "$L/etc/systemd/system/multi-user.target.wants/eternalos-usermodehelper.service"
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
# bench hotfix overlay: files under /storage/eternalos/bench-overlay/<rel> are bound over /opt/eternalos/<rel> before sysbridge and the kiosk read them (a fix on a bench card until the next image)
cp "$D/eternalos-bench-overlay.sh" "$L/etc/eternalos/bench-overlay.sh"; chmod 755 "$L/etc/eternalos/bench-overlay.sh"
printf '[Unit]\nDescription=EternalOS: bench hotfix overlay (/storage/eternalos/bench-overlay over /opt/eternalos)\nAfter=local-fs.target\nBefore=sysbridge.service kiosk.service eternalos-state.service\n[Service]\nType=oneshot\nRemainAfterExit=yes\nExecStart=/etc/eternalos/bench-overlay.sh\n[Install]\nWantedBy=multi-user.target\n' > "$L/etc/systemd/system/eternalos-bench-overlay.service"
ln -sf /etc/systemd/system/eternalos-bench-overlay.service "$L/etc/systemd/system/multi-user.target.wants/eternalos-bench-overlay.service"
# the gadget interface is ours (eternalos-usbnet.sh sets address and dhcp): NetworkManager must not flush or reconfigure it
mkdir -p "$L/etc/NetworkManager/conf.d"; printf '[keyfile]\nunmanaged-devices=interface-name:usb0;interface-name:usb1\n' > "$L/etc/NetworkManager/conf.d/90-eternalos-usb.conf"
ln -sf /etc/systemd/system/eternalos-usbnet.service "$L/etc/systemd/system/multi-user.target.wants/eternalos-usbnet.service"
