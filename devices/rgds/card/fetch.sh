#!/bin/bash
# Download every pin of pins.txt (and the ROCKNIX text files of rocknix-files.txt) into cache/ and verify the sha256.
# Retries and falls back to mirrors.txt (tools/fetch_pinned.py); fails on a mismatch and removes the bad file. Never fetches a ROCKNIX release image (pincheck.sh rejects such a URL).
. "$(dirname "$0")/lib.sh"
bash "$CARD_DIR/pincheck.sh" "$CARD_DIR/pins.txt" "$CACHE" "" --format-only >/dev/null || die "pins.txt is malformed"
# get <dest> <sha256> <url> [--mirror <url>...]: tools/fetch_pinned.py (retries with backoff, mirrors, sha256 on every path; a mismatch is final)
get() { python3 -I "$REPO/tools/fetch_pinned.py" "$@" || die "download of $3 failed"; }
while IFS='|' read -r id file sha url _; do
  case $id in ''|'#'*) continue;; esac; [ "$file" = - ] && continue
  if [ -f "$CACHE/$file" ] && [ "$(sha256sum "$CACHE/$file" | cut -d' ' -f1)" = "$sha" ]; then log "have $file"; continue; fi
  log "fetch $file"; mir=(); while read -r m; do mir+=(--mirror "$m"); done < <(awk -F'|' -v id="$id" '$1==id{print $2}' "$CARD_DIR/mirrors.txt")
  get "$CACHE/$file" "$sha" "$url" "${mir[@]}"
done < "$CARD_DIR/pins.txt"
base=https://raw.githubusercontent.com/ROCKNIX/distribution/$ROCKNIX_COMMIT
while read -r sha path; do
  [ -n "$sha" ] || continue; f=$CACHE/rocknix/$path
  if [ -f "$f" ] && [ "$(sha256sum "$f" | cut -d' ' -f1)" = "$sha" ]; then continue; fi
  mkdir -p "$(dirname "$f")"; get "$f" "$sha" "$base/$path"
done < "$CARD_DIR/rocknix-files.txt"
bash "$CARD_DIR/pincheck.sh" "$CARD_DIR/pins.txt" "$CACHE" "$CARD_DIR/rocknix-files.txt" | tail -3
