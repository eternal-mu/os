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
mkdir -p "$L/etc/eternalos"; python3 "$REPO/devices/rgds/card/ota-config.py" "$REPO/devices/rgds/ota.json" "$REPO/devices/rgds/card/bootctl.json" "$L/etc/eternalos/ota.json"; cp "$REPO/devices/rgds/ota-release.json" "$L/etc/eternalos/ota-release.json"
