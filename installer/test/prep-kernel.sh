#!/bin/bash
# Fetch a Debian kernel + the modules the VM test needs, into $PWD/{vmlinuz,mods/*.ko,modorder.txt}.
set -eu
docker run --rm -v "$PWD":/out debian:trixie-slim bash -c '
  apt-get update -qq >/dev/null && apt-get install -y -qq --no-install-recommends linux-image-amd64 kmod xz-utils >/dev/null 2>&1
  K=$(ls /lib/modules); cp /boot/vmlinuz-* /out/vmlinuz; echo "$K" > /out/kver
  for m in virtio_pci 9pnet_virtio 9p dummy_hcd libcomposite usb_f_fs usb_f_ncm; do modprobe -S $K --show-depends $m 2>&1; done | awk "!s[\$0]++" | grep ^insmod | cut -d" " -f2 > /out/modorder.raw
  mkdir -p /out/mods; : > /out/modorder.txt
  while read f; do b=$(basename $f); b=${b%.xz}; b=${b%.zst}; case $f in *.xz) xz -dc $f > /out/mods/$b;; *.zst) zstd -dc $f > /out/mods/$b;; *) cp $f /out/mods/$b;; esac; echo $b >> /out/modorder.txt; done < /out/modorder.raw
  chown -R '"$(id -u):$(id -g)"' /out'
