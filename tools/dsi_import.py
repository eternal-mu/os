#!/usr/bin/env python3
"""EternalOS DSi Menu tiles: add/remove EternalOS titles (the Settings applet, DSi-mode homebrew) in EternalOS' WORKING COPY of the
user's DSi NAND, and keep the map file melonDS' launch hook reads (melonds/eternalos/dsi_launch.h, docs/ds-dsi-applets.md s.1).

  dsi-import add <app.nds> --code ZDxx [--name NAME]   copy the .nds with an EternalOS title ID, import it, record it in the map
  dsi-import remove ZDxx                               remove the title from the NAND copy, its map entry and its .nds copy
  dsi-import list                                      the map, and the EternalOS titles the NAND copy holds

Paths under --root (default /storage/eternalos):
  system/dsi/nand.bin, bios7i.bin   the user's own files: read only, never written
  state/dsi/nand.bin                EternalOS' working copy (created from the user's NAND on first use)
  state/dsi/titles/<code>.nds       the tile copies (the .nds with its header's title ID set to 00030004-<code>)
  state/dsi/eternalos-titles.tsv       the map: title-lo hex, sha1, .nds path, name
The NAND edits (import/delete with melonDS' own NAND code) run as `melonDS --eternalos-dsi-nand ...` (--melonds or $ETERNALOS_MELONDS).
Re-running is idempotent. Anything outside the EternalOS title range (category 00030004, game code "ZD??") is refused."""
import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys

CATEGORY = 0x00030004
MIN_NAND = 0x10EE00 + 0x100000  # anything smaller is not a DSi NAND image
CODE_RE = re.compile(r"^ZD[0-9A-Z]{2}$")


class ImportError_(Exception):
    pass


def crc16(b, v=0xFFFF):
    for x in b:
        v ^= x
        for _ in range(8):
            v = (v >> 1) ^ (0xA001 if v & 1 else 0)
    return v


def code_to_lo(code):
    if not CODE_RE.match(code or ""):
        raise ImportError_(f"title code {code!r} is outside the EternalOS range (ZD + two of 0-9/A-Z)")
    return code.encode().hex()


def tile_copy(src_bytes, code):
    """The .nds with its header's title ID set to 00030004-<code> (game code, TWL title ID, header CRC). DSi-mode only."""
    code_to_lo(code)
    if len(src_bytes) < 0x1000:
        raise ImportError_("not a DSi .nds (no 4 KiB TWL header)")
    if not src_bytes[0x12] & 2:
        raise ImportError_("not a DSi-mode .nds (unit code has no DSi bit)")
    h = bytearray(src_bytes)
    h[0x0C:0x10] = code.encode()
    h[0x230:0x234] = code.encode()[::-1]
    h[0x234:0x238] = CATEGORY.to_bytes(4, "little")
    h[0x15E:0x160] = crc16(h[:0x15E]).to_bytes(2, "little")
    return bytes(h)


def read_map(path):
    rows = []
    if os.path.exists(path):
        for line in open(path, encoding="utf-8"):
            f = line.rstrip("\n").split("\t")
            if line.startswith("#") or len(f) < 3:
                continue
            rows.append({"lo": f[0], "sha1": f[1], "path": f[2], "name": f[3] if len(f) > 3 else ""})
    return rows


def write_atomic(path, data):
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def write_map(path, rows):
    text = "# EternalOS DSi titles (tools/dsi-import): title-lo\tsha1\tnds\tname\n" + "".join(
        f"{r['lo']}\t{r['sha1']}\t{r['path']}\t{r['name']}\n" for r in sorted(rows, key=lambda r: r["lo"]))
    write_atomic(path, text.encode())


class Ctx:
    def __init__(self, root, melonds):
        self.root = root
        self.user_nand = os.path.join(root, "system/dsi/nand.bin")
        self.bios7 = os.path.join(root, "system/dsi/bios7i.bin")
        self.state = os.path.join(root, "state/dsi")
        self.nand = os.path.join(self.state, "nand.bin")
        self.titles = os.path.join(self.state, "titles")
        self.map = os.path.join(self.state, "eternalos-titles.tsv")
        self.melonds = melonds

    def ensure_nand(self):
        """The working copy; created from the user's NAND on first use. Never touches the user's file."""
        if os.path.exists(self.nand):
            if os.path.getsize(self.nand) < MIN_NAND:
                raise ImportError_(f"{self.nand} is empty or not a DSi NAND: left as is, nothing changed")
            return
        if not os.path.isfile(self.user_nand) or os.path.getsize(self.user_nand) < MIN_NAND:
            raise ImportError_(f"no DSi NAND at {self.user_nand} (or it is empty): nothing changed")
        os.makedirs(self.state, exist_ok=True)
        tmp = self.nand + ".tmp"
        shutil.copyfile(self.user_nand, tmp)
        os.replace(tmp, self.nand)

    def nand_cli(self, *args):
        if os.path.realpath(self.nand) == os.path.realpath(self.user_nand):
            raise ImportError_("refusing to edit the user's own NAND")
        r = subprocess.run([self.melonds, "--eternalos-dsi-nand", args[0], "--nand", self.nand, "--bios7", self.bios7, *args[1:]],
                           capture_output=True, text=True)
        if r.returncode != 0:
            raise ImportError_(f"NAND edit failed: {r.stderr.strip() or r.returncode}")
        return r.stdout

    def add(self, src, code, name):
        lo = code_to_lo(code)
        data = tile_copy(open(src, "rb").read(), code)
        self.ensure_nand()
        os.makedirs(self.titles, exist_ok=True)
        dst = os.path.join(self.titles, code + ".nds")
        if not (os.path.exists(dst) and open(dst, "rb").read() == data):
            write_atomic(dst, data)
        out = [l for l in self.nand_cli("import", dst).splitlines() if l.startswith(("imported ", "unchanged "))]
        sha = hashlib.sha1(data).hexdigest()
        rows = [r for r in read_map(self.map) if r["lo"] != lo]
        rows.append({"lo": lo, "sha1": sha, "path": dst, "name": name or code})
        write_map(self.map, rows)
        return "\n".join(out)

    def remove(self, code):
        lo = code_to_lo(code)
        if not os.path.exists(self.nand):
            raise ImportError_(f"no working NAND at {self.nand}: nothing to remove")
        self.nand_cli("remove", lo)
        rows = read_map(self.map)
        write_map(self.map, [r for r in rows if r["lo"] != lo])
        p = os.path.join(self.titles, code + ".nds")
        if os.path.exists(p):
            os.remove(p)
        return f"removed {lo}"

    def list(self):
        lines = [f"map {r['lo']} {r['sha1']} {r['name']}" for r in read_map(self.map)]
        if os.path.exists(self.nand):
            lines += ["nand " + l.replace("\t", " ") for l in self.nand_cli("list").splitlines() if re.match(r"^[0-9a-f]{8}\t", l)]
        return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", default="/storage/eternalos")
    ap.add_argument("--melonds", default=os.environ.get("ETERNALOS_MELONDS", "melonDS"))
    sp = ap.add_subparsers(dest="cmd", required=True)
    a = sp.add_parser("add"); a.add_argument("nds"); a.add_argument("--code", required=True); a.add_argument("--name", default="")
    r = sp.add_parser("remove"); r.add_argument("code")
    sp.add_parser("list")
    o = ap.parse_args(argv)
    c = Ctx(o.root, o.melonds)
    try:
        print(c.add(o.nds, o.code, o.name) if o.cmd == "add" else c.remove(o.code) if o.cmd == "remove" else c.list())
    except (ImportError_, OSError) as e:
        print(f"dsi-import: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
