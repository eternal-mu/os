#!/bin/bash
# tools/apply-patches.sh <src-dir> <patch-dir> [pinned-commit]
# The patch step of the Azahar and melonDS builds. Always starts from a clean checkout of the pinned commit (git reset --hard + git clean of the
# source tree, at the pinned commit even if HEAD moved: a tree patched or edited by an earlier run is never reused) and applies patch-dir/*.patch in name order, each one strictly:
# a patch that does not apply stops the build with an error, so a half-patched tree is never compiled.
# APPLY_PATCHES_RESET=0: keep the tree as it is (azahar/build.sh builds a private tree a patch is being developed in; no reset, no clean) and count
# a patch that reverses cleanly as already applied; still strict about the rest.
# APPLY_PATCHES_BEFORE: optional shell command run in <src-dir> after the clean and before the first patch (melonDS copies its own sources in).
set -euo pipefail
src=${1:-}; pdir=${2:-}; pin=${3:-}
g() { git -c safe.directory="*" -C "$src" "$@"; }   # the container runs as another user than the bind-mounted checkout owner
die() { echo "apply-patches: $*" >&2; exit 1; }
[ -n "$src" ] && [ -n "$pdir" ] || die "usage: apply-patches.sh <src-dir> <patch-dir> [pinned-commit]"
g rev-parse --git-dir >/dev/null 2>&1 || die "not a git checkout: $src"
[ -d "$pdir" ] || die "no patch directory: $pdir"
target=HEAD
if [ -n "$pin" ]; then g cat-file -e "$pin^{commit}" 2>/dev/null || die "$src does not have the pinned commit $pin"; target=$pin; fi
head=$(g rev-parse "$target")
if [ "${APPLY_PATCHES_RESET:-1}" = 1 ]; then
  g reset -q --hard "$head"
  g clean -qfd
  [ -z "${APPLY_PATCHES_BEFORE:-}" ] || (cd "$src" && bash -c "$APPLY_PATCHES_BEFORE")
fi
n=0
for p in "$pdir"/*.patch; do
  [ -f "$p" ] || continue
  if [ "${APPLY_PATCHES_RESET:-1}" = 0 ] && g apply --reverse --check "$p" 2>/dev/null; then echo "already applied: $(basename "$p")"; continue; fi
  g apply --check "$p" 2>&1 | sed 's/^/apply-patches: /' >&2 && [ "${PIPESTATUS[0]}" = 0 ] || die "$(basename "$p") does not apply on the pinned tree plus the earlier patches: stopping, nothing is built"
  g apply "$p" || die "$(basename "$p") does not apply: stopping"
  echo "applied: $(basename "$p")"; n=$((n + 1))
done
echo "apply-patches: $n patches applied to $head"
