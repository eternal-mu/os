#!/bin/bash
# pincheck.sh <pins.txt> <cache dir> [rocknix-files.txt]: check pins.txt is well formed and every cached file matches its sha256.
# Exit 1 on the first problem. A pin whose file is not in the cache yet counts as a failure unless --format-only is given as 4th arg.
set -euo pipefail
PINS=${1:?pins.txt}; CACHE=${2:?cache dir}; LIST=${3:-}; MODE=${4:-}
n=0
while IFS='|' read -r id file sha url lic use; do
  case $id in ''|'#'*) continue;; esac
  n=$((n+1))
  [ -n "$file" ] && [ -n "$sha" ] && [ -n "$url" ] && [ -n "$lic" ] || { echo "FAIL pin '$id': missing field"; exit 1; }
  echo "$sha" | grep -Eq '^[0-9a-f]{40}$|^[0-9a-f]{64}$' || { echo "FAIL pin '$id': sha is not 64 (or a 40 hex commit) hex digits"; exit 1; }
  case $url in https://*) ;; *) echo "FAIL pin '$id': url is not https"; exit 1;; esac
  case $url in */releases/download/*|*ROCKNIX-*.img*|*rocknix*.img*) echo "FAIL pin '$id': a ROCKNIX release image is never allowed ($url)"; exit 1;; esac
  [ "$file" = - ] && continue
  [ ${#sha} = 64 ] || { echo "FAIL pin '$id': file pin needs a sha256"; exit 1; }
  if [ "$MODE" = --format-only ]; then continue; fi
  [ -f "$CACHE/$file" ] || { echo "FAIL pin '$id': $file not in $CACHE"; exit 1; }
  got=$(sha256sum "$CACHE/$file" | cut -d' ' -f1)
  [ "$got" = "$sha" ] || { echo "FAIL pin '$id': $file sha256 $got, pinned $sha"; exit 1; }
  echo "ok   $id ($file)"
done < "$PINS"
[ $n -gt 0 ] || { echo "FAIL: no pins"; exit 1; }
if [ -n "$LIST" ]; then
  while read -r sha path; do
    [ -n "$sha" ] || continue
    echo "$sha" | grep -Eq '^[0-9a-f]{64}$' || { echo "FAIL $LIST: bad sha for $path"; exit 1; }
    [ "$MODE" = --format-only ] && continue
    f=$CACHE/rocknix/$path; [ -f "$f" ] || { echo "FAIL missing $f"; exit 1; }
    [ "$(sha256sum "$f" | cut -d' ' -f1)" = "$sha" ] || { echo "FAIL $path sha256 mismatch"; exit 1; }
  done < "$LIST"
  echo "ok   $(wc -l < "$LIST") ROCKNIX text files"
fi
echo "pins ok ($n)"
