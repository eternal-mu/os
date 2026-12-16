#!/bin/bash
# Host-built unit tests for the pure ds-os Azahar headers (no Azahar needed): states_cheats_test (state slot paths, safe delete, cheat files, RA gate), hbldr_test (hb:ldr paths and chain state), eternalos_test (autores, layout_fit, mini_json) and
# overlay_test (quick overlay: JSON reader, chord matcher, row model, style; reads overlay_rows.json = sysbridge's `overlay.rows`).
set -euo pipefail
H=$(cd "$(dirname "$0")/../.." && pwd); T=$(mktemp -d); D=$H/azahar/overlay/src
trap 'find "${T:?}" -mindepth 1 -delete; rmdir "${T:?}"' EXIT
${CXX:-c++} -std=c++20 -Wall -Wextra -I"$D/core/eternalos" "$H/tests/azahar/eternalos_test.cpp" -o "$T/t"
${CXX:-c++} -std=c++20 -Wall -Wextra -I"$D" "$H/tests/azahar/states_cheats_test.cpp" -o "$T/s"
"$T/s"
"$T/t"
${CXX:-c++} -std=c++20 -Wall -Wextra -I"$D" -I"$D/core/eternalos" "$H/tests/azahar/overlay_test.cpp" -o "$T/o"
"$T/o" "$H/tests/azahar/overlay_rows.json"
${CXX:-c++} -std=c++20 -Wall -Wextra -I"$D/core/hle/service/hbldr" "$H/tests/azahar/hbldr_test.cpp" -o "$T/h"
"$T/h"
