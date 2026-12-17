"""Finish an empty showcase file system. Inputs are system software only."""

import shutil
import sys
from pathlib import Path

import guestcfg


def build(tree, ds):
    nand = tree / "home/kiosk/.local/share/azahar-emu/nand"
    titles = nand / ("0" * 32) / "title"
    system = {
        "00040010",
        "0004001b",
        "00040030",
        "0004009b",
        "000400db",
        "00040130",
        "00040138",
        "00048005",
        "0004800f",
    }
    if not {p.name for p in titles.iterdir()} <= system or not (titles / "00040030").is_dir():
        raise ValueError("expected only system titles")
    target = tree / "system/ds"
    target.mkdir()
    for name in ("bios7.bin", "bios9.bin"):
        shutil.copyfile(ds / name, target / name)
    fw = bytearray((ds / "firmware.bin").read_bytes())
    off = guestcfg.fw_user_offset(fw)
    fw[off - 0x400 : off] = bytes(0x400)
    fw[off : off + 0x200] = guestcfg.fw_user_make("EternalOS") * 2
    (target / "firmware.bin").write_bytes(fw)
    (tree / "showcase").write_text("EternalOS\n")


if __name__ == "__main__":
    build(*map(Path, sys.argv[1:]))
