"""Older-console games (docs/classic-consoles.md): which files are games for which system, how a title and a tile icon are made, and which systems need a BIOS.
The one table every other part reads (the index, the forwarder, the Connect copy check, modes.json is checked against it by a test).

Detection is by extension, then a header FIELD that every dump has (never a logo bitmap, never a hash of a game):
  nes   "NES\\x1a" at 0 (iNES, https://www.nesdev.org/wiki/INES)
  gb/gbc  header checksum at 0x14D over 0x134..0x14C (x = x - byte - 1; https://gbdev.io/pandocs/The_Cartridge_Header.html)
  gba   header complement check at 0xBD over 0xA0..0xBC (-(sum + 0x19); https://problemkaputt.de/gbatek.htm#gbacartridgeheader)
  snes  internal header at 0x7FC0 / 0xFFC0 (+0x200 behind a copier header): checksum + complement fields add to 0xFFFF, map mode matches the place
        (https://snes.nesdev.org/wiki/ROM_header)
  md    the console-name field "SEGA" at 0x100 (https://segaretro.org/Sega_Mega_Drive/Technical_specifications "ROM header")
  pce   no header exists: extension and a size that is a multiple of 8 KiB (+512 B copier header)
  n64   the first word is one of the three byte orders of the PI BSD domain 1 register value (https://n64brew.dev/wiki/ROM_Header)
  psp   ISO 9660 system identifier "PSP GAME" in the volume descriptor, or "CISO" at 0 (.cso)
  ps1   ISO 9660 system identifier "PLAYSTATION" in the volume descriptor (2048 or 2352 byte sectors); .cue sheets are followed to their image
  saturn / dc  "SEGA SEGASATURN " / "SEGA SEGAKATANA " in the disc's first sector (2048 or 2352 byte sectors); .gdi sheets, .cdi by extension
A `.zip` holding exactly one cartridge file is accepted by reading its listing and the first bytes of that entry; nothing is extracted to the card.
Nothing here logs a name, a path or a hash."""
import hashlib
import os
import re
import struct
import zipfile

from . import fmt as fmt_png, pixfont

# system -> table row. exts: file extensions; folder: the HOME folder; short: icon text; lcd: Game Boy / GBA "handheld LCD look" applies;
# disc: image kinds that need the content probe (BIOS files: see BIOS below)
SYSTEMS = {
    "nes":    {"name": "NES", "folder": "NES", "short": "NES", "exts": {"nes"}, "color": (0x90, 0x51, 0xFB)},
    "snes":   {"name": "SNES", "folder": "SNES", "short": "SNES", "exts": {"sfc", "smc"}, "color": (0xBB, 0x92, 0xFF)},
    "gb":     {"name": "Game Boy", "folder": "Game Boy", "short": "GB", "exts": {"gb"}, "lcd": True, "color": (0x6F, 0x8F, 0x4F)},
    "gbc":    {"name": "Game Boy Color", "folder": "Game Boy", "short": "GBC", "exts": {"gbc"}, "lcd": True, "color": (0x4F, 0x9F, 0x8F)},
    "gba":    {"name": "GBA", "folder": "GBA", "short": "GBA", "exts": {"gba"}, "lcd": True, "color": (0x7F, 0x5F, 0xD0)},
    "md":     {"name": "Genesis", "folder": "Genesis", "short": "MD", "exts": {"md", "gen"}, "color": (0x5B, 0x6B, 0xC8)},
    "pce":    {"name": "PC Engine", "folder": "PC Engine", "short": "PCE", "exts": {"pce"}, "color": (0xD0, 0x7A, 0x3F)},
    "n64":    {"name": "N64", "folder": "N64", "short": "N64", "exts": {"z64", "v64", "n64"}, "color": (0x3F, 0xA0, 0x6F)},
    "ps1":    {"name": "PlayStation", "folder": "PlayStation", "short": "PS", "exts": set(), "disc": True, "color": (0x8A, 0x8F, 0xA8)},
    "psp":    {"name": "PSP", "folder": "PSP", "short": "PSP", "exts": {"cso"}, "disc": True, "color": (0x3F, 0x3F, 0x5F)},
    "saturn": {"name": "Saturn", "folder": "Saturn", "short": "SAT", "exts": set(), "disc": True, "color": (0x4F, 0x7F, 0xB0)},
    "dc":     {"name": "Dreamcast", "folder": "Dreamcast", "short": "DC", "exts": {"gdi", "cdi"}, "disc": True, "color": (0xE0, 0x7F, 0x5F)},
}
# Hidden in the beta: a system the RG DS cannot run acceptably yet stays in the table (modes.json, the pins and the build keep it) but nothing finds its files,
# so no index entry, tile or classic.status row appears. n64: mupen64plus' Rice video plugin is desktop GL and segfaults on the Mali GLES-only stack (docs/classic-consoles.md, "Beta status").
HIDDEN = frozenset({"n64"})
SHOWN = tuple(s for s in SYSTEMS if s not in HIDDEN)
CART_EXTS = {"nes", "sfc", "smc", "gb", "gbc", "gba", "md", "gen", "pce", "z64", "v64", "n64"}
DISC_EXTS = {"cue", "iso", "bin", "img", "cso", "gdi", "cdi"}
ALL_EXTS = CART_EXTS | DISC_EXTS | {"zip"}
TITLE_MAX = 60

