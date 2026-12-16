#!/bin/bash
# In the VM: mount the scratch data disk (second virtio disk, label dsdata) and copy in what the IMAGE does not carry: the user's own
# system files (/storage/eternalos/system/<mode>/, owned by the session user; NAND must be writable) and the test homebrew. modes/, melonDS and
# its libraries come from the image itself (/opt/eternalos, /opt/melonds). The VM image is snapshot-only, so nothing persists.
set -euo pipefail
mkdir -p /mnt/dsdata /storage/eternalos/system /storage/games
mountpoint -q /mnt/dsdata || mount -o ro /dev/disk/by-label/dsdata /mnt/dsdata
[ -d /mnt/dsdata/system/ds ] && cp -R /mnt/dsdata/system/. /storage/eternalos/system/
cp /mnt/dsdata/games/* /storage/games/
chown -R kiosk:kiosk /storage; chmod 755 /storage
# some image builds lack alsa-utils, which crashes sysbridge's audio route at start; a no-op amixer keeps sysbridge (and its settings) up for these tests
command -v amixer >/dev/null || { printf '#!/bin/sh\nexit 0\n' > /usr/local/bin/amixer; chmod +x /usr/local/bin/amixer; systemctl reset-failed sysbridge; systemctl restart sysbridge; sleep 3; }
test -x /opt/melonds/melonDS && test -x /usr/local/bin/eternalos-mode || { echo "image lacks melonDS or eternalos-mode"; exit 1; }
echo "installed: $(ls /storage/eternalos/system/* | wc -l) user files"
