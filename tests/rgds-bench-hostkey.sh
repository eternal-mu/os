#!/bin/bash
# devices/rgds/boot/eternalos-bench-hostkey.sh with a fake dropbearconvert: key present -> both destinations replaced (mode 600); no key / failing converter -> destinations untouched.
set -u; HERE=$(cd "$(dirname "$0")/.." && pwd); T=$(mktemp -d); trap 'find "${T:?}" -mindepth 1 -delete; rmdir "$T"' EXIT; fail=0
ok() { echo "PASS  $*"; }; bad() { echo "FAIL  $*"; fail=1; }
printf '#!/bin/sh\n[ -r "$3" ] || exit 1\ncp "$3" "$4"; echo converted >> "$4"\n' > "$T/conv"; chmod +x "$T/conv"; printf '#!/bin/sh\nexit 1\n' > "$T/badconv"; chmod +x "$T/badconv"
echo KEY > "$T/src"; mkdir -p "$T/a" "$T/b"; echo old > "$T/a/k"; echo old > "$T/b/k"
run() { ETERNALOS_HK_SRC=$1 ETERNALOS_HK_DST="$T/a/k $T/b/k" ETERNALOS_HK_CONVERT=$2 sh "$HERE/devices/rgds/boot/eternalos-bench-hostkey.sh" >/dev/null; }
run "$T/none" "$T/conv"; [ "$(cat "$T/a/k")" = old ] && ok "no ROCKNIX key: destination untouched" || bad "no key but file changed"
run "$T/src" "$T/badconv"; [ "$(cat "$T/a/k")" = old ] && ok "converter fails: destination untouched" || bad "failed conversion replaced the key"
run "$T/src" "$T/conv"; grep -q KEY "$T/a/k" && grep -q KEY "$T/b/k" && ok "both destinations carry the converted key" || bad "key not installed"
case "$(ls -l "$T/a/k")" in -rw-------*) true;; *) false;; esac && ok "mode 600" || bad "mode"
exit $fail