# The BIOS files of a system, as our catalog lists them (rust/upstream-bios/src/catalog.rs in the pin-source repo: file names, sizes and the MD5 of
# the commonly dumped images where it knows one). Checked by size and, when an MD5 is given, by MD5 of the user's own file; the digest is never logged or shown.
# `any`: one of these is enough; `all`: every one. `optional`: the core runs without (mGBA and Flycast have a built-in BIOS), a real dump is only used when present.
# A row with md5 None is checked by size alone (lists no known dump for it). name = the file name the core looks for.
KIB = 1024
BIOS = {
    "ps1": {"dir": "ps1", "any": [("scph5500.bin", 512 * KIB, "8dd7d5296a650fac7319bce665a6a53c"),
                                  ("scph5501.bin", 512 * KIB, "490f666e1afb15b7362b406ed1cea246"),
                                  ("scph5502.bin", 512 * KIB, "32736f17079d0b2b7024407c39bd3050"),
                                  ("scph1001.bin", 512 * KIB, "924e392ed05558ffdb115408c263dccf"),
                                  ("scph7001.bin", 512 * KIB, "1e68c231d0896b7eadcad1d7d8e76129"),
                                  ("scph101.bin", 512 * KIB, "6e3735ff4c7dc899ee98981385f6f3d0")]},
    "saturn": {"dir": "saturn", "any": [("saturn_bios.bin", 512 * KIB, None), ("sega_101.bin", 512 * KIB, None), ("mpr-17933.bin", 512 * KIB, None)]},
    "dc": {"dir": "dc", "optional": True, "all": [("dc_boot.bin", 2048 * KIB, None), ("dc_flash.bin", 128 * KIB, None)]},
    "gba": {"dir": "gba", "optional": True, "any": [("gba_bios.bin", 16 * KIB, "a860e8c0b6d573d191e4ec7db1b1e4f6")]},
}


def folder(system):
    return SYSTEMS[system]["folder"]


def has_lcd(system):
    return bool(SYSTEMS[system].get("lcd"))


def needs_bios(system):
    """True when games of this system do not start without a BIOS file (a system with only optional files returns False)."""
    return system in BIOS and not BIOS[system].get("optional")


def title_of(filename):
    """The game's title from its file name: no extension, underscores as spaces, trailing (...) and [...] tags dropped, cut to the SMDH limit."""
    base = os.path.basename(filename)
    stem = ("" if base.startswith(".") else os.path.splitext(base)[0]).replace("_", " ")
    t = re.sub(r"(\s*[\(\[][^\)\]]*[\)\]])+\s*$", "", stem).strip()
    t = (t or stem).strip()
    return t[:TITLE_MAX].rstrip() or "Untitled"


# ---- header checks: (extension, leading bytes, file size) -> system or None ----
def _snes(h, size):
    for base, hirom in ((0x7FC0, False), (0xFFC0, True)):
        for pre in ((0x200, 0) if size % 1024 == 512 else (0,)):
            o = base + pre
            if len(h) < o + 0x20:
                continue
            comp, chk = struct.unpack_from("<HH", h, o + 0x1C)
            mode = h[o + 0x15]
            if comp ^ chk == 0xFFFF and (mode & 0x0F) in ((1, 5) if hirom else (0, 2, 3)) and (mode & 0xE0) == 0x20:
                return True
    return False


