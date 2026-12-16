#!/bin/bash
# Print upstream's latest 3ds-hbmenu release tag (e.g. v2.4.4). Read-only: one unauthenticated GitHub API call.
#   tools/hbmenu-latest.sh
set -euo pipefail
curl -sfL --max-time 30 -H 'Accept: application/vnd.github+json' https://api.github.com/repos/devkitPro/3ds-hbmenu/releases/latest |
  python3 -I -c 'import json,sys; print(json.load(sys.stdin)["tag_name"])'
