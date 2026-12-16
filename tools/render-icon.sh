#!/bin/bash
# Keep the original optional output directory for preview consumers.
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
"$root/tools/render-app-icon.sh"
if [[ $# -gt 0 && "$1" != "$root/settings-app/3ds/assets" ]]; then
    mkdir -p "$1"
    cp "$root/settings-app/3ds/assets/"icon{24,48,-preview}.png "$1/"
fi
