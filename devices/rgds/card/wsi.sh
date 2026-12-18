#!/bin/bash
# Step 5b: the Vulkan window-system-integration layer (libVkLayer_window_system_integration.so + its implicit-layer json), built from the pinned upstream ARM source
# (vulkan-wsi-layer, MIT, pins.txt `vulkan-wsi-layer`). libmali's Vulkan has no Wayland surface support of its own: this layer gives it VK_KHR_wayland_surface / swapchains, which Azahar needs.
# Same build options as ROCKNIX uses for RK3566 (Wayland only, dma-buf heap allocator "system", FIFO presentation thread), but the source is ARM's, never a ROCKNIX binary.
# The pinned source is built with a newer GCC than ARM tests: its -Werror trips on one maybe-uninitialized warning (wsialloc_helpers.c), so that one warning is not an error.
# Vulkan headers: the pinned Khronos tag (the layer needs VK_EXT_present_timing; the builder image's Debian 13 headers are older).
# Always built (MIT, no non-free parts). Output: $BUILD/wsi-out/{usr/lib/eternalos-gpu/libVkLayer_window_system_integration.so, etc/vulkan/implicit_layer.d/*.json, licences/Vulkan-WSI-layer-MIT.txt}
. "$(dirname "$0")/lib.sh"
R=$BUILD/wsi-out; W=$BUILD/wsi; clean_dir "$R"; clean_dir "$W"
mkdir -p "$W/vkh"; tar -xzf "$(cached vulkan-headers)" -C "$W/vkh"; VKH=$(echo "$W"/vkh/Vulkan-Headers-*)/include; [ -f "$VKH/vulkan/vulkan_core.h" ] || die "no Vulkan headers in the pinned tarball"
tar -xzf "$(cached vulkan-wsi-layer)" -C "$W"; S=$(echo "$W"/vulkan-wsi-layer-*); [ -f "$S/CMakeLists.txt" ] || die "no vulkan-wsi-layer source in the pinned tarball"
# patches/wsi/*.patch (the layer wants zwp_linux_explicit_synchronization_v1, which sway 1.10 / wlroots 0.18 lacks: surface creation failed with ErrorOutOfHostMemory)
for p in "$CARD_DIR"/patches/wsi/*.patch; do [ -f "$p" ] || die "no wsi patches in $CARD_DIR/patches/wsi"; log "patch $(basename "$p")"; patch -p1 -d "$S" --no-backup-if-mismatch -i "$p" >/dev/null || die "wsi patch $(basename "$p") does not apply"; done
log "cmake"
# x86 builder: cross compile (the arm64 -dev packages are in the Dockerfile; wayland-scanner stays the host's). Native arm64 builders (the Mac) add nothing.
XC=(); if [ -n "$CROSS" ]; then export PKG_CONFIG_LIBDIR=/usr/lib/aarch64-linux-gnu/pkgconfig:/usr/share/pkgconfig
  XC=(-DCMAKE_SYSTEM_NAME=Linux -DCMAKE_SYSTEM_PROCESSOR=aarch64 "-DCMAKE_C_COMPILER=${CROSS}gcc" "-DCMAKE_CXX_COMPILER=${CROSS}g++"); fi
cmake -S "$S" -B "$W/b" "${XC[@]}" -DCMAKE_BUILD_TYPE=${WSI_BUILD_TYPE:-Release} -DCMAKE_POLICY_VERSION_MINIMUM=3.5 "-DCMAKE_C_FLAGS=-Wno-error=maybe-uninitialized" "-DCMAKE_CXX_FLAGS=-Wno-error=maybe-uninitialized" "-DVULKAN_CXX_INCLUDE=$VKH" -DKERNEL_HEADER_DIR=/usr/include \
  -DBUILD_WSI_WAYLAND=ON -DBUILD_WSI_HEADLESS=OFF -DBUILD_WSI_DISPLAY=OFF -DBUILD_WSI_X11=OFF \
  -DSELECT_EXTERNAL_ALLOCATOR=dma_buf_heaps -DWSIALLOC_MEMORY_HEAP_NAME=system -DENABLE_WAYLAND_FIFO_PRESENTATION_THREAD=ON >"$W/cmake.log" 2>&1 || { tail -20 "$W/cmake.log"; die "cmake configure failed"; }
cmake --build "$W/b" -j"$JOBS" >>"$W/cmake.log" 2>&1 || { tail -20 "$W/cmake.log"; die "wsi layer build failed"; }
SO=$(find "$W/b" -name libVkLayer_window_system_integration.so | head -1); JS=$(find "$W/b" -name VkLayer_window_system_integration.json | head -1)
[ -n "$SO" ] && [ -n "$JS" ] || { ls "$W/b"; die "libVkLayer_window_system_integration.so or its json was not produced"; }
D=$R/usr/lib/eternalos-gpu; J=$R/etc/vulkan/implicit_layer.d; mkdir -p "$D" "$J" "$R/licences"
cp "$SO" "$D/"; cp "$JS" "$J/"
# the generated json says "./libVk...so" (relative to the json's own directory): point it at the installed library, so the loader needs no library path for it
sed -i 's#"library_path": *"[^"]*"#"library_path": "/usr/lib/eternalos-gpu/libVkLayer_window_system_integration.so"#' "$J/VkLayer_window_system_integration.json"
cp "$S/LICENSE" "$R/licences/Vulkan-WSI-layer-MIT.txt"
log "checks"
file "$D/libVkLayer_window_system_integration.so" | grep -q 'ARM aarch64' || die "the layer is not an aarch64 ELF: $(file "$D/libVkLayer_window_system_integration.so")"
grep -q 'SPDX-License-Identifier: MIT' "$R/licences/Vulkan-WSI-layer-MIT.txt" || die "the layer's LICENSE is not the MIT text"
grep -q '"library_path": "/usr/lib/eternalos-gpu/libVkLayer_window_system_integration.so"' "$J/VkLayer_window_system_integration.json" || die "the layer json does not name the installed library"
grep -aq 'VK_KHR_wayland_surface' "$D/libVkLayer_window_system_integration.so" || die "the layer was built without Wayland support (no VK_KHR_wayland_surface)"
log "wsi layer: $(du -h "$D/libVkLayer_window_system_integration.so" | cut -f1), $(basename "$S")"
find "${W:?}" -mindepth 1 -delete
