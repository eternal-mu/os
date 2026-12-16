#!/bin/bash
# Regenerate the Fold tiles and artwork embedded in the mockups and Qt clients.
set -euo pipefail
exec python3 "$(dirname "$0")/brand/render.py"
