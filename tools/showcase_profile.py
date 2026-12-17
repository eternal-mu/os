"""Finish an empty showcase file system. Inputs are system software only."""

import shutil
import sys
from pathlib import Path

import guestcfg


def firmware(source, target, *, dsi=False):
    fw = bytearray(source.read_bytes())
    off = guestcfg.fw_user_offset(fw)
    # DSi also has three extended slots before the legacy wireless records.
    start = off - (0xA00 if dsi else 0x400)
    fw[start:off] = bytes(off - start)
    fw[off : off + 0x200] = guestcfg.fw_user_make("EternalOS") * 2
    target.write_bytes(fw)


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
    firmware(ds / "firmware.bin", target / "firmware.bin")
    dsi = tree / "system/dsi"
    if dsi.is_dir():
        firmware(Path("/dsi/firmware.bin"), dsi / "firmware.bin", dsi=True)
    (tree / "showcase").write_text("EternalOS\n")


if __name__ == "__main__":
    build(*map(Path, sys.argv[1:]))
