#!/bin/bash
# Runs INSIDE the builder container: /src/<pin name> (pinned checkouts), /out. Cross-compiles the mupen64plus core, its plugins and the console frontend for aarch64.
set -euo pipefail
J=${1:-8}
T=aarch64-linux-gnu
export PKG_CONFIG_LIBDIR=/usr/lib/$T/pkgconfig:/usr/share/pkgconfig PKG_CONFIG_SYSROOT_DIR=/ PKG_CONFIG=$T-pkg-config
export SDL_CONFIG=/usr/bin/sdl2-config
git config --global --add safe.directory '*'
find /out -mindepth 1 -delete; mkdir -p /out/lib /out/plugins /out/data /out/log
# one make line for every component: aarch64 toolchain, no install step (the files are copied below), GLES for the rice video plugin
MK="make -j$J HOST_CPU=aarch64 CC=$T-gcc CXX=$T-g++ LD=$T-g++ PKG_CONFIG=$PKG_CONFIG PIE=1 V=0 APIDIR=/src/core/src/api"
b() { # name subdir [extra make args...]: build one component, log to /out/log
  local n=$1 sd=$2; shift 2
  echo "== $n"
  ( cd "/src/$n/$sd"; git clean -fdxq; $MK "$@" all ) > /out/log/$n.log 2>&1 || { echo "$n FAILED"; tail -25 /out/log/$n.log; exit 1; }
}
b core projects/unix OSD=0 VULKAN=0
b audio-sdl projects/unix
b input-sdl projects/unix
b rsp-hle projects/unix
b video-rice projects/unix USE_GLES=1
b ui-console projects/unix COREDIR=/opt/mupen64plus/lib/ PLUGINDIR=/opt/mupen64plus/plugins/ SHAREDIR=/opt/mupen64plus/data/
cp -L /src/core/projects/unix/libmupen64plus.so.2.0.0 /out/lib/libmupen64plus.so.2
for n in audio-sdl input-sdl rsp-hle video-rice; do cp -L /src/$n/projects/unix/mupen64plus-*.so /out/plugins/; done
cp /src/ui-console/projects/unix/mupen64plus /out/mupen64plus
cp /src/core/data/mupen64plus.ini /out/data/; cp /src/input-sdl/data/InputAutoCfg.ini /out/data/; cp /src/video-rice/data/RiceVideoLinux.ini /out/data/
for f in /out/mupen64plus /out/lib/*.so.2 /out/plugins/*.so; do $T-strip -s "$f"; done
fail=0; for b in /out/mupen64plus /out/lib/*.so.2 /out/plugins/*.so; do file -b "$b" | grep -q 'ARM aarch64' || { echo "NOT aarch64: $b"; fail=1; }; done
[ $fail = 0 ] || exit 1
for b in /out/mupen64plus /out/lib/*.so.2 /out/plugins/*.so; do $T-readelf -d "$b" | sed -n 's/.*Shared library: \[\(.*\)\]/\1/p'; done | sort -u | while read -r so; do
  f=$(ls /usr/lib/$T/$so /lib/$T/$so 2>/dev/null | head -1 || true); [ -n "$f" ] && dpkg -S "$(realpath "$f")" 2>/dev/null | cut -d: -f1 | sed 's/:arm64//' || true
done | sort -u > /out/runtime-packages.txt
{ for b in /out/mupen64plus /out/lib/*.so.2 /out/plugins/*.so; do echo "$(basename "$b"): $(file -b "$b" | cut -d, -f1-2)"; done; } | tee /out/BINARIES.txt
