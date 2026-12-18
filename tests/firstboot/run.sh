#!/bin/bash
# Host tests of the first-start wizard's portable code (firstboot/src/model.h against a fake, and the pad map): no SDL, no device.   tests/firstboot/run.sh
set -euo pipefail
H=$(cd "$(dirname "$0")/../.." && pwd); T=$(mktemp -d)
trap 'find "${T:?}" -mindepth 1 -delete; rmdir "${T:?}"' EXIT
for t in model pad; do
    ${CXX:-g++} -std=c++17 -Wall -Wextra -Werror -I"$H/firstboot/src" "$H/firstboot/test/${t}_test.cpp" -o "$T/$t"
    "$T/$t"
done
bash "$H/tests/firstboot/img-edit-test.sh"
