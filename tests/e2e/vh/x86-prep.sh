#!/bin/bash
# A scratch x86 VM disk for the install-flow e2e: a copy of the dev image, brought up to this checkout's code (tools/imgsync.sh), scrubbed of every system file
# it carried (the dev image is primed with its owner's own HOME data; none of it may stay), set up like a card that was never started (docs/firstboot.md): no
# first-start state, storage config that needs the ETERNALOS volume mounted, an fstab line for the card's exFAT volume, a stand-in for the splash overlay.
#   R=<scratch dir> tests/e2e/vh/x86-prep.sh [SOURCE_IMAGE]       result: $R/out/eternalos.img (+ $R/out/vars.fd is made by run.sh)
set -euo pipefail
HERE=$(cd "$(dirname "$0")/../../.." && pwd); R=${R:?scratch dir}; SRC=${1:-/mnt/build/eternalos/out/eternalos.img}
[ -f "$SRC" ] || { echo "no source image $SRC"; exit 2; }
mkdir -p "$R/out" "$R/mnt"; IMG=$R/out/eternalos.img
cp --reflink=auto --sparse=always "$SRC" "$IMG"
R=$R "$HERE/tools/imgsync.sh" >"$R/imgsync.log" 2>&1 || { tail -5 "$R/imgsync.log"; exit 3; }
M=$R/mnt; L=$(sudo losetup -fP --show "$IMG")
cleanup() { mountpoint -q "$M" && sudo umount "$M"; sudo losetup -d "$L"; }; trap cleanup EXIT
sudo mount "${L}p2" "$M"
AZ=$M/home/kiosk/.local/share/azahar-emu
for d in nand nand.primed sdmc sysdata; do [ -d "$AZ/$d" ] && sudo find "${AZ:?}/$d" -mindepth 1 -delete; done
sudo mkdir -p "$AZ/nand" "$AZ/sdmc" "$AZ/sysdata"; sudo chown -R 1000:1000 "$AZ/nand" "$AZ/sdmc" "$AZ/sysdata"
sudo find "$M" -xdev \( -name 'aes_keys*' -o -name 'boot9.bin' -o -name 'boot11.bin' -o -name '*.cia' -o -name 'secret_sector.bin' \) -not -path "$M/usr/share/doc/*" -print -delete > "$R/scrubbed.txt"
sudo mkdir -p "$M/var/lib/eternalos" "$M/storage/eternalos" "$M/etc/eternalos"
sudo find "$M/var/lib/eternalos" -mindepth 1 -name 'firstboot.json' -delete
printf '%s' '{"storage":{"path":"/storage/eternalos","need_mount":true}}' | sudo tee "$M/etc/eternalos/firstboot.json" >/dev/null
grep -q 'LABEL=ETERNALOS' "$M/etc/fstab" || echo 'LABEL=ETERNALOS /storage/eternalos exfat uid=1000,gid=1000,umask=0022,nofail 0 0' | sudo tee -a "$M/etc/fstab" >/dev/null
sudo tee "$M/usr/local/bin/fb-splash-stub" >/dev/null <<'U'
#!/bin/bash
mkdir -p /run/eternalos; chmod 777 /run/eternalos
until [ -e /run/eternalos/fade ]; do sleep .2; done
touch /run/eternalos/splash-done; chmod 666 /run/eternalos/* 2>/dev/null
U
sudo chmod 755 "$M/usr/local/bin/fb-splash-stub"
[ -f "$M/etc/eternalos/splash.conf" ] || echo "Virtual-1 0 0" | sudo tee "$M/etc/eternalos/splash.conf" >/dev/null
sudo tee "$M/etc/systemd/system/fb-splash-stub.service" >/dev/null <<'U'
[Unit]
Description=test stand-in for the splash overlay
Before=kiosk.service
[Service]
ExecStart=/usr/local/bin/fb-splash-stub
[Install]
WantedBy=multi-user.target
U
sudo ln -sf /etc/systemd/system/fb-splash-stub.service "$M/etc/systemd/system/multi-user.target.wants/fb-splash-stub.service"
sync; echo "prepared $IMG; scrubbed $(wc -l < "$R/scrubbed.txt") named system files"
