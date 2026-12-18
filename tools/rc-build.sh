#!/bin/bash
# RG DS release candidates, two repeatable steps (docs/release-rgds.md "Release candidates"):
#
#   tools/rc-build.sh build   <rc> [--steps "s1 s2 ..."] [--dry-run] [--release] [--native]     on an ARM64 host (the Mac: colima, qemu hvf). Builds the card image from CLEAN pinned
#                                                                        trees under a private work dir and stages the files `publish` needs.
#   tools/rc-build.sh publish <rc> (--stage DIR | --from HOST:DIR) [--repo OWNER/NAME] [--dry-run]     on any host with gh (Linux). Checks, signs the beta OTA
#                                                                        manifest with the TEST key, creates the prerelease, downloads it back and verifies.
#
# <rc> is like 0.1.0-rc0; the release tag is eternalos-rgds-<rc>. rc1 = the same two commands with 0.1.0-rc1.
# Env: RC_WORK (default ~/eternalos/work/rc/<rc>, private, wiped by `clean`), RC_STAGE (default /Users/Shared/eternalos-rc/<rc>), RC_VM_PORT (default 2293; SEED_PORT, default 8765, the VM's cloud-init seed server: set both when another VM runs),
#      RC_REPO (default eternal-mu/docs), RC_BUILD_BASE (OTA build number = base + rc number, default 100: above what the beta channel serves).
# Nothing of the user's (system files, ROMs, keys) is read or written: the image carries none, and `publish` refuses an artifact that does.
set -euo pipefail
HERE=$(cd "$(dirname "$0")/.." && pwd)
NATIVE=0   # --native: the arm64 Linux host IS the builder (CI runner): no colima, no builder VM; image/build-all.sh runs here with sudo
STEPS_ALL="clean azahar melonds retroarch mupen64plus ppsspp ctrapp ndsapps forwarder firstboot ewdb twilight system card cardimg stage"
die() { echo "rc-build: $*" >&2; exit 1; }
say() { echo "== $*"; }

