#!/bin/bash
# Unit test of tools/img-edit.sh with fake sudo/losetup/mount/umount/docker (no VM, no root, no image contents).   bash tests/firstboot/img-edit-test.sh
H=$(cd "$(dirname "$0")/../.." && pwd); fail=0
ok() { echo "PASS  $*"; }; bad() { echo "FAIL  $*"; fail=1; }
W=$(mktemp -d); : "${W:?}"; trap 'find "${W:?}" -mindepth 1 -delete; rmdir "$W"' EXIT
mkdir -p "$W/bin" "$W/work"; : > "$W/work/a.img"
for c in losetup mount umount; do printf '#!/bin/bash\necho "%s $*" >> "$FAKE/calls"\n[ "%s" = losetup ] && [ "$1" = -fP ] && echo /dev/loop9\n[ -n "$FAIL_ON" ] && [ "$FAIL_ON" = "%s" ] && exit 1\nexit 0\n' $c $c $c > "$W/bin/$c"; done
printf '#!/bin/bash\nexec "$@"\n' > "$W/bin/sudo"
printf '#!/bin/bash\necho "docker $*" >> "$FAKE/calls"\n' > "$W/bin/docker"
chmod +x "$W"/bin/*; export FAKE=$W PATH="$W/bin:$PATH"; E=$H/tools/img-edit.sh

: > "$W/calls"; IMG_EDIT_MODE=linux "$E" "$W/work/a.img" 'test -n "$G" && exit 7'; rc=$?
[ $rc = 7 ] && ok "linux: the snippet's status comes back, with G set" || bad "linux rc=$rc"
grep -q 'losetup -fP --show' "$W/calls" && grep -q 'mount /dev/loop9p2' "$W/calls" && grep -q '^umount' "$W/calls" && grep -q 'losetup -d /dev/loop9' "$W/calls" \
  && ok "linux: attach, mount p2, unmount, detach" || bad "linux calls: $(cat "$W/calls")"
: > "$W/calls"; FAIL_ON=mount IMG_EDIT_MODE=linux "$E" "$W/work/a.img" 'echo ran' >/dev/null; rc=$?
{ [ $rc != 0 ] && grep -q 'losetup -d' "$W/calls"; } && ok "linux: a failed mount detaches the loop and does not run the snippet" || bad "mount failure rc=$rc"
"$E" "$W/work/none.img" 'true' 2>/dev/null; [ $? = 2 ] && ok "missing image is refused" || bad "missing image"
"$E" "$W/work/a.img" 2>/dev/null; [ $? != 0 ] && ok "empty script is refused" || bad "empty script"
: > "$W/calls"; ETERNALOS_WORK=$W/work IMG_EDIT_MODE=mac IMG_EDIT_EXTRA_RO=/priv "$E" "$W/work/a.img" 'true'
grep -q -- "--privileged -v $W/work:$W/work -v /priv:/priv:ro" "$W/calls" && ok "mac: container with the work dir and the read-only extra" || bad "mac calls: $(cat "$W/calls")"
ETERNALOS_WORK=$W/work IMG_EDIT_MODE=mac "$E" /etc/hosts 'true' 2>/dev/null; [ $? = 2 ] && ok "mac: an image outside the work dir is refused" || bad "mac outside"
IMG_EDIT_MODE=bogus "$E" "$W/work/a.img" true 2>/dev/null; [ $? = 2 ] && ok "unknown mode is refused" || bad "mode"
exit $fail
