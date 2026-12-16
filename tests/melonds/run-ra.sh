#!/bin/bash
# RetroAchievements glue (melonds/eternalos/ra_*): host tests against the real rcheevos rc_client (the pinned release, fetched and checked by
# melonds/fetch-rcheevos.sh) with a fake RA server. Needs network once (then ~/.cache/eternalos/rcheevos).
set -euo pipefail
H=$(cd "$(dirname "$0")/../.." && pwd); T=$(mktemp -d)
trap 'find "${T:?}" -mindepth 1 -delete; rmdir "${T:?}"' EXIT
"$H/melonds/fetch-rcheevos.sh" "$T/rc"
mkdir -p "$T/o"
for f in "$T"/rc/src/rc_client.c "$T"/rc/src/rc_client_external.c "$T"/rc/src/rc_compat.c "$T"/rc/src/rc_util.c "$T"/rc/src/rc_version.c \
         "$T"/rc/src/rcheevos/*.c "$T"/rc/src/rapi/*.c "$T"/rc/src/rhash/*.c; do
  ${CC:-cc} -O1 -std=gnu99 -D_GNU_SOURCE -DRC_CLIENT_SUPPORTS_HASH -I"$T/rc/include" -I"$T/rc/src" -I"$T/rc/src/rhash" -c "$f" -o "$T/o/$(basename "$f" .c).o" &
done
wait
${CXX:-c++} -std=c++20 -Wall -Wextra -I"$H/melonds/eternalos" -I"$T/rc/include" "$H/tests/melonds/ra_test.cpp" "$H/melonds/eternalos/ra_client.cpp" "$T"/o/*.o -lpthread -o "$T/ra_test"
"$T/ra_test"
