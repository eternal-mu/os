#!/bin/bash
# In the VM: mount the scratch data disk (second virtio disk, label dsdata) and install what tests/modes.sh needs, the way the image
# will carry it later: modes/ under /opt/eternalos, melonDS under /opt/melonds, the user's own files under /storage/eternalos/files
# (copied, owned by the session user; NAND must be writable). The VM image itself is snapshot-only, so nothing persists.
set -euo pipefail
mkdir -p /mnt/dsdata /opt/eternalos /opt/melonds /storage/eternalos/files /usr/lib/systemd/system-sleep
mountpoint -q /mnt/dsdata || mount -o ro /dev/disk/by-label/dsdata /mnt/dsdata
cp -R /mnt/dsdata/modes /opt/eternalos/; cp -R /mnt/dsdata/melonds/. /opt/melonds/
ln -sf /opt/eternalos/modes/eternalos-mode /usr/local/bin/eternalos-mode
ln -sf /opt/eternalos/modes/common/sleep-hook /usr/lib/systemd/system-sleep/eternalos-modes
[ -d /mnt/dsdata/files/ds ] && cp -R /mnt/dsdata/files/. /storage/eternalos/files/
mkdir -p /storage/games; cp /mnt/dsdata/games/* /storage/games/
chown -R kiosk:kiosk /storage; chmod 755 /storage
# some image builds lack alsa-utils, which crashes sysbridge's audio route at start; a no-op amixer keeps sysbridge (and its settings) up for these tests
command -v amixer >/dev/null || { printf '#!/bin/sh\nexit 0\n' > /usr/local/bin/amixer; chmod +x /usr/local/bin/amixer; systemctl reset-failed sysbridge; systemctl restart sysbridge; sleep 3; }
echo "installed: $(ls /storage/eternalos/files/* | wc -l) user files"
