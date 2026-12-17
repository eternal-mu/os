"""The homes' own settings files, read and marked for native onboarding (docs/native-onboarding.md). Pure bytes in, bytes out: no file I/O,
no Nintendo data. Every write here goes to an EternalOS work copy (the caller's job); the user's original files are never passed in to be written.

  3DS  the config savegame (Azahar: nand/data/<id0>/sysdata/00010017/00000000/config, 0x8000 bytes). Layout and block ids from azahar-src
       src/core/hle/service/cfg/cfg.{h,cpp}: header u16 entries, u16 data offset (0x455C), then 1479 entries {u32 id, u32 offset_or_data,
       u16 size, u16 flags}; data of <= 4 bytes sits in the entry. Block 0x00110000 = "system setup required": (v & 0xFFFF) == 0 means HOME runs
       the initial setup (Module::IsSystemSetupNeeded); absent = Azahar's default 1 (no setup). Wi-Fi slot layout (0x00080000..2): 3dbrew
       "Config Savegame", CRC32 checked, so a wrong guess reads as "no access point", never as a wrong one.
  DS   firmware user settings: two 0x100 copies at the header's offset (u16 at 0x20, x8), CRC16 (init FFFFh) over 0x00..0x6F at 0x72, the
       newer valid copy by the counter at 0x70 wins (melonDS src/SPI_Firmware.{h,cpp}, GBATEK "DS Firmware User Settings"). Both copies
       invalid = the firmware's own "settings lost" first-run screen. Wi-Fi: 3 slots of 0x100 at user offset - 0x400 (open/WEP, CRC16 init 0
       at 0xFE); DSi firmware adds 3 WPA-capable slots of 0x200 at user offset - 0xA00 (second CRC16 at 0x1FE over 0x100..0x1FD).
  DSi  TWLCFG0/1.dat in the NAND's shared1 (melonDS src/DSi_NAND.h DSiFirmwareSystemSettings): SHA-1 at 0 over 0x88..0x1AF, version 0x80,
       update counter 0x81, country 0x8D, language 0x8E, RTC offset 0x90, colour 0xCC, birthday 0xCE, nickname 0xD0 (UTF-16, 10 chars)."""
import hashlib
import struct
import zlib

LANG = {0: "ja", 1: "en", 2: "fr", 3: "de", 4: "it", 5: "es"}  # one numbering in all three homes (3DS SystemLanguage, DS/DSi firmware) for these six


class FormatError(ValueError):
    pass


def crc16(data, init):
    v = init
    for x in data:
        v ^= x
        for _ in range(8):
            v = (v >> 1) ^ (0xA001 if v & 1 else 0)
    return v


def _utf16(b, chars):
    s = bytes(b[:chars * 2]).decode("utf-16-le", "replace")
    return s.split("\0", 1)[0]


def _ascii(b):
    return bytes(b).split(b"\0", 1)[0].decode("ascii", "replace")


def _birthday(m, d):
    return f"{m}-{d}" if 1 <= m <= 12 and 1 <= d <= 31 else None


# ---- 3DS config savegame ----
CFG_SIZE, CFG_DATA, CFG_MAX = 0x8000, 0x455C, 1479
ACCESS_SYSTEM, ACCESS_GLOBAL = 0x0C, 0x0E
SETUP_BLOCK = 0x00110000
USER_TIME_OFFSET_BLOCK = 0x00030001
USERNAME_BLOCK, BIRTHDAY_BLOCK, LANGUAGE_BLOCK = 0x000A0000, 0x000A0001, 0x000A0002
COUNTRY_BLOCK, COUNTRY_NAME_BLOCK = 0x000B0000, 0x000B0001
WIFI_BLOCKS = (0x00080000, 0x00080001, 0x00080002)
CFG_SECURITY = {0: "open", 1: "wep", 2: "wep", 3: "wep", 4: "wpa", 5: "wpa2", 6: "wpa", 7: "wpa2"}


def _cfg_entries(buf):
    if len(buf) != CFG_SIZE:
        raise FormatError("not a config savegame (size)")
    n, off = struct.unpack_from("<HH", buf, 0)
    if off != CFG_DATA or n > CFG_MAX:
        raise FormatError("not a config savegame (header)")
    out = []
    for i in range(n):
        bid, od, size, flags = struct.unpack_from("<IIHH", buf, 4 + i * 12)
        if size > 4 and not CFG_DATA <= od <= CFG_SIZE - size:
            raise FormatError("config block outside the file")
        out.append((i, bid, od, size, flags))
    return out


