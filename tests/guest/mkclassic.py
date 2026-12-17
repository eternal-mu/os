"""Dummy games for the classic-console tests: generated files whose headers carry only the fields games/consoles.py checks (magic, header
checksums, internal-header score, console-name string). No game data, no logos, no name of any game; every byte is a counter or zero.
`python3 tests/guest/mkclassic.py DIR` writes one file per system there (the VM check, tests/classic-vm.sh, uses them)."""
import io, os, struct, sys, zipfile


def nes(prg=2, chr_=1):
    return b"NES\x1a" + bytes([prg, chr_, 0, 0]) + b"\0" * 8 + bytes(i & 255 for i in range(prg * 16384 + chr_ * 8192))


def gb(color=False, size=32768):
    b = bytearray(size)
    b[0x100:0x104] = bytes([0x00, 0xC3, 0x50, 0x01])               # nop; jp 0x150
    b[0x104:0x108] = bytes([0xCE, 0xED, 0x66, 0x66])                # mGBA's GBIsROM checks these 4 logo bytes (not the whole logo); without them the load fails and RetroArch shows its dummy core
    b[0x150:0x15A] = bytes([0x3E, 0x00, 0xE0, 0x47, 0x3E, 0x91, 0xE0, 0x40, 0x18, 0xFE])   # BGP = 0 (all white), LCDC = 0x91, jr -2: a white picture (the VM check measures its size)
    for i in range(0x134, 0x143): b[i] = 0x41 + (i & 7)          # title bytes
    b[0x143] = 0x80 if color else 0
    b[0x147], b[0x148] = 0, 0                                      # ROM only, 32 KiB
    x = 0
    for i in range(0x134, 0x14D): x = (x - b[i] - 1) & 255
    b[0x14D] = x                                                   # header checksum
    return bytes(b)


def gba(size=0x2000):
    b = bytearray(size)
    b[0:4] = bytes([0x2E, 0, 0, 0xEA])                             # the entry branch (ARM B +0xB8): mGBA's GBAIsROM only loads a file that starts with it (found in the VM)
    for i in range(0xA0, 0xAC): b[i] = 0x41 + (i & 7)             # title
    b[0xB2] = 0x96                                                 # fixed value
    x = 0
    for i in range(0xA0, 0xBD): x = (x - b[i]) & 255
    b[0xBD] = (x - 0x19) & 255                                     # complement check
    return bytes(b)


def snes(hirom=False, copier=False, size=0x20000):
    """size is the ROM size (a power of two, 128 KiB or more); the internal header sits at 0x7FC0 (LoROM) or 0xFFC0 (HiROM), +0x200 behind a copier header."""
    b = bytearray(size)
    h = 0xFFC0 if hirom else 0x7FC0
    for i in range(21): b[h + i] = 0x41 + (i % 26)
    b[h + 0x15] = 0x21 if hirom else 0x20                          # map mode
    b[h + 0x17] = 0x07                                             # ROM size 2^7 KiB
    chk = 0x1234
    b[h + 0x1C:h + 0x20] = struct.pack("<HH", chk ^ 0xFFFF, chk)
    return (b"\0" * 512 if copier else b"") + bytes(b)


def md(size=0x20000, name=b"SEGA MEGA DRIVE "):
    b = bytearray(size)
    b[0x100:0x100 + len(name)] = name
    return bytes(b)


def pce(size=0x20000):
    return bytes((i * 7) & 255 for i in range(size))


def zipped(inner_name, data, extra=()):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(inner_name, data)
        for n, d in extra: z.writestr(n, d)
    return out.getvalue()


def n64(order="z64", size=0x10000):
    b = bytearray(size)
    b[:4] = {"z64": b"\x80\x37\x12\x40", "v64": b"\x37\x80\x40\x12", "n64": b"\x40\x12\x37\x80"}[order]
    return bytes(b)


def disc(sysid=b"PLAYSTATION", raw=False, size=0x60000):
    """An ISO 9660 image whose volume descriptor names `sysid` (a PSP game says PSP GAME); raw=True uses 2352-byte sectors (sync + header before each 2048)."""
    sec = 2352 if raw else 2048
    pre = 16 if raw else 0
    b = bytearray(size)
    o = 16 * sec + pre
    b[o:o + 6] = b"\x01CD001"
    b[o + 8:o + 8 + len(sysid)] = sysid
    return bytes(b)


def sega_disc(name=b"SEGA SEGASATURN ", raw=False, size=0x10000):
    b = bytearray(size)
    o = 16 if raw else 0
    b[o:o + len(name)] = name
    return bytes(b)


def cue(image="dummy.bin"):
    return ('FILE "%s" BINARY\n  TRACK 01 MODE2/2352\n    INDEX 01 00:00:00\n' % image).encode()


def cso(size=4096):
    return b"CISO" + b"\0" * (size - 4)


def pbp(kind="psp", size=4096):
    """A PSP EBOOT.PBP: "\\0PBP", version, eight section offsets (PARAM.SFO, ICON0, ICON1, PIC0, PIC1, SND0, DATA.PSP, DATA.PSAR).
    kind "psp": a homebrew (DATA.PSP is an ELF, no DATA.PSAR); "psn": a PSP game package (DATA.PSAR "NPUMDIMG"); "ps1": a PlayStation
    package (DATA.PSAR "PSISOIMG"); "bad": offsets point outside the file."""
    head, body = 40, bytearray(size - 40)
    body[0:4] = b"\x7fELF" if kind != "ps1" else b"~PSP"
    psar = {"psp": size, "psn": 1024, "ps1": 1024, "bad": size * 4}[kind]
    if kind in ("psn", "ps1"):
        body[psar - head:psar - head + 8] = b"NPUMDIMG" if kind == "psn" else b"PSISOIMG"
    offs = [head] * 7 + [psar]
    return b"\0PBP" + struct.pack("<I8I", 0x10000, *offs) + bytes(body)


def gdi():
    return b"3\n1 0 4 2352 track01.bin 0\n2 450 0 2352 track02.raw 0\n3 45000 4 2352 track03.bin 0\n"


ALL = {"dummy-nes.nes": nes, "dummy-gb.gb": gb, "dummy-gbc.gbc": lambda: gb(True), "dummy-gba.gba": gba, "dummy-snes.sfc": snes,
       "dummy-md.md": md, "dummy-pce.pce": pce,
       "dummy-n64.z64": n64, "dummy-psp.cso": cso, "dummy-psp.pbp": pbp, "dummy-ps1.iso": disc, "dummy-saturn.iso": sega_disc,
       "dummy-dc.iso": lambda: sega_disc(b"SEGA SEGAKATANA ")}


def write_all(d):
    os.makedirs(d, exist_ok=True)
    for n, f in ALL.items():
        with open(os.path.join(d, n), "wb") as fh: fh.write(f())


if __name__ == "__main__":
    write_all(sys.argv[1])
