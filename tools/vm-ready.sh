#!/bin/bash
# The Mac's shared VM harness (docs/mac.md "VM on the Mac"). One build of the system image, Azahar, melonDS, the applets and the helper binaries lives in
# $ETERNALOS_SHARED (default ~/eternalos/work/shared, under the colima mount). It is SHARED: nobody rebuilds or deletes it by hand, everything calls this script.
#   tools/vm-ready.sh                    print the shared build's source ref + input hash; rebuild only when the inputs on REF changed (lock: two callers never build at once); exit 0 when ready
#   tools/vm-ready.sh --check            only say fresh/stale (exit 0 fresh, 3 stale); never builds
#   tools/vm-ready.sh --private NAME     ready first, then make the private work dir ~/eternalos/work/NAME (APFS clones, no copy cost) and print the exports the tests need:
#                                          eval "$(tools/vm-ready.sh --private mything)"      ->  ETERNALOS_WORK DISK SHOTS (+ R left to each test)
#   tools/vm-ready.sh --stamp            record the current shared contents as built from REF (after a manual build of the same inputs; never needed otherwise)
#   tools/vm-ready.sh --force            rebuild even when fresh
# Env: REF (default origin/main; the tree the build comes from), ETERNALOS_SHARED, ETERNALOS_PRIVATE (the user's own 3DS files, host/mac/env.sh), DS_FILES (DS/DSi files, tests/modes-disk.sh),
#      PRIMED_SRC (a primed Azahar user dir for the HOME-tapping tests, default $ETERNALOS_SHARED/primed), VM_BUILD_WAIT (s a caller waits for another's build, default 5400).
# "Fresh" = the git tree hashes of every input path (INPUTS below) on REF equal the stamp the last build wrote: an unrelated commit on main does not trigger a rebuild.
set -euo pipefail
HERE=$(cd "$(dirname "$0")/.." && pwd); source "$HERE/host/mac/env.sh"
SHARED=${ETERNALOS_SHARED:-$HOME/eternalos/work/shared}; REF=${REF:-origin/main}; MODE=ready; NAME=
while [ $# -gt 0 ]; do case $1 in --check) MODE=check;; --force) MODE=force;; --stamp) MODE=stamp;; --private) MODE=private; NAME=${2:?--private NAME}; shift;; *) echo "unknown $1" >&2; exit 2;; esac; shift; done
INPUTS="azahar melonds retroarch sysbridge modes games saves usbbridge ota image stage devices profiles settings-app gamescart forwarder firstboot installer third_party host/mac licences assets tests/guest tools/build-vm.sh tools/decrypt_cia.py tools/install_cias.py tools/install_app.py tools/install_applets.py tools/make_title.py tools/userdata.sh tools/screens_conf.py tools/splash_render.py"
case "$SHARED" in "$HOME"/eternalos/work/*) ;; *) echo "ETERNALOS_SHARED must sit under ~/eternalos/work (the colima mount)" >&2; exit 2;; esac
git -C "$HERE" fetch -q origin 2>/dev/null || true
inputs_hash() { for p in $INPUTS; do echo "$p $(git -C "$HERE" rev-parse -q --verify "$REF:$p" 2>/dev/null || echo none)"; done | shasum | cut -c1-16; }
WANT=$(inputs_hash); HAVE=$(cat "$SHARED/stamp" 2>/dev/null | awk '{print $1}' || true)
fresh() { [ "$WANT" = "${HAVE:-x}" ] && [ -f "$SHARED/img-out/disk-qemu-arm64.qcow2" ] && [ -f "$SHARED/out/eternalos.img" ]; }
say() { echo "vm-ready: $* (REF $REF = $(git -C "$HERE" rev-parse --short "$REF"), inputs $WANT, shared stamp ${HAVE:-none})" >&2; }

build() {
  local L=$SHARED/.lock t0=$SECONDS
  mkdir -p "$SHARED"
  until mkdir "$L" 2>/dev/null; do          # another run is building: wait for it (a dead owner's lock is taken over)
    local o; o=$(cat "$L/pid" 2>/dev/null || true)
    if [ -n "$o" ] && ! kill -0 "$o" 2>/dev/null; then find "$L" -mindepth 1 -delete; rmdir "$L" 2>/dev/null || true; continue; fi
    [ $((SECONDS - t0)) -gt "${VM_BUILD_WAIT:-5400}" ] && { echo "vm-ready: waited too long for the build by pid ${o:-?}" >&2; exit 4; }
    sleep 20
  done
  echo $$ > "$L/pid"; trap 'find "$L" -mindepth 1 -delete; rmdir "$L"' EXIT
  HAVE=$(cat "$SHARED/stamp" 2>/dev/null | awk '{print $1}' || true)
  if [ "$MODE" != force ] && fresh; then say "fresh (built by someone else meanwhile)"; return; fi
  say "rebuilding (about 25 min with warm caches, 60 first time)"
  local S=$SHARED/src; mkdir -p "$S"; find "${S:?}" -mindepth 1 -delete
  git -C "$HERE" archive "$REF" | tar -x -C "$S"
  export ETERNALOS_WORK=$SHARED ETERNALOS_AZ_VOLUME=eternalos-azahar-shared ETERNALOS_MELONDS_VOLUME=eternalos-melonds-shared R=$SHARED
  ( cd "$S"
    mkdir -p "$SHARED/primed"; [ -n "${PRIMED_SRC:-}" ] && [ -d "$PRIMED_SRC" ] && /bin/cp -c -R "$PRIMED_SRC/." "$SHARED/primed/"
    host/mac/build.sh --azahar-only                                   # azahar-out (all patches)
    melonds/build.sh && melonds/extra-libs.sh                         # melonds-out
    RA_WORK="$SHARED/retroarch" retroarch/build.sh || echo "vm-ready: retroarch build failed: the image gets none and classic-vm skips" >&2   # RetroArch + the pinned cores -> retroarch/out (optional for the image)
    mkdir -p "$SHARED/app" "$SHARED/applets-out" "$SHARED/fwd-out" "$SHARED/ewdb-out"
    settings-app/3ds/build.sh "$SHARED/app" && settings-app/nds/build.sh "$SHARED/applets-out" && gamescart/build.sh "$SHARED/applets-out"
    forwarder/build.sh "$SHARED/fwd-out" && firstboot/build.sh
    [ -x "$SHARED/ewdb-out/ewdbd-arm64" ] || third_party/ewdb/build.sh "$SHARED/ewdb-out" arm64
    host/mac/build.sh                                                 # the monolithic eternalos.img ($SHARED/out): the tests that use run.sh and the 3DS-only image
    export WORK=$SHARED/builder SSH_PORT=${SSH_PORT:-2244} OUT=$SHARED/img-out
    export AZAHAR_OUT=$SHARED/azahar-out MELONDS_OUT=$SHARED/melonds-out APP_CIA=$SHARED/app/eternalos-settings.cia EWDB_OUT=$SHARED/ewdb-out APPLETS_OUT=$SHARED/applets-out \
           FWD_OUT=$SHARED/fwd-out FIRSTBOOT_BIN=$SHARED/firstboot-build/eternalos-firstboot.stripped PRIVATE_SRC=$ETERNALOS_PRIVATE PRIMED_OUT=$SHARED/primed
    [ -x "$SHARED/retroarch/out/retroarch" ] && export RETROARCH_OUT=$SHARED/retroarch/out   # tools/build-vm.sh sync puts it at /work/retroarch-arm64, where image/build-system.sh looks
    mkdir -p "$OUT"; [ -f "$WORK/base-arm64.qcow2" ] || { mkdir -p "$WORK"; [ -f "$HOME/.cache/eternalos-build-vm/base-arm64.qcow2" ] && /bin/cp -c "$HOME/.cache/eternalos-build-vm/base-arm64.qcow2" "$WORK/"; }
    tools/build-vm.sh up && tools/build-vm.sh sync && tools/build-vm.sh run "ARCH=arm64 DEVICES=qemu-arm64 image/build-all.sh" && tools/build-vm.sh pull /work/out/ "$OUT/"
    tools/build-vm.sh down || true
  ) >> "$SHARED/build.log" 2>&1 || { echo "vm-ready: build failed, see $SHARED/build.log" >&2; exit 1; }
  echo "$WANT $(git -C "$HERE" rev-parse "$REF") $(date +%s)" > "$SHARED/stamp"; HAVE=$WANT
  say "built"
}

case $MODE in
  stamp) echo "$WANT $(git -C "$HERE" rev-parse "$REF") $(date +%s) stamped" > "$SHARED/stamp"; say stamped; exit 0;;
  check) fresh && { say fresh; exit 0; } || { say stale; exit 3; };;
  force) build;;
  *) fresh || build;;
esac
fresh || { echo "vm-ready: not ready" >&2; exit 1; }
say "ready"
if [ "$MODE" = private ]; then
  P=$HOME/eternalos/work/$NAME; mkdir -p "$P"
  for d in out img-out azahar-out melonds-out applets-out fwd-out app primed; do   # APFS clones: free until written
    [ -d "$P/$d" ] || /bin/cp -c -R "$SHARED/$d" "$P/$d"; done
  mkdir -p "$P/shots-private"; chmod 700 "$P" "$P/shots-private"
  echo "export ETERNALOS_WORK=$P DISK=$P/img-out/disk-qemu-arm64.qcow2 SHOTS=$P/shots-private"
fi
