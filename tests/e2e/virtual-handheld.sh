#!/bin/bash
# The whole browser setup against a fake microSD and a virtual handheld (docs/testing-virtual-handheld.md). Run it on the Mac (arm64 VM with HVF, Playwright, native exFAT).
#   tests/e2e/virtual-handheld.sh [--card <release tag | rgds-card-*.img.xz>] [--real-files <private dir>] [--site <site/upstream/web>] [--skip-vm] [--keep] ...
# Results: results/private/virtual-handheld/<time>/ (step table, browser screenshots, VM screen captures). Exit 1 on any red step.
# The real Connect pages come from a build of the CL repo's site/upstream/web: --site or VH_SITE (npm ci + npm run build:public run there when dist-public is missing).
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
if [ "$(uname -s)" != Darwin ]; then
  case " $* " in *" --skip-vm "*) ;; *) echo "virtual-handheld.sh runs the VM on the Mac (hdiutil/diskutil mount the card's exFAT natively; the VM uses HVF). Elsewhere pass --skip-vm: the browser half runs against a plain folder standing in for the volume." >&2; exit 2;; esac
fi
exec python3 -B "$HERE/vh/run.py" "$@"