def _cart(ext, h, size):
    if ext == "nes":
        return "nes" if h[:4] == b"NES\x1a" and size >= 16 + 8192 else None
    if ext in ("gb", "gbc"):
        if len(h) < 0x150:
            return None
        x = 0
        for i in range(0x134, 0x14D):
            x = (x - h[i] - 1) & 255
        return ("gbc" if ext == "gbc" else "gb") if x == h[0x14D] else None
    if ext == "gba":
        if len(h) < 0xC0:
            return None
        x = 0
        for i in range(0xA0, 0xBD):
            x = (x - h[i]) & 255
        return "gba" if ((x - 0x19) & 255) == h[0xBD] else None
    if ext in ("sfc", "smc"):
        return "snes" if _snes(h, size) else None
    if ext in ("md", "gen", "bin"):
        return "md" if h[0x100:0x104] == b"SEGA" else None
    if ext == "pce":
        return "pce" if size and size % 8192 in (0, 512) else None
    if ext in ("z64", "v64", "n64"):
        return "n64" if h[:4] in (b"\x80\x37\x12\x40", b"\x37\x80\x40\x12", b"\x40\x12\x37\x80") and size >= 4096 else None
    return None


def _disc(h):
    """The system of a disc image from its first 256 KiB (2048 or 2352 byte sectors; a raw sector's 16 byte sync + header shifts every field)."""
    for off in (0, 16, 24):
        s = h[off:off + 16]
        if s == b"SEGA SEGASATURN ":
            return "saturn"
        if s == b"SEGA SEGAKATANA ":
            return "dc"
    for off in (0x8000, 0x9300 + 16, 0x9300 + 24):                       # the volume descriptor: type 1, "CD001", the system identifier at +8
        if h[off + 1:off + 6] == b"CD001":
            sysid = h[off + 8:off + 40].rstrip(b" \0")
            if sysid == b"PLAYSTATION":
                return "ps1"
            if sysid == b"PSP GAME":
                return "psp"
    return None


def _read(path, n):
    with open(path, "rb") as f:
        return f.read(n), os.fstat(f.fileno()).st_size


def _cue_image(path):
    """The image file a .cue sheet names first (a plain file next to it), or None."""
    try:
        text, _ = _read(path, 64 << 10)
        m = re.search(rb'(?im)^\s*FILE\s+"([^"\r\n]+)"|^\s*FILE\s+(\S+)', text)
        if not m or not re.search(rb"(?im)^\s*TRACK\s", text):
            return None
        name = (m.group(1) or m.group(2)).decode("utf-8", "ignore")
        if "/" in name or "\\" in name or name.startswith("."):
            return None
        p = os.path.join(os.path.dirname(path), name)
        return p if os.path.isfile(p) and not os.path.islink(p) else None
    except OSError:
        return None


def detect(path):
    """The system key of the game file at `path`, or None (also for a HIDDEN system). Never raises. Only regular, non-symlink files count."""
    system = _detect(path)
    return None if system in HIDDEN else system


def _detect(path):
    try:
        st = os.lstat(path)
        if not os.path.isfile(path) or os.path.islink(path):
            return None
        ext = path.rsplit(".", 1)[1].lower() if "." in os.path.basename(path) else ""
        if ext not in ALL_EXTS:
            return None
        if ext == "zip":
            return _zip(path)
        if ext in CART_EXTS and ext != "bin":
            h, size = _read(path, 0x10200)
            return _cart(ext, h, size)
        h, size = _read(path, 0x40000)
        if ext == "bin" and _cart("bin", h, size):
            return "md"
        if ext == "cue":
            img = _cue_image(path)
            return _disc(_read(img, 0x40000)[0]) if img else None
        if ext in ("iso", "bin", "img"):
            return _disc(h)
        if ext == "cso":
            return "psp" if h[:4] == b"CISO" else None
        if ext == "gdi":
            return "dc" if re.match(rb"\s*\d+\s*\r?\n\s*\d+\s+\d+\s+\d+", h) else None
        if ext == "cdi":
            return "dc" if size >= 1 << 20 else None
    except (OSError, ValueError, IndexError, struct.error):
        pass
    return None


