#!/bin/bash
# Regenerate azahar/patches/0001-sysbridge-hle.patch from the working tree in $R/azahar-src (all changes vs the pinned checkout (azahar/PIN)).
set -euo pipefail
R=${R:-/mnt/build/eternalos}; HERE=$(cd "$(dirname "$0")" && pwd)
git -C $R/azahar-src add -A && git -C $R/azahar-src diff --cached --binary > $HERE/patches/0001-sysbridge-hle.patch
git -C $R/azahar-src diff --cached --stat | tail -12
