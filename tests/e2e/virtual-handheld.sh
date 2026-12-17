#!/bin/bash
# The whole browser setup against a fake microSD and a virtual handheld (docs/testing-virtual-handheld.md). Run it on the Mac (arm64 VM with HVF, Playwright, native exFAT).
#   tests/e2e/virtual-handheld.sh [--card <release tag | rgds-card-*.img.xz>] [--real-files <private dir>] [--site <site/upstream/web>] [--skip-vm] [--keep] ...
# Results: results/private/virtual-handheld/<time>/ (step table, browser screenshots, VM screen captures). Exit 1 on any red step.
# The real Connect pages come from a build of the CL repo's site/upstream/web: --site or VH_SITE (npm ci + npm run build:public run there when dist-public is missing).
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
[ "$(uname -s)" = Darwin ] || { echo "virtual-handheld.sh runs on the Mac (hdiutil/diskutil mount the card's exFAT natively; the VM uses HVF)" >&2; exit 2; }
exec python3 -B "$HERE/vh/run.py" "$@"
