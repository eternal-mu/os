#!/bin/bash
# Step 5: libmali g29p1 (Mali-G52 userspace, Arm EULA LES-PRE-20769) from the pinned JeffyCN mirror, built the way ROCKNIX builds it for RK3566
# (meson, -Dwrappers=true, platform "" = Vulkan with the window-system-integration layer, two ROCKNIX patches), then packed into $BUILD/gpu-out/usr/lib/eternalos-gpu.
# NONFREE=0 skips this step and prints what is missing. The EULA text goes next to the libraries (clause 1.2: ship the licence and the notices).
. "$(dirname "$0")/lib.sh"
R=$BUILD/gpu-out; W=$BUILD/gpu; clean_dir "$R"; clean_dir "$W"
if [ "$NONFREE" != 1 ]; then log "NONFREE=0: libmali not built. Missing from the image: usr/lib/eternalos-gpu/{libmali.so.1,libMaliVulkan.so.1,...}, usr/share/licenses/libmali/LES-PRE-20769.txt. The RG DS has no working Vulkan (Azahar) without it."; exit 0; fi
unzip -q "$(cached libmali)" -d "$W/z"; S=$(echo "$W"/z/mirrors-*); mv "$S"/* "$W/"; find "${W:?}/z" -mindepth 1 -delete; rmdir "$W/z"
ln -s lib "$W/optimize_3"
for p in 001-map-loader-gap-at-runtime.patch next.patch; do
  f=$(rocknix projects/ROCKNIX/packages/graphics/libmali/patches/next/$p)
  patch -d "$W" -p1 --dry-run -s < "$f" >/dev/null 2>&1 || die "libmali patch $p does not apply"; patch -d "$W" -p1 -s < "$f" >/dev/null; done
log "meson"
meson setup "$W/b" "$W" --prefix=/usr --libdir=lib -Darch=aarch64 -Dgpu=bifrost-g52 -Dversion=g29p1 -Dplatform= -Dkhr-header=false -Dvendor-package=true -Dhooks=true -Dwrappers=true >"$W/meson.log" 2>&1 || { tail -20 "$W/meson.log"; die "meson setup failed"; }
DESTDIR="$W/inst" ninja -C "$W/b" install >>"$W/meson.log" 2>&1 || { tail -20 "$W/meson.log"; die "ninja install failed"; }
I=$W/inst/usr
[ -f "$I/lib/mali/libMaliVulkan.so.1" ] && mv "$I"/lib/mali/libMaliVulkan.* "$I/lib/"
for lib in "$I"/lib/mali/lib*.so.*; do [ -e "$lib" ] && patchelf --add-needed libmali-hook.so.1 "$lib"; done
[ -e "$I/lib/libmali-hook.so.1" ] && patchelf --add-needed libmali.so.1 "$I/lib/libmali-hook.so.1"
D=$R/usr/lib/eternalos-gpu; mkdir -p "$D" "$R/usr/share/licenses/libmali"
cp -a "$I"/lib/libmali* "$I"/lib/libMali* "$D/" 2>/dev/null || true
[ -d "$I/lib/mali" ] && cp -a "$I/lib/mali" "$D/mali"
cp "$W/END_USER_LICENCE_AGREEMENT.txt" "$R/usr/share/licenses/libmali/LES-PRE-20769.txt"
# the window-system-integration layer shipped in the same mirror commit (Vulkan on Wayland)
[ -f "$W/data/vulkan/lib/aarch64/libVkLayer_window_system_integration.so" ] && cp "$W/data/vulkan/lib/aarch64/libVkLayer_window_system_integration.so" "$D/"
log "checks"
[ -e "$D/libmali.so.1" ] && [ -e "$D/libMaliVulkan.so.1" ] || { ls -la "$D"; die "libmali.so.1 / libMaliVulkan.so.1 missing"; }
grep -q 'LES-PRE-20769' "$R/usr/share/licenses/libmali/LES-PRE-20769.txt" && grep -q 'MALI USERSPACE DRIVER' "$R/usr/share/licenses/libmali/LES-PRE-20769.txt" || die "EULA text is not the Arm EULA"
# libMaliVulkan.so.1 is the ICD trampoline: it NEEDs libmali.so.1, which exports the loader interface
readelf -d "$D/libMaliVulkan.so.1" > "$W/vk.dyn"; grep -q 'libmali.so.1' "$W/vk.dyn" || die "libMaliVulkan.so.1 does not need libmali.so.1"
readelf --dyn-syms -W "$D/libmali.so.1" > "$W/mali.syms"; grep -q ' vk_icdNegotiateLoaderICDInterfaceVersion' "$W/mali.syms" || die "libmali.so.1 exports no Vulkan ICD entry point"
log "NEEDED of libMaliVulkan.so.1: $(readelf -d "$D/libMaliVulkan.so.1" | sed -n 's/.*NEEDED.*\[\(.*\)\]/\1/p' | paste -sd' ')"
du -sh "$D" | cut -f1 | sed 's/^/[gpu.sh] eternalos-gpu: /'
find "${W:?}" -mindepth 1 -delete
