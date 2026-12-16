#!/bin/bash
# Install the settings app CIA onto an Azahar device (ROCKNIX) the way Azahar's own CIA install lays it out, over ssh.
#   tools/install-app.sh <app.cia> <ssh-host>
# Azahar keeps no title.db for us (it scans the title dirs and nand/dbs/ticket.db), so an install is exactly:
#   sdmc/Nintendo 3DS/<id0>/<id1>/title/<hi>/<lo>/content/{00000000.tmd,<cid>.app}   and   nand/dbs/ticket.db/<tid>.<ticketid>.tik
# Only those files are sent (tar of a staging tree, no macOS ._* files), and only that title's dirs on the card are replaced.
# It also removes a stale NAND copy of the same title (an early hand install put one there), but only if it holds nothing but
# content <cid>.app / .tmd files (and their macOS ._ twins); anything else in it and it is left alone and reported.
# Needs HOME restarted afterwards to list the title (Azahar scans at start); this script never touches the running Azahar.
# env: SSH_OPTS (extra ssh options), AZAHAR_USER (default /storage/roms/3ds/azahar on the device), INSTALL_APP_SSH (default ssh; tests stub it).
set -euo pipefail
[ $# -eq 2 ] || { echo "usage: $0 <app.cia> <ssh-host>" >&2; exit 2; }
CIA=$1; HOST=$2
H=$(cd "$(dirname "$0")/.." && pwd)
SSH=${INSTALL_APP_SSH:-ssh}
SSH_OPTS=${SSH_OPTS:-}   # e.g. SSH_OPTS="-F $BENCH_SSH_CONFIG"
USER_DIR=${AZAHAR_USER:-/storage/roms/3ds/azahar}
[ -f "$CIA" ] || { echo "no such CIA: $CIA" >&2; exit 2; }
T=$(mktemp -d)
trap 'find "${T:?}" -mindepth 1 -delete; rmdir "${T:?}"' EXIT

# 1. Lay the title out locally with the same code the Mac VM install uses (tmd + decrypted .app + ticket).
TID=$(python3 -I "$H/tools/install_app.py" "$T/user" "$CIA" | tail -1)
[[ $TID =~ ^[0-9A-F]{16}$ ]] || { echo "bad title id from install_app.py: $TID" >&2; exit 1; }
HI=$(echo "${TID:0:8}" | tr A-F a-f); LO=$(echo "${TID:8:8}" | tr A-F a-f)
Z=00000000000000000000000000000000
mkdir -p "$T/stage/sd" "$T/stage/nand/dbs/ticket.db"
cp -R "$T/user/sdmc/Nintendo 3DS/$Z/$Z/title" "$T/stage/sd/title"
cp "$T/user/nand/dbs/ticket.db/$TID".*.tik "$T/stage/nand/dbs/ticket.db/"
find "$T/stage" -name '._*' -delete
(cd "$T/stage" && find . -type f | sort)

# 2. Replace this title's SD dir and ticket on the device; extract into the card's own tree, nothing else.
export COPYFILE_DISABLE=1
tar -C "$T/stage" -cf "$T/stage.tar" sd nand
# shellcheck disable=SC2086
$SSH $SSH_OPTS "$HOST" "set -eu
  wipe() { [ -d \"\$1\" ] && find \"\$1\" -mindepth 1 -delete && rmdir \"\$1\"; return 0; }
  U='$USER_DIR'; S=\"\$U/sdmc/Nintendo 3DS/$Z/$Z/title/$HI/$LO\"; N=\"\$U/nand/$Z/title/$HI/$LO\"
  test -d \"\$U/sdmc\" && test -d \"\$U/nand\"
  wipe \"\${S:?}\"
  mkdir -p \"\$S\" \"\$U/nand/dbs/ticket.db\"
  rm -f \"\$U\"/nand/dbs/ticket.db/$TID.*.tik
  d=\$(mktemp -d); tar -C \"\$d\" -xf -
  cp -R \"\$d\"/sd/title/$HI/$LO/. \"\$S\"/
  cp \"\$d\"/nand/dbs/ticket.db/*.tik \"\$U/nand/dbs/ticket.db/\"
  find \"\${d:?}\" -mindepth 1 -delete; rmdir \"\$d\"
  find \"\$S\" -name '._*' -delete
  if [ -d \"\$N\" ]; then
    other=; for f in \$(find \"\$N\" -type f | tr ' ' '?'); do
      case \"\$f\" in \"\$N\"/content/*.app|\"\$N\"/content/*.tmd) ;; *) other=\"\$other \$f\" ;; esac
    done
    if [ -z \"\$other\" ]; then wipe \"\${N:?}\"; echo 'removed stale NAND copy'; else echo \"left NAND copy, it holds other files: \$other\"; fi
  fi
  find \"\$S\" -type f | sed 's#^.*/title/##'" < "$T/stage.tar"
echo "installed $TID on $HOST; restart HOME to list it"
