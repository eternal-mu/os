#!/bin/bash
# Install the workflows of ci/github/ into a target repo checkout's .github/workflows/ (docs/ci.md).
#   ci/github/sync.sh TARGET_REPO_DIR [--release-only]     --release-only: the staging repo (eternal-mu/docs) gets release.yml and no ci.yml
#   ci/github/sync.sh --check TARGET_REPO_DIR [--release-only]     exit 1 when the installed copies differ from this repo's
# Copies only; commit and push in the target yourself.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
CHECK=0; [ "${1:-}" = --check ] && { CHECK=1; shift; }
T=${1:?usage: sync.sh [--check] TARGET_REPO_DIR [--release-only]}; shift || true
ONLY=0; [ "${1:-}" = --release-only ] && ONLY=1
[ -d "$T/.git" ] || { echo "sync: $T is not a git checkout" >&2; exit 2; }
files=(release.yml parts.yml warm.yml other.yml); [ $ONLY = 1 ] || files+=(ci.yml)
rc=0
for f in "${files[@]}"; do
  d=$T/.github/workflows/$f
  if [ $CHECK = 1 ]; then cmp -s "$HERE/$f" "$d" && echo "same     $f" || { echo "DIFFERS  $f"; rc=1; }
  else mkdir -p "$T/.github/workflows" && cp "$HERE/$f" "$d" && echo "installed $f"; fi
done
[ $ONLY = 1 ] && [ -f "$T/.github/workflows/ci.yml" ] && echo "note: $T has a ci.yml; the staging repo should not (remove it)" >&2
exit $rc
