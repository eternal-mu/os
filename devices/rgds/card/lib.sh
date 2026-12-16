# Shared by the card build scripts. Source it; runs inside the builder container (see build.sh) with the repo mounted at /work.
set -euo pipefail
export PATH=$PATH:/usr/sbin:/sbin
CARD_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
REPO=${REPO:-$(cd "$CARD_DIR/../../.." && pwd)}
OUT=${OUT:-$REPO/out/rgds-card}          # results: rgds-card-<version>.img.xz, .sha256, SOURCES.txt
CACHE=${CACHE:-$OUT/cache}               # verified downloads (pins.txt)
BUILD=${BUILD:-$([ -d /build ] && echo /build || echo "$OUT/build")}   # per-step work trees: a Docker volume at /build (bind mounts mangle tarballs with symlinks)
JOBS=${JOBS:-6}                          # Kyle: at most 6 jobs
VERSION=${VERSION:-0.1.0-beta1}
KERNEL_VERSION=7.3.5                     # the running RG DS reports this (devices/rgds.md); see pins.txt
ROCKNIX_COMMIT=1f458414f03e0ae6ce946c742f1580d1421c93b8   # tag 20261202, text files only
NONFREE=${NONFREE:-1}                    # assemble.sh --no-nonfree sets 0: leaves out the Rockchip DDR blob and libmali
mkdir -p "$OUT" "$CACHE" "$BUILD"
if [ "$(uname -m)" = aarch64 ]; then CROSS=""; else CROSS=aarch64-linux-gnu-; fi
log() { echo "[$(basename "${0:-card}")] $*"; }
die() { echo "[$(basename "${0:-card}")] FAIL: $*" >&2; exit 1; }
# pin <id> <field>: field = file | sha256 | url | licence (reads pins.txt)
pin() { awk -F'|' -v id="$1" -v f="$2" '$1==id{print (f=="file"?$2:f=="sha256"?$3:f=="url"?$4:$5)}' "$CARD_DIR/pins.txt"; }
cached() { local f; f=$CACHE/$(pin "$1" file); [ -f "$f" ] || die "$1 not fetched (run fetch.sh)"; echo "$f"; }
# rocknix <path under the ROCKNIX checkout>: the verified file from cache/rocknix/
rocknix() { echo "$CACHE/rocknix/$1"; }
# clean_dir <dir>: empty a build directory (guarded: never an empty variable)
clean_dir() { local d=${1:?clean_dir needs a directory}; [ -d "$d" ] && find "${d:?}" -mindepth 1 -delete; mkdir -p "$d"; }
