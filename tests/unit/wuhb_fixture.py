"""Builds a .wuhb bundle from a dict of {path: bytes} in the layout wuhbtool writes (devkitPro wut): the 0x50-byte header ("WUHB", the rest big-endian), a
data partition, then the directory and file tables with their (here empty) hash tables. Our own bytes only; the layout is the one Other's reader and
tests/other/guest/build.sh's real bundle have (checked against that bundle by hand). `raw_entries` lets a test write entries the reader must refuse."""
import struct

EMPTY = 0xFFFFFFFF


def _pad(b):
    return b + bytes(-len(b) % 4)


def build(files, raw_dirs=None, raw_files=None):
    """files {"code/root.rpx": bytes, ...}. -> bundle bytes. raw_dirs / raw_files: extra {name: ...} entries put in the root with the given (unchecked) name."""
    tree = {}
    for p, data in files.items():
        node = tree
        parts = p.split("/")
        for d in parts[:-1]:
            node = node.setdefault(d, {})
        node[parts[-1]] = data
    part, dtab, ftab = bytearray(), bytearray(), bytearray()

    def add(node, name, parent):
        """-> dir entry offset. Writes this dir, then its files and subdirs."""
        off = len(dtab)
        nm = name.encode()
        dtab.extend(bytes(24) + _pad(nm))
        files_ = [(k, v) for k, v in node.items() if isinstance(v, bytes)]
        dirs_ = [(k, v) for k, v in node.items() if isinstance(v, dict)]
        foffs = []
        for k, v in files_:
            fo = len(ftab)
            while len(part) % 16:
                part.append(0)
            fnm = k.encode()
            ftab.extend(struct.pack(">IIQQII", off, EMPTY, len(part), len(v), 0, len(fnm)) + _pad(fnm))
            part.extend(v)
            foffs.append(fo)
        for a, b in zip(foffs, foffs[1:]):
            struct.pack_into(">I", ftab, a + 4, b)
        doffs = [add(v, k, off) for k, v in dirs_]
        for a, b in zip(doffs, doffs[1:]):
            struct.pack_into(">I", dtab, a + 4, b)
        struct.pack_into(">IIIIII", dtab, off, parent, EMPTY, doffs[0] if doffs else EMPTY, foffs[0] if foffs else EMPTY, 0, len(nm))
        return off

    add(tree, "", 0)
    for name, v in (raw_dirs or {}).items():                  # a hostile directory name, a child of the root
        off = len(dtab)
        nm = name.encode()
        dtab.extend(struct.pack(">IIIIII", 0, struct.unpack_from(">I", dtab, 8)[0], EMPTY, EMPTY, 0, len(nm)) + _pad(nm))
        struct.pack_into(">I", dtab, 8, off)
    for name, data in (raw_files or {}).items():              # a hostile file name in the root
        fo = len(ftab)
        while len(part) % 16:
            part.append(0)
        nm = name.encode()
        first = struct.unpack_from(">I", dtab, 12)[0]
        ftab.extend(struct.pack(">IIQQII", 0, first, len(part), len(data), 0, len(nm)) + _pad(nm))
        part.extend(data)
        struct.pack_into(">I", dtab, 12, fo)
    pof = 512
    dht, fht = struct.pack(">I", EMPTY), struct.pack(">I", EMPTY)
    o = pof + len(part)
    dhto, dto = o, o + len(dht)
    fhto = dto + len(dtab)
    fto = fhto + len(fht)
    head = b"WUHB" + struct.pack(">IQQQQQQQQQ", 0x50, dhto, len(dht), dto, len(dtab), fhto, len(fht), fto, len(ftab), pof)
    return head + bytes(pof - len(head)) + bytes(part) + dht + bytes(dtab) + fht + bytes(ftab)
