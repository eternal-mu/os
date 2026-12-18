#!/bin/bash
# runs INSIDE the dsperate builder container: /src (bind), /build (bind), /out (bind). Builds the SDL frontend (`dsperate`) for aarch64 (-mcpu=cortex-a55, the RG DS's cores), stripped.
# The SDL fix (docs/performance.md 8.1): CMake's pkg_check_modules / find_package never saw the arm64 SDL2 under the toolchain file's find-root, so point both at the arm64 trees.
set -euo pipefail
J=${1:-8}
export PKG_CONFIG_LIBDIR=/usr/lib/aarch64-linux-gnu/pkgconfig:/usr/share/pkgconfig PKG_CONFIG_SYSROOT_DIR=
cd /build
[ -f build.ninja ] || cmake -S /src -B /build -G Ninja -DCMAKE_TOOLCHAIN_FILE=/src/cmake/aarch64-linux-gnu.cmake -DCMAKE_BUILD_TYPE=Release \
    -DCMAKE_FIND_ROOT_PATH="/usr/aarch64-linux-gnu;/usr/lib/aarch64-linux-gnu;/usr" -DCMAKE_C_FLAGS=-mcpu=cortex-a55 -DCMAKE_CXX_FLAGS=-mcpu=cortex-a55 \
    -DDSPERATE_TESTS=OFF -DDSPERATE_HEADLESS=OFF
ninja -j"$J" dsperate
bin=$(find /build -maxdepth 4 -type f -name dsperate -perm -u+x | head -1)
[ -n "$bin" ] || { echo "dsperate: the SDL frontend did not link (is SDL2 found for arm64?)" >&2; exit 1; }
aarch64-linux-gnu-strip -s -o /out/dsperate "$bin"
# Runtime packages: what the binary links (NEEDED) plus what SDL2 opens at run time (Wayland, EGL/GBM, Vulkan, ALSA), as arm64 package names, for the image's package list.
{ aarch64-linux-gnu-readelf -d /out/dsperate | sed -n 's/.*Shared library: \[\(.*\)\]/\1/p'
  printf '%s\n' libwayland-client.so.0 libwayland-egl.so.1 libEGL.so.1 libgbm.so.1 libvulkan.so.1 libasound.so.2 libdrm.so.2; } | sort -u \
  | while read -r so; do f=$(find /usr/lib/aarch64-linux-gnu -name "$so" | head -1); [ -z "$f" ] || dpkg -S "$f" 2>/dev/null | cut -d: -f1; done | sort -u > /out/runtime-packages.txt
ls -la /out/dsperate; wc -l /out/runtime-packages.txt
