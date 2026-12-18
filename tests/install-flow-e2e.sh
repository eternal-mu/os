#!/bin/bash
# The whole install flow the way a user does it, headless, on this Linux host (docs/install-flow-e2e.md):
#   Connect (the real /os/install pages, a local build) in Playwright: RG DS, the release card, a fake microSD written the way a card writer does, one firmware folder per
#   system and one games folder sorted by system (gamemeta), the summary, "Copy to the card"; then the card's exFAT volume is attached to the x86 VM, which boots from the
#   current checkout's code. Exit 1 on any failed step. Steps the x86 image cannot run are "blocked" rows (not red); --strict makes them red.
#   tests/install-flow-e2e.sh [--card <release tag | rgds-card-*.img.xz>] [--site <Connect site source>] [--doc docs/install-flow-e2e.md] [--strict] [--skip-vm] [--viewport WxH]
# Site: the CL repo's site/upstream/web (VH_SITE), built from develop with the folder-pick branch (a site branch) until it has landed.
# Needs: node, Playwright (from the site's node_modules), gh (card download, cached), sudo without a password (loop mount of the exFAT volume, scratch x86 disk), qemu-system-x86_64 + /dev/kvm.
# Scratch: VH_X86_WORK (default /mnt/build/eternalos-e2e-<pid>), the card cache ~/.cache/eternalos-vh. The x86 disk copy is deleted at the end; nothing is deployed or published.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
args=("$@"); has() { local x; for x in "${args[@]}"; do [ "$x" = "$1" ] && return 0; done; return 1; }
has --skip-vm || args+=(--x86)
has --card || args+=(--card "${VH_CARD:-v0.0.0-fulltest.25}")
has --site || { [ -n "${VH_SITE:-}" ] && args+=(--site "$VH_SITE"); } || true
exec python3 -B "$HERE/e2e/vh/run.py" "${args[@]}"
