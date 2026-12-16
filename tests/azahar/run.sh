#!/bin/bash
# Host-built unit tests for the pure ds-os Azahar headers (no Azahar needed).
set -euo pipefail
H=$(cd "$(dirname "$0")/../.." && pwd); T=$(mktemp -d)
trap 'find "${T:?}" -mindepth 1 -delete; rmdir "${T:?}"' EXIT
${CXX:-c++} -std=c++20 -Wall -Wextra -I"$H/azahar/overlay/src/core/eternalos" "$H/tests/azahar/eternalos_test.cpp" -o "$T/t"
"$T/t"
