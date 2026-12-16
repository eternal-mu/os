#!/bin/bash
# Download every pin of pins.txt (and the ROCKNIX text files of rocknix-files.txt) into cache/ and verify the sha256.
# Fails on a mismatch and removes the bad file. Never fetches a ROCKNIX release image (pincheck.sh rejects such a URL).
. "$(dirname "$0")/lib.sh"
bash "$CARD_DIR/pincheck.sh" "$CARD_DIR/pins.txt" "$CACHE" "" --format-only >/dev/null || die "pins.txt is malformed"
while IFS='|' read -r id file sha url _; do
  case $id in ''|'#'*) continue;; esac; [ "$file" = - ] && continue
  if [ -f "$CACHE/$file" ] && [ "$(sha256sum "$CACHE/$file" | cut -d' ' -f1)" = "$sha" ]; then log "have $file"; continue; fi
  log "fetch $file"; curl -fSL --retry 3 -o "$CACHE/$file.part" "$url" || die "download of $url failed"
  got=$(sha256sum "$CACHE/$file.part" | cut -d' ' -f1)
  if [ "$got" != "$sha" ]; then find "$CACHE" -maxdepth 1 -name "$file.part" -delete; die "$file: sha256 $got, pinned $sha"; fi
  mv "$CACHE/$file.part" "$CACHE/$file"
done < "$CARD_DIR/pins.txt"
base=https://raw.githubusercontent.com/ROCKNIX/distribution/$ROCKNIX_COMMIT
while read -r sha path; do
  [ -n "$sha" ] || continue; f=$CACHE/rocknix/$path
  if [ -f "$f" ] && [ "$(sha256sum "$f" | cut -d' ' -f1)" = "$sha" ]; then continue; fi
  mkdir -p "$(dirname "$f")"; curl -fsSL --retry 3 -o "$f" "$base/$path" || die "download of $path failed"
  [ "$(sha256sum "$f" | cut -d' ' -f1)" = "$sha" ] || { find "$(dirname "$f")" -maxdepth 1 -name "$(basename "$f")" -delete; die "$path: sha256 mismatch"; }
done < "$CARD_DIR/rocknix-files.txt"
bash "$CARD_DIR/pincheck.sh" "$CARD_DIR/pins.txt" "$CACHE" "$CARD_DIR/rocknix-files.txt" | tail -3
