#!/bin/bash
# Tests for devices/rgds/card/pincheck.sh: one passing and one failing case per rule. Host-only, no Docker.   tests/preflight/pincheck.sh
set -u
HERE=$(cd "$(dirname "$0")/../.." && pwd); PC=$HERE/devices/rgds/card/pincheck.sh
T=$(mktemp -d); trap 'find "${T:?}" -mindepth 1 -delete; rmdir "$T"' EXIT
echo hello > "$T/a.bin"; S=$(sha256sum "$T/a.bin" | cut -d' ' -f1); fails=0
expect() { # expect pass|fail <name> <pins line> [file content change]
  local want=$1 name=$2 line=$3; printf '%s\n' "$line" > "$T/pins.txt"
  if bash "$PC" "$T/pins.txt" "$T" >/dev/null 2>&1; then got=pass; else got=fail; fi
  if [ "$got" = "$want" ]; then echo "PASS  $name"; else echo "FAIL  $name (wanted $want)"; fails=$((fails+1)); fi
}
expect pass "good pin"                         "a|a.bin|$S|https://example.org/a.bin|GPL|x"
expect fail "sha256 mismatch"                  "a|a.bin|$(printf '0%.0s' $(seq 64))|https://example.org/a.bin|GPL|x"
expect fail "sha too short"                    "a|a.bin|abc123|https://example.org/a.bin|GPL|x"
expect fail "file not in cache"                "a|missing.bin|$S|https://example.org/a.bin|GPL|x"
expect fail "url not https"                    "a|a.bin|$S|http://example.org/a.bin|GPL|x"
expect fail "ROCKNIX release image url"        "a|a.bin|$S|https://github.com/ROCKNIX/distribution/releases/download/20261202/ROCKNIX-RK3566.aarch64-20261201-Specific.img.gz|GPL|x"
expect fail "missing licence field"            "a|a.bin|$S|https://example.org/a.bin||x"
expect fail "empty pins file"                  "# nothing"
expect pass "comment and commit pin (file -)"  "$(printf 'c|-|%s|https://github.com/x/y/tree/z|GPL|x\n# c\na|a.bin|%s|https://example.org/a.bin|GPL|x' "$(printf 'a%.0s' $(seq 40))" "$S")"
# the committed pins.txt must be well formed
if bash "$PC" "$HERE/devices/rgds/card/pins.txt" "$T" "$HERE/devices/rgds/card/rocknix-files.txt" --format-only >/dev/null 2>&1; then echo "PASS  committed pins.txt + rocknix-files.txt are well formed"; else echo "FAIL  committed pins.txt is malformed"; fails=$((fails+1)); fi
[ $fails = 0 ] && echo "pincheck tests: all passed" || { echo "pincheck tests: $fails failed"; exit 1; }
