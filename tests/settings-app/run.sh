#!/bin/bash
# Host-built tests for the settings app's portable code: codec, page model (against a fake sysbridge), generated pages up to date.
set -euo pipefail
H=$(cd "$(dirname "$0")/../.." && pwd); T=$(mktemp -d); S=$H/settings-app/shared
trap 'find "${T:?}" -mindepth 1 -delete; rmdir "${T:?}"' EXIT
python3 "$H/tools/gen-pages.py" --check || { echo "FAIL pages_gen.c is stale: run tools/gen-pages.py"; exit 1; }
CF="-std=c99 -Wall -Wextra -Werror -I$S"
${CC:-cc} $CF "$H/tests/settings-app/sbproto_test.c" "$S/sbproto.c" -o "$T/a"
"$T/a"
${CC:-cc} $CF "$H/tests/settings-app/model_test.c" "$S/applet.c" "$S/draw.c" "$S/model.c" "$S/sbproto.c" "$S/pages_gen.c" -o "$T/b"
"$T/b"
${CC:-cc} $CF "$H/tests/settings-app/slider_test.c" "$S/applet.c" "$S/model.c" "$S/sbproto.c" -o "$T/c"
"$T/c"
${CC:-cc} $CF "$H/tests/settings-app/noservice_test.c" "$S/applet.c" "$S/draw.c" "$S/model.c" "$S/sbproto.c" "$S/pages_gen.c" -o "$T/d"
"$T/d"