def cfg_blocks(buf):
    """{block id: data bytes}."""
    r = {}
    for _, bid, od, size, _f in _cfg_entries(buf):
        r[bid] = bytes(buf[od:od + size]) if size > 4 else struct.pack("<I", od)[:size]
    return r


def cfg_put(buf, bid, data, flags):
    """Set a block: in place when it exists with that size, else a new entry (data appended after the last data block)."""
    b = bytearray(buf)
    ents = _cfg_entries(b)
    size = len(data)
    for i, eid, od, esz, ef in ents:
        if eid == bid and esz == size:
            if size > 4: b[od:od + size] = data
            else: struct.pack_into("<I", b, 4 + i * 12 + 4, struct.unpack("<I", bytes(data).ljust(4, b"\0"))[0])
            return bytes(b)
        if eid == bid:
            raise FormatError("config block has another size")
    if len(ents) >= CFG_MAX:
        raise FormatError("config full")
    i = len(ents)
    if size > 4:
        end = max([od + esz for _, _, od, esz, _ in ents if esz > 4] + [CFG_DATA])
        if end + size > CFG_SIZE: raise FormatError("config full")
        b[end:end + size] = data; od = end
    else:
        od = struct.unpack("<I", bytes(data).ljust(4, b"\0"))[0]
    struct.pack_into("<IIHH", b, 4 + i * 12, bid, od, size, flags)
    struct.pack_into("<H", b, 0, i + 1)
    return bytes(b)


def cfg_blank():
    """A config holding only "setup required": Azahar creates every other block from its defaults on first use (GetConfigBlockPointer)."""
    b = bytearray(CFG_SIZE); struct.pack_into("<HH", b, 0, 0, CFG_DATA)
    return cfg_put(bytes(b), SETUP_BLOCK, struct.pack("<I", 0), ACCESS_SYSTEM)


def cfg_setup_needed(buf):
    v = cfg_blocks(buf).get(SETUP_BLOCK)
    return v is not None and (struct.unpack("<I", v.ljust(4, b"\0"))[0] & 0xFFFF) == 0


def cfg_mark_setup(buf):
    return cfg_put(buf, SETUP_BLOCK, struct.pack("<I", 0), ACCESS_SYSTEM)


def cfg_wifi_make(ssid, security, passphrase):
    """A 0xC00 Wi-Fi slot block (first network structure only). Used by the tests and by a later writer."""
    sec = {"open": 0, "wep": 1, "wpa": 6, "wpa2": 7}[security]
    net = bytearray(0x410)
    net[0] = 1
    s = ssid.encode()[:32]; net[4:4 + len(s)] = s; net[0x24] = len(s); net[0x25] = sec
    p = passphrase.encode()[:63]; net[0x28:0x28 + len(p)] = p
    slot = bytearray(0xC00)
    struct.pack_into("<H", slot, 0, 1)
    slot[8:8 + 0x410] = net
    struct.pack_into("<I", slot, 4, zlib.crc32(bytes(net)))
    return bytes(slot)


def cfg_wifi(blk):
    if len(blk) != 0xC00: return None
    net = blk[8:8 + 0x410]
    if struct.unpack_from("<I", blk, 4)[0] != zlib.crc32(bytes(net)) or not net[0]: return None
    n, sec = net[0x24], net[0x25]
    if not 1 <= n <= 32 or sec not in CFG_SECURITY: return None
    return {"ssid": bytes(net[4:4 + n]).decode("utf-8", "replace"), "security": CFG_SECURITY[sec], "passphrase": _ascii(net[0x28:0x68])}


def cfg_read(buf):
    """What the 3DS initial setup wrote. done = setup no longer required."""
    bl = cfg_blocks(buf)
    r = {"done": not cfg_setup_needed(buf), "nickname": None, "birthday": None, "lang_id": None, "language": None, "country": None,
         "colour": None, "time_offset_s": None, "wifi": []}
    if len(bl.get(USERNAME_BLOCK, b"")) >= 20: r["nickname"] = _utf16(bl[USERNAME_BLOCK], 10) or None
    if len(bl.get(BIRTHDAY_BLOCK, b"")) == 2: r["birthday"] = _birthday(*bl[BIRTHDAY_BLOCK])
    if len(bl.get(LANGUAGE_BLOCK, b"")) == 1:
        r["lang_id"] = bl[LANGUAGE_BLOCK][0]; r["language"] = LANG.get(r["lang_id"])
    if len(bl.get(COUNTRY_BLOCK, b"")) == 4: r["country"] = bl[COUNTRY_BLOCK][3]
    if len(bl.get(USER_TIME_OFFSET_BLOCK, b"")) == 8:
        r["time_offset_s"] = struct.unpack("<q", bl[USER_TIME_OFFSET_BLOCK])[0] // 1000   # milliseconds (3dbrew); unverified in Azahar
    for wb in WIFI_BLOCKS:
        w = cfg_wifi(bl[wb]) if wb in bl else None
        if w: r["wifi"].append(w)
    return r