def companions(path):
    """Absolute paths of the files a .cue or .gdi sheet pulls in (its images/tracks): they are part of that game, never a game of their own."""
    out = set()
    try:
        ext = path.rsplit(".", 1)[-1].lower()
        text, _ = _read(path, 64 << 10)
        base = os.path.dirname(path)
        if ext == "cue":
            names = [m[0] or m[1] for m in re.findall(rb'(?im)^\s*FILE\s+(?:"([^"\r\n]+)"|(\S+))', text)]
        elif ext == "gdi":
            names = [m[0] or m[1] for m in re.findall(rb'(?m)^\s*\d+\s+\d+\s+\d+\s+\d+\s+(?:"([^"\r\n]+)"|(\S+))', text)]
        else:
            return out
        for n in names:
            n = n.decode("utf-8", "ignore")
            if n and "/" not in n and "\\" not in n:
                out.add(os.path.join(base, n))
    except OSError:
        pass
    return out


def _zip(path):
    try:
        with zipfile.ZipFile(path) as z:
            files = [i for i in z.infolist() if not i.is_dir()]
            games = [i for i in files if i.filename.rsplit(".", 1)[-1].lower() in CART_EXTS]
            if len(games) != 1 or len(files) - len(games) > 8 or games[0].file_size > 256 << 20:
                return None
            i = games[0]
            with z.open(i) as f:
                h = f.read(0x10200)
            ext = i.filename.rsplit(".", 1)[-1].lower()
            return _cart(ext, h, i.file_size)
    except (OSError, ValueError, zipfile.BadZipFile, NotImplementedError, RuntimeError, EOFError):
        return None


# ---- icons: drawn here, one per console (Fold palette: purple family on dark) ----
def icon(system):
    """A 48x48 RGBA PNG: rounded dark tile, the console's colour band, its short name in our pixel font. Deterministic."""
    row = SYSTEMS[system]
    w = 48
    buf = bytearray(w * w * 4)
    r, g, b = row["color"]
    for y in range(w):
        for x in range(w):
            dx, dy = min(x, w - 1 - x), min(y, w - 1 - y)
            if dx + dy < 4 and (dx < 2 or dy < 2) and dx * dx + dy * dy < 6:       # clipped corners
                continue
            band = 8 <= y < 14
            c = (r, g, b) if band else (0x1E, 0x1B, 0x2E)
            if y in (0, w - 1) or x in (0, w - 1):
                c = (0xD4, 0xAE, 0xFF)
            o = (y * w + x) * 4
            buf[o:o + 4] = bytes((*c, 255))
    t = row["short"]
    scale = 3 if pixfont.text_width(t, 3) <= 42 else 2
    pixfont.draw(buf, w, t, (w - pixfont.text_width(t, scale)) // 2, 20 + (12 - 5 * scale) // 2 + 2, scale, (0xF5, 0xE2, 0xFF))
    return fmt_png.png(w, w, bytes(buf))


# ---- BIOS (system/bios/<console>/ on the card; the user's own files) ----
def bios_dir(root, system):
    """<root>/system/bios/<console>/ where root is the card's eternalos folder (/storage/eternalos; the same place as system/3ds, system/ds)."""
    return os.path.join(root, "system", "bios", BIOS[system]["dir"])


def _file_ok(path, size, md5):
    try:
        if os.path.islink(path) or not os.path.isfile(path) or os.path.getsize(path) != size:
            return False
        if md5 is None:
            return True
        h = hashlib.md5()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        return md5 is None or h.hexdigest() == md5
    except OSError:
        return False


def bios_found(storage, system):
    """[names of the BIOS files present and matching the core's documented list] for a system that needs one, else []."""
    spec = BIOS.get(system)
    if not spec:
        return []
    d = bios_dir(storage, system)
    rows = spec.get("any") or spec.get("all")
    return [n for n, size, md5 in rows if _file_ok(os.path.join(d, n), size, md5)]


def bios_present(storage, system):
    """True when the system needs no BIOS, or its BIOS is on the card (any one of `any`, every one of `all`)."""
    spec = BIOS.get(system)
    if not spec or spec.get("optional"):
        return True
    found = bios_found(storage, system)
    return bool(found) if "any" in spec else len(found) == len(spec["all"])


def bios_names(system):
    spec = BIOS.get(system)
    return [n for n, _, _ in (spec.get("any") or spec.get("all") or [])] if spec else []
