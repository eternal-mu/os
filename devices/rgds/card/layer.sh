#!/bin/bash
# The card's device layer (what becomes devpack.sqfs, mounted over the system image): the shared RG DS layer (devices/rgds/layer/install.sh, the same one the ROCKNIX-hosted dev build installs, minus its
# dev-only pieces) + this card's own kernel modules, firmware, libmali, Vulkan WSI layer, licences, storage service and A/B update config.
#   layer.sh LAYER_DIR        env: K F G WSI LIC (outputs of kernel.sh firmware.sh gpu.sh wsi.sh; licences dir), KVER, NONFREE (default 1)
# assemble.sh calls it; tests/unit/test_rgds_card_layer.py runs it on fake inputs.
. "$(dirname "$0")/lib.sh"
L=${1:?usage: layer.sh LAYER_DIR}; : "${K:?}" "${F:?}" "${G:?}" "${WSI:?}" "${LIC:?}" "${KVER:?}"
mkdir -p "$L/etc/eternalos/licences" "$L/usr/lib/modules"
# the shared RG DS layer first (device profile, splash.conf, kiosk drop-in with the Mali EGL, tmpfiles, azahar.env, blacklist, ICD, ...), then the card's own files over/next to it
"$REPO/devices/rgds/layer/install.sh" "$L"
cp -a "$K/modroot/lib/modules/$KVER" "$L/usr/lib/modules/$KVER"; rm -f "$L/usr/lib/modules/$KVER/build" "$L/usr/lib/modules/$KVER/source"
cp -a "$F/usr/lib/firmware" "$L/usr/lib/firmware"; cp "$F/usr/share/licenses/linux-firmware-realtek/LICENCE.rtlwifi-firmware.txt" "$F/usr/share/licenses/linux-firmware-realtek/WHENCE" "$L/usr/lib/firmware/"
cp -a "$REPO/devices/rgds/card/overlay/etc/." "$L/etc/"; cp "$LIC"/* "$L/etc/eternalos/licences/"
if [ "$NONFREE" = 1 ]; then
  cp -a "$G/usr/lib/eternalos-gpu/." "$L/usr/lib/eternalos-gpu/"; cp "$G/usr/share/licenses/libmali/LES-PRE-20769.txt" "$L/usr/lib/eternalos-gpu/LES-PRE-20769.txt"
fi
# Vulkan window-system-integration layer (VK_KHR_wayland_surface for libmali's Vulkan): built from upstream ARM source by wsi.sh (MIT), never ROCKNIX's copy
cp "$WSI/usr/lib/eternalos-gpu/libVkLayer_window_system_integration.so" "$L/usr/lib/eternalos-gpu/"
mkdir -p "$L/etc/vulkan/implicit_layer.d"; cp "$WSI/etc/vulkan/implicit_layer.d/VkLayer_window_system_integration.json" "$L/etc/vulkan/implicit_layer.d/"
# Updates: the shared RG DS ota.json (channels, keys, release file) with the card's A/B block (uboot: system_a/b, boot_a/b, eternalos/env.txt on the esp)
mkdir -p "$L/etc/eternalos"; python3 "$REPO/devices/rgds/card/ota-config.py" "$REPO/devices/rgds/ota.json" "$REPO/devices/rgds/card/bootctl.json" "$L/etc/eternalos/ota.json"
# The card's own release file is the version and build this card is PUBLISHED as (B1: a fixed build 1 made a fresh beta.1 card offer beta.1 to itself). A release version
# (0.1.0-beta.N, 0.1.0, 0.0.0-fulltest.N, 0.1.0-rcN) is stamped here from VERSION with the same numbers the manifest gets (ota/ci.py); a hand build (VERSION not a release) keeps the static file.
if python3 "$REPO/tools/ci-release" release-file --version "$VERSION" --rc-base "${RC_BUILD_BASE:-100}" --out "$L/etc/eternalos/ota-release.json" 2>/dev/null; then log "ota-release.json: $(cat "$L/etc/eternalos/ota-release.json")"
else cp "$REPO/devices/rgds/ota-release.json" "$L/etc/eternalos/ota-release.json"; log "NOTE VERSION '$VERSION' is not a release version: ota-release.json keeps the static dev file (build 1)"; fi
