#!/bin/bash
# Build the pinned RetroArch and the pinned libretro cores for aarch64 (the RG DS) in docker, cross-compiled on an x86_64 Linux host (no qemu).
#   retroarch/build.sh [--jobs N] [--cores a,b,c] [--no-frontend]
#   output: $RA_WORK/out/{retroarch,cores/*.so,runtime-packages.txt,CORES.txt}   (default work dir /mnt/build/eternalos-retroarch, else ~/.cache/eternalos/retroarch)
# Sources (git, at the pinned commits), ccache and the build trees stay under $RA_WORK and the docker volume eternalos-retroarch-ccache, outside the repo;
# `retroarch/build.sh --clean` removes all of them. Every binary is checked with `file` to be ARM aarch64 before the script succeeds.
# Same scheme as melonds/build-linux.sh; the pins are retroarch/PIN and retroarch/cores/*.pin.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
W=${RA_WORK:-}; [ -n "$W" ] || { [ -w /mnt/build ] && W=/mnt/build/eternalos-retroarch || W=$HOME/.cache/eternalos/retroarch; }
JOBS=$(nproc 2>/dev/null || sysctl -n hw.ncpu); CORES=""; FRONTEND=1; CLEAN=0
while [ $# -gt 0 ]; do case $1 in --jobs) JOBS=$2; shift;; --cores) CORES=$2; shift;; --no-frontend) FRONTEND=0;; --clean) CLEAN=1;; esac; shift; done
IMG=eternalos-retroarch-builder
if [ $CLEAN = 1 ]; then
  [ -d "$W" ] && docker run --rm -v "$W:/w" debian:trixie-slim sh -c 'find /w -mindepth 1 -delete' || true
  docker volume rm eternalos-retroarch-ccache >/dev/null 2>&1 || true; docker image rm $IMG >/dev/null 2>&1 || true; exit 0
fi
mkdir -p "$W/src" "$W/out" "$W/ctx"
fetch() {   # fetch NAME REPO COMMIT SUBMODULES: a shallow checkout of exactly the pinned commit
  local d="$W/src/$1"
  [ -d "$d/.git" ] || { mkdir -p "$d"; git init -q "$d"; git -C "$d" remote add origin "$2"; }
  git -C "$d" cat-file -e "$3^{commit}" 2>/dev/null || git -C "$d" fetch -q --depth 1 origin "$3"
  git -C "$d" checkout -q -f "$3"
  # the container runs as root; its build output is untracked, so a clean here keeps a rebuild honest without touching the pinned files
  [ "$4" = 1 ] && git -c protocol.file.allow=never -C "$d" submodule update -q --init --recursive --depth 1
  return 0
}
. "$HERE/PIN"
[ $FRONTEND = 1 ] && fetch retroarch "$repo" "$commit" 0
NAMES=()
for p in "$HERE"/cores/*.pin; do
  n=$(basename "$p" .pin)
  [ -z "$CORES" ] || case ",$CORES," in *",$n,"*) ;; *) continue;; esac
  ( . "$p"; fetch "$n" "$repo" "$commit" "${submodules:-0}"
    # a core whose cmake fetches its own dependencies (melonDS DS): each one pinned in deps/<deps>/<name>.pin and checked out beside it, so the build fetches nothing
    [ -z "${deps:-}" ] || for dp in "$HERE/deps/$deps"/*.pin; do ( . "$dp"; fetch "$n-deps-$(basename "$dp" .pin)" "$repo" "$commit" 0 ); done ); NAMES+=("$n")
done
cp "$HERE/container-build.sh" "$HERE/ppsspp-assets.txt" "$W/ctx/"; mkdir -p "$W/ctx/pins"; cp "$HERE"/cores/*.pin "$W/ctx/pins/"; mkdir -p "$W/ctx/deps"; cp -r "$HERE"/deps/. "$W/ctx/deps/"
docker build -q -t $IMG -f "$HERE/Dockerfile" "$HERE" >/dev/null
docker volume create eternalos-retroarch-ccache >/dev/null
docker run --rm -e CCACHE_DIR=/ccache -e FRONTEND=$FRONTEND -e CORES="$(IFS=,; echo "${NAMES[*]}")" -v "$W/src:/src" -v "$W/out:/out" -v eternalos-retroarch-ccache:/ccache \
  -v "$W/ctx:/ctx:ro" -w /src $IMG /ctx/container-build.sh "$JOBS"