# ---- DS / DSi firmware ----
def fw_user_offset(fw):
    if len(fw) not in (0x20000, 0x40000, 0x80000):
        raise FormatError("not a firmware image (size)")
    off = struct.unpack_from("<H", fw, 0x20)[0] * 8
    if not 0xA00 <= off <= len(fw) - 0x200:
        raise FormatError("not a firmware image (user settings offset)")
    return off


def fw_user_valid(u):
    if struct.unpack_from("<H", u, 0x72)[0] != crc16(u[:0x70], 0xFFFF): return False
    return u[0x74] != 1 or struct.unpack_from("<H", u, 0xFE)[0] == crc16(u[0x74:0xFE], 0xFFFF)


def fw_user(fw):
    """The effective user-settings copy, or None when neither is valid (the firmware then runs its settings screen)."""
    off = fw_user_offset(fw)
    a, b = bytes(fw[off:off + 0x100]), bytes(fw[off + 0x100:off + 0x200])
    va, vb = fw_user_valid(a), fw_user_valid(b)
    if va and vb: return a if struct.unpack_from("<H", a, 0x70)[0] >= struct.unpack_from("<H", b, 0x70)[0] else b
    return a if va else b if vb else None


def fw_user_make(nickname="", language=1, birthday=(1, 1), colour=0, counter=1, rtc_offset=0, year=0):
    u = bytearray(0x100)
    struct.pack_into("<H", u, 0, 5)
    u[2], u[3], u[4] = colour, birthday[0], birthday[1]
    n = nickname[:10].encode("utf-16-le"); u[6:6 + len(n)] = n; struct.pack_into("<H", u, 0x1A, len(n) // 2)
    struct.pack_into("<H", u, 0x64, (language & 7) | 0xFC00)
    u[0x66] = year; struct.pack_into("<i", u, 0x68, rtc_offset)
    struct.pack_into("<H", u, 0x70, counter)
    for i in range(0x74, 0x100): u[i] = 0xFF
    struct.pack_into("<H", u, 0x72, crc16(u[:0x70], 0xFFFF))
    return bytes(u)


def fw_mark_unset(fw):
    """Both user-settings copies erased (0xFF): the DS firmware shows its own first-run settings screen. Nothing else changes."""
    off = fw_user_offset(fw)
    b = bytearray(fw); b[off:off + 0x200] = b"\xff" * 0x200
    return bytes(b)


WEP_LEN = {1: 5, 2: 13, 5: 5, 6: 13}       # 16-byte WEP (modes 3, 7) has no NetworkManager equivalent: skipped
EXT_SECURITY = {4: "wpa", 5: "wpa2", 6: "wpa", 7: "wpa2"}


def ap_make(ssid, security, key):
    a = bytearray(0x100)
    s = ssid.encode()[:32]; a[0x40:0x40 + len(s)] = s; a[0xE8] = len(s)
    if security == "wep":
        k = bytes.fromhex(key); a[0x80:0x80 + len(k)] = k; a[0xE6] = {5: 1, 13: 2}[len(k)]
    a[0xE7] = 0; a[0xEF] = 1
    struct.pack_into("<H", a, 0xFE, crc16(a[:0xFE], 0))
    return bytes(a)


def ap_ext_make(ssid, security, password):
    a = bytearray(0x200); a[:0x100] = ap_make(ssid, "open", "")
    p = password.encode()[:63]; a[0x120:0x120 + len(p)] = p
    a[0x181] = {"wpa": 6, "wpa2": 7}[security]
    struct.pack_into("<H", a, 0x1FE, crc16(a[0x100:0x1FE], 0))
    return bytes(a)


def _ap(a):
    if struct.unpack_from("<H", a, 0xFE)[0] != crc16(a[:0xFE], 0) or a[0xE7] != 0: return None
    n = a[0xE8]
    if not 1 <= n <= 32: return None
    ssid = bytes(a[0x40:0x40 + n]).decode("utf-8", "replace")
    mode = a[0xE6]
    if mode == 0: return {"ssid": ssid, "security": "open", "passphrase": ""}
    if mode not in WEP_LEN: return None
    k = bytes(a[0x80:0x80 + WEP_LEN[mode]])
    return {"ssid": ssid, "security": "wep", "passphrase": k.hex() if mode < 5 else k.decode("ascii", "replace")}


def fw_access_points(fw):
    """Configured access points: the DSi's WPA-capable slots first, then the DS open/WEP slots."""
    off = fw_user_offset(fw); out = []
    for i in range(3):
        a = bytes(fw[off - 0xA00 + i * 0x200:off - 0x800 + i * 0x200])
        if struct.unpack_from("<H", a, 0x1FE)[0] != crc16(a[0x100:0x1FE], 0) or a[0x181] not in EXT_SECURITY: continue
        base = _ap(a[:0x100])
        if not base: continue
        pw = _ascii(a[0x120:0x160]) or bytes(a[0x100:0x120]).hex()
        out.append({"ssid": base["ssid"], "security": EXT_SECURITY[a[0x181]], "passphrase": pw})
    for i in range(3):
        a = _ap(bytes(fw[off - 0x400 + i * 0x100:off - 0x300 + i * 0x100]))
        if a: out.append(a)
    return out


def fw_read(fw):
    u = fw_user(fw)
    r = {"done": u is not None, "nickname": None, "birthday": None, "lang_id": None, "language": None, "country": None, "colour": None,
         "time_offset_s": None, "wifi": fw_access_points(fw)}
    if u is None: return r
    n = min(struct.unpack_from("<H", u, 0x1A)[0], 10)
    r["nickname"] = _utf16(u[6:6 + n * 2], n) or None
    r["birthday"] = _birthday(u[3], u[4])
    r["colour"] = u[2] if u[2] <= 15 else None
    r["lang_id"] = struct.unpack_from("<H", u, 0x64)[0] & 7; r["language"] = LANG.get(r["lang_id"])
    r["time_offset_s"] = struct.unpack_from("<i", u, 0x68)[0]
    return r


# ---- DSi TWLCFG ----
TWL_SIZE = 0x4000


def twl_valid(t):
    return len(t) >= 0x1B0 and bytes(t[:20]) == hashlib.sha1(bytes(t[0x88:0x1B0])).digest()


def twl_make(nickname="", language=1, birthday=(1, 1), colour=0, country=0, counter=1, rtc_offset=0):
    t = bytearray(TWL_SIZE)
    t[0x80], t[0x81] = 1, counter & 0xFF
    struct.pack_into("<I", t, 0x84, 0x128)
    struct.pack_into("<I", t, 0x88, 0x0F)
    t[0x8D], t[0x8E] = country, language
    struct.pack_into("<i", t, 0x90, rtc_offset)
    t[0xCC], t[0xCE], t[0xCF] = colour, birthday[0], birthday[1]
    n = nickname[:10].encode("utf-16-le"); t[0xD0:0xD0 + len(n)] = n
    t[:20] = hashlib.sha1(bytes(t[0x88:0x1B0])).digest()
    return bytes(t)


def twl_invalidate(t):
    """The SHA-1 zeroed: the DSi Menu treats the copy as lost. Both copies lost = the DSi's own initial setup (to prove: docs/native-onboarding.md)."""
    b = bytearray(t); b[:20] = b"\0" * 20
    return bytes(b)


def twl_read(t0, t1):
    good = [t for t in (t0, t1) if t is not None and twl_valid(t)]
    r = {"done": bool(good), "nickname": None, "birthday": None, "lang_id": None, "language": None, "country": None, "colour": None,
         "time_offset_s": None, "wifi": []}
    if not good: return r
    t = max(good, key=lambda x: x[0x81])   # the newer counter (8-bit; the DSi wraps it, a wrap reads one change late at worst)
    r["nickname"] = _utf16(t[0xD0:0xE6], 10) or None
    r["birthday"] = _birthday(t[0xCE], t[0xCF])
    r["colour"] = t[0xCC] if t[0xCC] <= 15 else None
    r["lang_id"] = t[0x8E]; r["language"] = LANG.get(t[0x8E])
    r["country"] = t[0x8D]
    r["time_offset_s"] = struct.unpack_from("<i", t, 0x90)[0]
    return r
