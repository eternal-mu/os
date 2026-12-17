#!/usr/bin/env python3
"""One card for both handhelds (docs/one-card.md): the partition table and the RP5's boot entry. Used by assemble.sh only when ONE_CARD=1; the default RG DS card never reads this.

  onecard.py sfdisk ESP_M BOOT_M SYS_M DATA_M GAMES_M [RP5_M]   the sfdisk script of the combined card (stdout)
  onecard.py bls VERSION                                        the RP5 boot entry loader/entries/eternalos.conf (stdout)

The RG DS half is the shipped card unchanged: same names, same start sectors, same sizes, loader area LBA 64..32767 free, partitions 1..7 as in docs/image.md.
`rp5boot` is added as partition NUMBER 8 but placed on the disk BEFORE `games`: `games` stays partition 7 and the last one on the disk (first boot grows it,
card/overlay/etc/eternalos/storage.sh checks both)."""
import sys

S0 = 32768                      # first partition: after the Rockchip loader area (idbloader LBA 64, u-boot.itb LBA 16384), the same start ROCKNIX's own images use
SECT = 2048                     # sectors per MiB
ESP_TYPE = "C12A7328-F81F-11D2-BA4B-00A0C93EC93B"
LINUX = "0FC63DAF-8483-4772-8E79-3D69D8477DE4"
BASIC = "EBD0A0A2-B9E5-4433-87C0-68B6B72699C7"
RP5_M = 512                     # FAT: kernel, device trees, initrd and the RP5's devpack (modules, firmware); an estimate until the first RP5 kernel build


def layout(esp_m, boot_m, sys_m, data_m, games_m, rp5_m=0):
    """[(number, name, start, size, type, attrs)] in disk order; rp5_m = 0 is the shipped RG DS card (7 partitions)."""
    parts, at = [], S0

    def add(num, name, m, typ, attrs=""):
        nonlocal at
        parts.append((num, name, at, m * SECT, typ, attrs))
        at += m * SECT
    add(1, "esp", esp_m, ESP_TYPE, "LegacyBIOSBootable")
    add(2, "boot_a", boot_m, LINUX); add(3, "boot_b", boot_m, LINUX)
    add(4, "system_a", sys_m, LINUX); add(5, "system_b", sys_m, LINUX)
    add(6, "data", data_m, LINUX)
    if rp5_m:
        add(8, "rp5boot", rp5_m, LINUX)
    add(7, "games", games_m, BASIC)
    return parts


def total_sectors(parts):
    return parts[-1][2] + parts[-1][3] + SECT       # 1 MiB spare for the backup GPT, as assemble.sh


def sfdisk_script(parts):
    out = ["label: gpt", "first-lba: 34"]
    for num, name, start, size, typ, attrs in parts:
        a = f', attrs="{attrs}"' if attrs else ""
        out.append(f'img{num} : start={start}, size={size}, type={typ}, name="{name}"{a}')   # the numeric suffix is the partition number
    return "\n".join(out) + "\n"


def bls(version):
    """Boot Loader Specification entry the RP5's boot loader reads (ROCKNIX's SM8250 image ships the same shape: title, version, linux, options). initrd is OUR initramfs."""
    return (f"title      EternalOS\nversion    {version}\nlinux      /KERNEL\ninitrd     /initrd.img\n"
            "options    quiet rootwait console=tty0 video=efifb:off loglevel=3 panic=5\n")


if __name__ == "__main__":
    a = sys.argv[1:]
    if len(a) >= 6 and a[0] == "sfdisk":
        sys.stdout.write(sfdisk_script(layout(*map(int, a[1:6]), int(a[6]) if len(a) > 6 else RP5_M)))
    elif len(a) == 2 and a[0] == "bls":
        sys.stdout.write(bls(a[1]))
    else:
        raise SystemExit(__doc__)
