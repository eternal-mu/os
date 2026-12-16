#!/bin/bash
# Build ewdbd (static, CGO_ENABLED=0) from the pinned ewdb commit plus patches/*.patch.
#   third_party/ewdb/build.sh OUTDIR [arm64|amd64]...     (default: arm64 amd64) -> OUTDIR/ewdbd-<arch>
# Needs git and either Go 1.26 or docker (uses the golang:1.26 image).
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd); OUT=${1:?outdir}; shift || true
ARCHES=${*:-arm64 amd64}
SHA=$(sed -n 's/^SHA=//p' "$HERE/PIN")
mkdir -p "$OUT"; SRC=$(mktemp -d "$OUT/src.XXXXXX")
trap 'find "${SRC:?}" -mindepth 1 -delete; rmdir "$SRC"' EXIT
git clone -q https://github.com/BrandonKowalski/ewdb "$SRC"
git -C "$SRC" checkout -q "$SHA"
for p in "$HERE"/patches/*.patch; do git -C "$SRC" apply "$p"; done
for a in $ARCHES; do
  if command -v go >/dev/null; then
    (cd "$SRC" && CGO_ENABLED=0 GOOS=linux GOARCH=$a go build -trimpath -ldflags '-s -w' -o "$OUT/ewdbd-$a" ./cmd/ewdbd)
  else
    docker run --rm -e CGO_ENABLED=0 -e GOOS=linux -e GOARCH=$a -v "$SRC:/src" -v "$(cd "$OUT" && pwd):/out" -w /src golang:1.26 \
      go build -trimpath -ldflags '-s -w' -o /out/ewdbd-$a ./cmd/ewdbd
  fi
done
echo "ewdbd $SHA built: $(ls "$OUT" | grep '^ewdbd-' | tr '\n' ' ')"
