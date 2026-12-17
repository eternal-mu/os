#!/bin/bash
# Runs INSIDE the retroarch builder container: /src/<name> (bind, pinned checkouts), /out (bind), /ctx/pins/*.pin. Cross-compiles for aarch64.
set -euo pipefail
J=${1:-8}
T=aarch64-linux-gnu
export CROSS_COMPILE=$T- CC="ccache $T-gcc" CXX="ccache $T-g++" AR=$T-ar STRIP=$T-strip RANLIB=$T-ranlib
export PKG_CONFIG_LIBDIR=/usr/lib/$T/pkgconfig:/usr/share/pkgconfig PKG_CONFIG_SYSROOT_DIR=/
export PKG_CONFIG=$T-pkg-config
git config --global --add safe.directory '*'
mkdir -p /out/cores /out/log
cat > /tmp/toolchain.cmake <<EOF
set(CMAKE_SYSTEM_NAME Linux)
set(CMAKE_SYSTEM_PROCESSOR aarch64)
set(CMAKE_C_COMPILER $T-gcc)
set(CMAKE_CXX_COMPILER $T-g++)
set(CMAKE_FIND_ROOT_PATH /usr/$T /usr/lib/$T)
set(CMAKE_C_COMPILER_LAUNCHER ccache)
set(CMAKE_CXX_COMPILER_LAUNCHER ccache)
EOF

if [ "${FRONTEND:-1}" = 1 ]; then
  echo "== retroarch"
  cd /src/retroarch
  git clean -fdxq
  # Wayland + EGL/GLES only: the device runs sway; no X11, no Vulkan, no Qt, no network features of the frontend, no online updater, no menu
  # (its menu driver is null; EternalOS draws the bottom panel itself).
  ./configure --enable-wayland --enable-egl --enable-opengles --enable-opengles3 --enable-alsa --enable-pulse --enable-udev --enable-sdl2 \
    --disable-x11 --disable-vulkan --disable-qt --disable-discord --disable-materialui --disable-xmb --disable-ozone --disable-rgui \
    --disable-online_updater --disable-update_assets --disable-update_cores --disable-networking --disable-cdrom --disable-ssl \
    --disable-opengl1 --disable-opengl_core --disable-ffmpeg --disable-v4l2 --disable-jack --disable-oss --disable-sdl --disable-thread_storage > /out/log/retroarch-configure.log 2>&1 || { tail -30 /out/log/retroarch-configure.log; exit 1; }
  make -j"$J" > /out/log/retroarch-make.log 2>&1 || { tail -40 /out/log/retroarch-make.log; exit 1; }
  $STRIP -s -o /out/retroarch retroarch
fi

for p in /ctx/pins/*.pin; do
  n=$(basename "$p" .pin)
  case ",${CORES:-}," in *",$n,"*) ;; *) continue;; esac
  echo "== core $n"
  unset install target deps; . "$p"   # repo commit licence submodules build dir args out [install: the installed file name when it differs from the built one] [deps: the dependency pins in /ctx/deps/<deps>]
  cd "/src/$n/$dir"; git clean -fdxq
  if [ "$build" = make ]; then
    eval make -j"$J" $args CC="'$CC'" CXX="'$CXX'" > /out/log/$n.log 2>&1 || { echo "core $n FAILED"; tail -25 /out/log/$n.log; exit 1; }
    f=$(realpath "$out")
  else
    mkdir -p /tmp/b-$n; cd /tmp/b-$n
    if [ -n "${deps:-}" ]; then   # FetchContent finds each pinned dependency already in <build>/_deps/<name>-src and fetches nothing (FULLY_DISCONNECTED)
      mkdir -p _deps; args="$args -DFETCHCONTENT_FULLY_DISCONNECTED=ON"
      for dp in /ctx/deps/$deps/*.pin; do d=$(basename "$dp" .pin); [ -e "_deps/$d-src" ] || ln -s "/src/$n-deps-$d" "_deps/$d-src"; done
    fi
    eval cmake -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_TOOLCHAIN_FILE=/tmp/toolchain.cmake $args "/src/$n/$dir" > /out/log/$n.log 2>&1 || { echo "core $n FAILED (cmake)"; tail -25 /out/log/$n.log; exit 1; }
    ninja -j"$J" ${target:-} >> /out/log/$n.log 2>&1 || { echo "core $n FAILED"; tail -25 /out/log/$n.log; exit 1; }
    f=$(realpath "$(find . -name "$(basename "$out")" | head -1)")
  fi
  $STRIP -s -o "/out/cores/${install:-$(basename "$f")}" "$f"
done

# PPSSPP's libretro port reads its assets from <system dir>/PPSSPP; stage the ones listed in retroarch/ppsspp-assets.txt (image/build-system.sh installs out/system)
case ",${CORES:-}," in *",ppsspp,"*)
  find /out/system/PPSSPP -mindepth 1 -delete 2>/dev/null || true; mkdir -p /out/system/PPSSPP
  while IFS= read -r e; do case "$e" in ''|'#'*) continue;; esac
    mkdir -p "/out/system/PPSSPP/$(dirname "$e")"; cp -r "/src/ppsspp/assets/$e" "/out/system/PPSSPP/$e"
  done < /ctx/ppsspp-assets.txt;; esac

# every binary must be aarch64; the NEEDED libraries map to the Debian packages the image has to install (checked by image/build-system.sh)
fail=0
for b in /out/retroarch /out/cores/*.so; do [ -f "$b" ] || continue
  file -b "$b" | grep -q 'ARM aarch64' || { echo "NOT aarch64: $b"; fail=1; }; done
[ $fail = 0 ] || exit 1
: > /out/runtime-packages.txt
for b in /out/retroarch /out/cores/*.so; do [ -f "$b" ] || continue
  $T-readelf -d "$b" | sed -n 's/.*Shared library: \[\(.*\)\]/\1/p'; done | sort -u | while read -r so; do
  f=$(ls /usr/lib/$T/$so /lib/$T/$so 2>/dev/null | head -1 || true); [ -n "$f" ] && dpkg -S "$(realpath "$f")" 2>/dev/null | cut -d: -f1 | sed 's/:arm64//' || true
done | sort -u > /out/runtime-packages.txt
{ for b in /out/retroarch /out/cores/*.so; do [ -f "$b" ] && echo "$(basename "$b"): $(file -b "$b" | cut -d, -f1-2)"; done; } | tee /out/BINARIES.txt
