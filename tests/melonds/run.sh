#!/bin/bash
# Host-built unit tests for the pure melonDS-patch headers (mailbox codec, hardware maps, control parser, DS rows). No melonDS, no VM.
set -euo pipefail
H=$(cd "$(dirname "$0")/../.." && pwd); T=$(mktemp -d)
trap 'find "${T:?}" -mindepth 1 -delete; rmdir "${T:?}"' EXIT
${CXX:-c++} -std=c++20 -Wall -Wextra -I"$H/melonds/eternalos" -I"$H/azahar/overlay/src" "$H/tests/melonds/hooks_test.cpp" -o "$T/t"
"$T/t" "$H/tests/azahar/overlay_rows.json"
${CXX:-c++} -std=c++20 -Wall -Wextra -I"$H/melonds/eternalos" -I"$H/azahar/overlay/src" "$H/tests/melonds/cheats_test.cpp" -o "$T/c"
${CXX:-c++} -std=c++20 -Wall -Wextra -I"$H/melonds/eternalos" "$H/tests/melonds/gate_test.cpp" -o "$T/g"
${CXX:-c++} -std=c++20 -Wall -Wextra -I"$H/melonds/eternalos" -I"$H/azahar/overlay/src" "$H/tests/melonds/wifi_gate_test.cpp" -o "$T/w"
"$T/w"
${CXX:-c++} -std=c++20 -Wall -Wextra -pthread -I"$H/melonds/eternalos" "$H/tests/melonds/log_cap_test.cpp" -o "$T/l"
"$T/l"
"$T/g"
"$T/c"
# the guest header must stay C99 and agree with the host layout
cc -std=c99 -Wall -Wextra -fsyntax-only -x c - -I"$H/melonds/eternalos" <<'C'
#include "mailbox_guest.h"
_Static_assert(offsetof(eternalos_mailbox, req_seq) == 20 && offsetof(eternalos_mailbox, rep_seq) == 28 && offsetof(eternalos_mailbox, req) == 64, "layout");
C
echo "guest header: ok"
python3 -m unittest discover -s "$H/tests/melonds" 2>&1 | tail -3
bash "$H/tests/melonds/run-ra.sh" | tail -2