REL=0   # --release: <rc> is a release version (0.1.0, 0.1.0-beta.2) and not an rc name; CI (ci/github, docs/ci.md) uses it for build and check
valid_rc() {
  if [ "$REL" = 1 ]; then [[ "${1:-}" =~ ^[0-9]+\.[0-9]+\.[0-9]+(-(beta|citest|fulltest|gatetest)\.[0-9]+)?$ ]] || die "version must look like 0.1.0 or 0.1.0-beta.2, got '${1:-}'"
  else [[ "${1:-}" =~ ^[0-9]+\.[0-9]+\.[0-9]+-rc[0-9]+$ ]] || die "rc must look like 0.1.0-rc0, got '${1:-}'"; fi
}
# safe_dir <dir>: an absolute path at least 3 levels deep and not the home dir itself; guards every find -delete
safe_dir() { local d=${1:?safe_dir needs a directory} min=${2:-3}; [[ "$d" == /* ]] || die "not absolute: $d"; [ "$(echo "$d" | tr -cd / | wc -c)" -ge "$min" ] || die "refusing a shallow path: $d"; [ "$d" != "${HOME:-/nonexistent}" ] || die "refusing \$HOME"; }
wipe_dir() { local d=${1:?}; safe_dir "$d"; mkdir -p "$d"
  # --native (a CI runner): the image build runs as root through sudo and docker, so some scratch files are root-owned; delete those with sudo, same guarded path
  find "${d:?}" -mindepth 1 -delete 2>/dev/null || { [ $NATIVE = 1 ] && sudo find "${d:?}" -mindepth 1 -delete; } || die "cannot empty $d"; }

# ---------------------------------------------------------------------------------------------------------------- build
build_step() { # name -> commands (run from the repo root, env prepared by cmd_build)
  case $1 in
    clean) wipe_dir "$W"; mkdir -p "$W/input" "$W/logs";;
    azahar) host/mac/build.sh --azahar-only;;                                  # clones azahar/PIN fresh into $W/azahar-src, applies azahar/patches, volume $ETERNALOS_AZ_VOLUME
    melonds) melonds/build.sh;;                                                # pinned melonds/PIN commit, fresh checkout -f into $W/melonds-src
    retroarch) RA_WORK="$W/retroarch" retroarch/build.sh;;                      # RetroArch + the pinned libretro cores (retroarch/cores/*.pin) -> $W/retroarch/out; builds the builder image the next step reuses
    mupen64plus) M64_WORK="$W/mupen64plus" mupen64plus/build.sh;;              # N64 (stock Mupen64Plus) -> $W/mupen64plus/out; needs the retroarch step's builder image
    ppsspp) PSP_WORK="$W/ppsspp" ppsspp/build.sh;;                              # the PSP home's emulator: pinned ppsspp/PIN + ppsspp/patches, strict, arm64 -> $W/ppsspp/out (PPSSPPSDL, PPSSPPHeadless, assets/, runtime-packages.txt); the image job needs it for a device that lists psp-home
    dsperate) DSP_WORK="$W/dsperate" dsperate/build.sh;;                       # NOT in STEPS_ALL (not for beta.1): the RG DS's optional DSi home backend (docs/dsperate-home.md), pinned dsperate/PIN, unmodified, arm64 -> $W/dsperate/out (dsperate, runtime-packages.txt); add it to STEPS by hand, the system step picks it up
    ctrapp) settings-app/3ds/build.sh "$W/app";;                               # eternalos-settings.cia + manifest (the release check vouches for it)
    ndsapps) settings-app/nds/build.sh "$W/applets" && gamescart/build.sh "$W/applets";;   # settings applets + the Games carts: the SR-05 mailbox gate serves only carts in the image applet folder
    forwarder) forwarder/build.sh "$W/fwd";;
    firstboot) mkdir -p "$W/firstboot" && R="$W/fb" firstboot/build.sh && cp "$W/fb/firstboot-build/eternalos-firstboot.stripped" "$W/firstboot/eternalos-firstboot";;   # the first-start client (docs/firstboot.md): the image build refuses to ship without it
    ewdb) third_party/ewdb/build.sh "$W/ewdb" arm64;;
    twilight) image/fetch-twilight.sh "$W/twilight";;
    system)
      export WORK="$W/vm" OUT="$W/vm/out" SSH_PORT=$RC_VM_PORT AZAHAR_OUT="$W/azahar-out" MELONDS_OUT="$W/melonds-out" APP_CIA="$W/app/eternalos-settings.cia" \
             EWDB_OUT="$W/ewdb" APPLETS_OUT="$W/applets" FWD_OUT="$W/fwd" FIRSTBOOT_BIN="$W/firstboot/eternalos-firstboot"
      if [ $NATIVE = 1 ]; then   # CI: this arm64 Linux host is the builder (mmdebstrap and squashfs-tools installed, passwordless sudo); same script the VM runs
        mkdir -p "$W/vm/tmp" "$W/input" "$W/logs"   # `clean` makes these on a one-host build; the CI image job starts from the downloaded parts
        # a release image carries every component: build-system.sh treats the optional ones as absent when their dir is missing, so a part that was not built
        # (or not downloaded from its CI job) would silently ship an image without it. Refuse instead.
        if [ $REL = 1 ]; then
          for f in azahar-out/azahar melonds-out/melonDS retroarch/out/retroarch mupen64plus/out/mupen64plus ppsspp/out/PPSSPPSDL ppsspp/out/runtime-packages.txt applets/eternalos-settings-ds.nds applets/eternalos-games-ds.nds applets/eternalos-games-dsi.nds app/eternalos-settings.cia fwd/forwarder.tpl firstboot/eternalos-firstboot ewdb/ewdbd-arm64 twilight/BOOT.NDS; do
            [ -e "$W/$f" ] || die "release image: missing $W/$f (a build part did not run or its output was not restored)"; done
          ls "$W"/retroarch/out/cores/*.so >/dev/null 2>&1 || die "release image: no libretro cores in $W/retroarch/out/cores"
          export RETROARCH_DIR=$W/retroarch/out MUPEN64PLUS_DIR=$W/mupen64plus/out PPSSPP_DIR=$W/ppsspp/out   # image/build-system.sh drops PPSSPP again for a device without psp-home (tools/home_gate.py)
        fi
        [ ! -x "$W/dsperate/out/dsperate" ] || export DSPERATE_DIR=$W/dsperate/out   # only when the dsperate step ran; image/build-system.sh drops it again for a device without dsperate-dsi
        AZAHAR_DIR=$W/azahar-out MELONDS_DIR=$W/melonds-out APPLETS_DIR=$W/applets TWILIGHT_DIR=$W/twilight APP_DIR=$W/app FWD_DIR=$W/fwd FIRSTBOOT_BIN=$W/firstboot/eternalos-firstboot EWDB_BIN=$W/ewdb/ewdbd-arm64 \
          T=$W/vm/tmp ARCH=arm64 STEPS=system SPLASH_IN_DOCKER=1 image/build-all.sh 2>&1 | tee "$W/logs/system.log"; [ "${PIPESTATUS[0]}" = 0 ] || { echo "system image build failed; mmdebstrap log tail:"; tail -n 25 "$W/vm/tmp/mmdebstrap.log" 2>/dev/null; die "system image build failed"; } && cp "$W/vm/out/system-arm64.img" "$W/vm/out/system-arm64.img.dpkg-status" "$W/input/"
      else
        tools/build-vm.sh up && tools/build-vm.sh sync && tools/build-vm.sh push "$W/twilight/" /work/twilight/
        tools/build-vm.sh run "ETERNALOS_REPORT_URL=$(printf %q "${ETERNALOS_REPORT_URL:-}") ETERNALOS_REPORT_ANON_KEY=$(printf %q "${ETERNALOS_REPORT_ANON_KEY:-}") ETERNALOS_REPORT_REQUIRE=${ETERNALOS_REPORT_REQUIRE:-} ARCH=arm64 STEPS=system image/build-all.sh" && tools/build-vm.sh pull /work/out/system-arm64.img "$W/input/" && tools/build-vm.sh pull /work/out/system-arm64.img.dpkg-status "$W/input/"
        tools/build-vm.sh down
        [ -s "$W/input/system-arm64.img" ] || die "the system step pulled no image (builder VM up/ssh failed?): see the log above"
      fi;;
    card)
      # first half of the card: everything that needs no assembled image (kernel build, firmware, SOURCES.txt). It ends by writing what the strict source bundle needs
      # to $W/source-inputs, so CI can upload it and start the source job while `cardimg` assembles and compresses the card (docs/ci.md).
      mkdir -p out/rgds-card/input && cp "$W/input/system-arm64.img" out/rgds-card/input/system-arm64.img
      cp "$W/app/eternalos-settings.manifest.json" out/rgds-card/input/system-arm64.img.applets.json   # preflight accepts our settings-app CIA only by this same-build manifest
      JOBS=${JOBS:-$(n=$(nproc 2>/dev/null || sysctl -n hw.ncpu); echo $(( n < 6 ? n : 6 )))} VERSION=$RC devices/rgds/card/build.sh fetch uboot kernel gpu wsi firmware sources 2>&1 | tee "$W/logs/card.log" | tail -5
      [ -s out/rgds-card/kernel.config.card ] && [ -s "$W/input/system-arm64.img.dpkg-status" ] || die "the card's first half left no kernel.config.card or the system image no dpkg status (the source bundle needs both)"
      mkdir -p "$W/source-inputs" && cp "$W/input/system-arm64.img.dpkg-status" out/rgds-card/kernel.config.card "$W/source-inputs/";;
    cardimg)
      # second half: assemble the card (xz) and run the preflight on it
      JOBS=${JOBS:-$(n=$(nproc 2>/dev/null || sysctl -n hw.ncpu); echo $(( n < 6 ? n : 6 )))} VERSION=$RC devices/rgds/card/build.sh assemble preflight 2>&1 | tee -a "$W/logs/card.log" | tail -5
      grep -E '^(PASS|FAIL)  |^preflight:' "$W/logs/card.log" > "$W/logs/preflight.txt" || true
      grep -E '^=== (assemble|preflight) done in|xz done in' "$W/logs/card.log" || true   # timings to stdout: `stage` wipes the work dir, logs included (CI reads them from its build log)
      grep -q '^preflight: all selected checks passed' "$W/logs/preflight.txt" && ! grep -q '^FAIL' "$W/logs/preflight.txt" || die "card preflight did not pass (see $W/logs/card.log)";;
    stage)
      local S=$RC_STAGE O=out/rgds-card
      wipe_dir "$S"
      cp "$O/rgds-card-$RC.img.xz" "$O/rgds-card-$RC.img.xz.sha256" "$S/"; [ -f "$O/SOURCES.txt" ] && cp "$O/SOURCES.txt" "$S/"
      cp "$W/input/system-arm64.img" "$W/app/eternalos-settings.manifest.json" "$S/"
      # what tools/source-release.py --strict needs to pin the Debian sources and ship the kernel config (docs/source-release.md); the CI source job reads them from the stage
      cp "$W/input/system-arm64.img.dpkg-status" "$S/"; cp "$O/kernel.config.card" "$S/"
      python3 -I - "$O/rgds-card-$RC.img" "$S/boot-rgds.img" <<'PY'     # the OTA boot piece = the card's boot_a partition, byte for byte
import struct, sys
img, out = sys.argv[1:3]
with open(img, "rb") as f:
    f.seek(512); h = f.read(92)
    assert h[:8] == b"EFI PART", "no GPT"
    lba, n, size = struct.unpack("<Q", h[72:80])[0], struct.unpack("<I", h[80:84])[0], struct.unpack("<I", h[84:88])[0]
    f.seek(lba * 512); tab = f.read(n * size)
    for i in range(n):
        e = tab[i * size:(i + 1) * size]
        if e[:16] == b"\0" * 16: continue
        name = e[56:128].decode("utf-16-le").rstrip("\0")
        if name == "boot_a":
            first, last = struct.unpack("<QQ", e[32:48]); f.seek(first * 512)
            with open(out, "wb") as o:
                left = (last - first + 1) * 512
                while left:
                    b = f.read(min(left, 1 << 22)); assert b; o.write(b); left -= len(b)
            sys.exit(0)
sys.exit("no boot_a partition")
PY
      (cd "$S" && sha256sum system-arm64.img boot-rgds.img > pieces.sha256)
      cp "$W/logs/preflight.txt" "$S/preflight.txt"
      { echo "rc=$RC"; echo "repo_commit=$(git rev-parse HEAD)"; grep -E '^(tag|commit)=' azahar/PIN | sed 's/^/azahar /'; grep -E '^[a-z_]*commit=' melonds/PIN | sed 's/^/melonds /'; grep -E '^(tag|commit)=' ppsspp/PIN | sed 's/^/ppsspp /'; } > "$S/BUILD.txt"
      chmod -R a+rX "$S"
      # build scratch goes now; the staged files are the only thing kept (disk floor on the Mac)
      find "out/rgds-card" -maxdepth 1 -type f \( -name '*.img' -o -name '*.xz' -o -name '*.zst' \) -delete
      devices/rgds/card/build.sh clean
      docker volume rm -f "$ETERNALOS_AZ_VOLUME" "$ETERNALOS_MELONDS_VOLUME" >/dev/null 2>&1 || true
      wipe_dir "$W";;
    *) die "unknown step '$1' (steps: $STEPS_ALL)";;
  esac
}

cmd_build() {
  RC=${1:-}; shift || true
  local steps=$STEPS_ALL dry=0
  while [ $# -gt 0 ]; do case $1 in --steps) steps=$2; shift;; --dry-run) dry=1;; --release) REL=1;; --native) NATIVE=1;; *) die "unknown option $1";; esac; shift; done
  valid_rc "$RC"
  W=${RC_WORK:-$HOME/eternalos/work/rc/$RC}; RC_STAGE=${RC_STAGE:-/Users/Shared/eternalos-rc/$RC}; RC_VM_PORT=${RC_VM_PORT:-2293}
  safe_dir "$W"; safe_dir "$RC_STAGE"
  for s in $steps; do [[ " $STEPS_ALL " == *" $s "* ]] || die "unknown step '$s' (steps: $STEPS_ALL)"; done
  if [ $dry = 1 ]; then
    echo "rc-build build $RC: work $W, stage $RC_STAGE, vm ssh port $RC_VM_PORT"; for s in $steps; do echo "  step $s"; done; return 0
  fi
  case "$(uname -m)" in arm64|aarch64) ;; *) die "build needs an arm64 host (Azahar, melonDS and the system image are arm64; x86 Linux has no binfmt here): run it on the Mac";; esac
  cd "$HERE"
  # bug-report endpoint (public client config, not repo content): env (CI: Actions variables ETERNALOS_REPORT_URL / ETERNALOS_REPORT_ANON_KEY) or ~/.config/eternalos-secrets/report.env
  [ -z "${ETERNALOS_REPORT_URL:-}" ] && [ -f "$HOME/.config/eternalos-secrets/report.env" ] && eval "$(sed -n -E "s/^(ETERNALOS_REPORT_(URL|ANON_KEY))=[\"']?([^\"']*)[\"']?$/export \1='\3'/p" "$HOME/.config/eternalos-secrets/report.env")"
  [ $REL = 1 ] && export ETERNALOS_REPORT_REQUIRE=1
  export ETERNALOS_WORK=$W ETERNALOS_AZ_VOLUME=eternalos-rc-azahar ETERNALOS_MELONDS_VOLUME=eternalos-rc-melonds
  [ $NATIVE = 1 ] || . host/mac/env.sh >/dev/null 2>&1 || true; export ETERNALOS_WORK=$W        # env.sh sets the Mac PATH (brew); our ETERNALOS_WORK wins
  for s in $steps; do
    say "$s"; t0=$(date +%s); mkdir -p "$W/logs" 2>/dev/null || true
    build_step "$s"
    say "$s done in $(( $(date +%s) - t0 )) s"
  done
  echo "staged: $RC_STAGE"; ls -l "$RC_STAGE" 2>/dev/null || true
}

# -------------------------------------------------------------------------------------------------------------- publish
# check_stage <stage dir> <card file name>: what every release artifact passes before it is signed or uploaded (publish and CI both call it)
check_stage() {
  local stage=$1 CARD=$2
  say "checks"
  (cd "$stage" && sha256sum -c "$CARD.sha256" && sha256sum -c pieces.sha256) | sed 's/^/  /'
  xz -t "$stage/$CARD" || die "the card is not a valid xz stream"; echo "  xz stream ok"
  # no private key material anywhere in the decompressed card (PEM headers are visible even where files are not)
  if xz -dc "$stage/$CARD" | LC_ALL=C grep -a -q -E -e '-----BEGIN [A-Z ]*PRIVATE KEY-----'; then die "the card image holds a private key"; fi
  echo "  no PEM private key in the card"
  python3 -I "$HERE/tools/release" check --manifest "$stage/eternalos-settings.manifest.json" "$stage/system-arm64.img" "$stage/boot-rgds.img" || die "forbidden content in an OTA piece"
}

cmd_check() { # check <version> --release --stage DIR  (CI: the sign job's inputs are checked here, the same code publish runs)
  RC=${1:-}; shift || true; local stage=""
  while [ $# -gt 0 ]; do case $1 in --stage) stage=$2; shift;; --release) REL=1;; *) die "unknown option $1";; esac; shift; done
  valid_rc "$RC"; [ -n "$stage" ] || die "need --stage DIR"
  local CARD=rgds-card-$RC.img.xz
  for f in "$CARD" "$CARD.sha256" system-arm64.img boot-rgds.img eternalos-settings.manifest.json pieces.sha256; do [ -f "$stage/$f" ] || die "missing $stage/$f"; done
  check_stage "$stage" "$CARD"
}

cmd_publish() {
  RC=${1:-}; valid_rc "$RC"; shift || true
  local stage="" from="" dry=0 repo=${RC_REPO:-eternal-mu/docs}
  while [ $# -gt 0 ]; do case $1 in --stage) stage=$2; shift;; --from) from=$2; shift;; --repo) repo=$2; shift;; --dry-run) dry=1;; *) die "unknown option $1";; esac; shift; done
  [ -n "$stage" ] || [ -n "$from" ] || die "need --stage DIR or --from HOST:DIR"
  local TAG=eternalos-rgds-$RC N=${RC##*rc} CARD=rgds-card-$RC.img.xz
  local BUILD=$(( ${RC_BUILD_BASE:-100} + N )) TITLE="EternalOS RG DS ${RC%-rc*} rc$N"
  T=$(mktemp -d "${TMPDIR:-/tmp}/rc-publish.XXXXXX"); safe_dir "$T" 2; trap 'find "${T:?}" -mindepth 1 -delete; rmdir "${T:?}"' EXIT
  if [ -n "$from" ]; then stage=$T/stage; mkdir -p "$stage"; say "fetch $from"; rsync -a "$from/" "$stage/"; fi
  for f in "$CARD" "$CARD.sha256" system-arm64.img boot-rgds.img eternalos-settings.manifest.json pieces.sha256; do [ -f "$stage/$f" ] || die "missing $stage/$f"; done

  check_stage "$stage" "$CARD"

  say "sign (TEST key) and stage the beta channel"
  local TRUSTF=$T/test-trust; python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); from ota.testkey import TEST_PUBLIC; print(TEST_PUBLIC.hex())' "$HERE" > "$TRUSTF"
  python3 -I "$HERE/tools/release" build --channel beta --version "$RC" --build "$BUILD" --notes "Test build." --test-key --out "$T/rel" \
      --system "$stage/system-arm64.img" --boot "rgds=$stage/boot-rgds.img:raw:1" --manifest "$stage/eternalos-settings.manifest.json" | sed 's/^/  /'
  python3 -I "$HERE/tools/release" verify --trust "$TRUSTF" --out "$T/rel" --channel beta | sed 's/^/  /'
  python3 -I "$HERE/tools/ota-make-release" build --out "$T/ota" --channel beta --version "$RC" --build "$BUILD" --notes "Test build." --test-key \
      --system "$stage/system-arm64.img" --boot "rgds=$stage/boot-rgds.img:raw:1" | sed 's/^/  /'

  # the source bundle, if the stage has one: every numbered part, SOURCES.sha256 and the README (tools/source-release.py split)
  local srcargs=() sf; for sf in "$stage"/eternalos-source-*.tar.xz.[0-9]* "$stage"/eternalos-source-*.README.txt "$stage/SOURCES.sha256"; do [ -f "$sf" ] && srcargs+=(--extra "$sf"); done
  if [ ${#srcargs[@]} -gt 0 ]; then python3 -I "$HERE/tools/source-release.py" verify "$stage" | sed 's/^/  /'; [ "${PIPESTATUS[0]}" = 0 ] || die "the source parts in the stage do not verify"; fi
  say "release $TAG ($repo, prerelease)"
  local dryarg=(); [ $dry = 1 ] && dryarg=(--dry-run)
  python3 -I "$HERE/tools/ota-make-release" github --dir "$T/ota" --channel beta --repo "$repo" --test-key --tag "$TAG" --prerelease --title "$TITLE" \
      --notes "$TITLE. Test build." --extra "$stage/$CARD" --extra "$stage/$CARD.sha256" "${srcargs[@]}" --manifest "$stage/eternalos-settings.manifest.json" "${dryarg[@]}"
  [ $dry = 1 ] && { echo "dry run: nothing uploaded"; return 0; }

  say "download back and verify"
  mkdir -p "$T/dl"; gh release download "$TAG" -R "$repo" -D "$T/dl" --clobber
  (cd "$T/dl" && sha256sum -c "$CARD.sha256") | sed 's/^/  /'
  cmp "$T/dl/$CARD" "$stage/$CARD" && echo "  card asset identical to the staged file"
  if [ ${#srcargs[@]} -gt 0 ]; then python3 -I "$HERE/tools/source-release.py" verify "$T/dl" | sed 's/^/  /'; [ "${PIPESTATUS[0]}" = 0 ] || die "the downloaded source parts do not verify"; fi
  python3 -I - "$HERE" "$T/dl" "$repo" "$TAG" <<'PY'
import hashlib, os, sys
sys.path.insert(0, sys.argv[1])
from ota import manifest as mf
from ota.testkey import TEST_PUBLIC
dl, repo, tag = sys.argv[2:5]
raw, sig = open(f"{dl}/manifest.json", "rb").read(), open(f"{dl}/manifest.json.sig").read()
m = mf.parse(raw, sig, [TEST_PUBLIC], "beta", "rgds")      # the device's own parser: signature, structure, url rules
for k, p in [("system", m["system"]), ("boot", m["boot"])]:
    name = os.path.basename(p["url"]); data = open(f"{dl}/{name}", "rb").read()
    assert p["url"] == name, p["url"]   # relative: the blob is in the same release as the manifest
    assert len(data) == p["size"] and hashlib.sha256(data).hexdigest() == p["sha256"], name
    print(f"  {k}: {p['url']}  {p['size']} B  sha256 {p['sha256']}")
print(f"  manifest ok (signed by the TEST key): https://github.com/{repo}/releases/download/{tag}/manifest.json")
PY
  say "assets"
  gh release view "$TAG" -R "$repo" --json assets,isPrerelease --jq '"prerelease=\(.isPrerelease)", (.assets[] | "https://github.com/'"$repo"'/releases/download/'"$TAG"'/\(.name)  \(.size) B")'
  echo "card sha256: $(cut -d' ' -f1 "$stage/$CARD.sha256")"
}

case "${1:-}" in
  build) shift; cmd_build "$@";;
  publish) shift; cmd_publish "$@";;
  check) shift; cmd_check "$@";;
  *) sed -n 2,13p "$0"; exit 2;;
esac
