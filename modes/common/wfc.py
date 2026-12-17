"""Online service for DS games (docs/online-play.md): which DNS the guest's Wi-Fi slots carry.

A DS game finds its online service through the DNS stored in the firmware's Wi-Fi slots (3 slots of 0x100 bytes, 0x400 below the user-settings block,
GBATEK "DS Firmware Wifi Internet Access Points"; layout as in melonDS SPI_Firmware.h). Choosing a service means writing that DNS. melonDS runs on EternalOS' own
copy of EternalOS' firmware copy (state/ds/firmware-online.bin, on top of onboarding's state/ds/firmware.bin), never on the user's file, and writes the guest's own changes (its WFC id) back into that copy.
Rules:
  - service "off", an unknown value, or any problem with the firmware: the user's file is used as it is and nothing is written; the reason is logged.
  - the copy is made from the user's file the first time, or again when that file changed (its SHA-1 is in firmware-online.json); the old copy is kept once
    as .prev. Between those, only the DNS fields and the slot checksums are rewritten, so the guest's WFC id and settings survive.
  - only slots whose status says "configured" are touched; with none configured, the first unused slot becomes the built-in network (melonAP, DHCP).
  - the writer refuses anything that does not look like a DS firmware (size 128/256/512 KB, user block inside the file) before it writes a byte.
No Nintendo file, name or byte lives here."""
import hashlib, json, os, shutil, struct

SIZES = (0x20000, 0x40000, 0x80000)
SLOT_SIZE, SLOT_COUNT = 0x100, 3
O_SSID, O_DNS1, O_DNS2, O_STATUS, O_SSIDLEN, O_CONF, O_SUM = 64, 200, 204, 231, 232, 239, 254
BUILTIN_SSID = b"melonAP"       # melonDS's built-in access point (WifiAP.cpp APName)

# key order is the order the Settings row offers. DNS values: public pages read 2026-12-16 (docs/online-play.md section 1); secondary = primary, as Kaeru's page says,
# so no lookup goes to a third party. "wiimmfi": the DS-Homebrew wiki's Wiimmfi address, the same one Kaeru's proxy page uses. "wiilink": WiiLink WFC's DNS page.
SERVICES = {
    "off": None,
    "wiimmfi": {"dns": "178.62.43.212", "label": "Wiimmfi"},
    "wiilink": {"dns": "5.161.56.11", "label": "WiiLink WFC"},
}


class WfcError(Exception):
    pass


def crc16(data, crc=0):
    """The firmware's CRC-16 (CRC-16/ARC: polynomial 0xA001 reflected, start 0): melonDS SPI.cpp CRC16()."""
    for b in data:
        crc ^= b
        for _ in range(8): crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc & 0xFFFF


def ip_bytes(ip):
    if not isinstance(ip, str): raise WfcError(f"not an address: {ip!r}")
    parts = ip.split(".")
    if len(parts) != 4 or not all(p.isascii() and p.isdigit() and len(p) <= 3 for p in parts): raise WfcError(f"not an address: {ip!r}")
    b = bytes(int(p) for p in parts) if all(int(p) < 256 for p in parts) else None
    if b is None or b == b"\0\0\0\0": raise WfcError(f"not an address: {ip!r}")
    return b


def dns_for(service):
    """(primary, secondary) for a service name, or None for off / unknown / wrong type."""
    v = SERVICES.get(service) if isinstance(service, str) else None
    return (v["dns"], v["dns"]) if v else None


def patch_firmware(fw, dns):
    """-> (new bytes, {"slots": [1-based numbers written]}). Never mutates `fw`; raises WfcError before returning anything for a firmware or address it does not understand."""
    if not isinstance(dns, (tuple, list)) or len(dns) != 2: raise WfcError("two DNS addresses needed")
    d1, d2 = ip_bytes(dns[0]), ip_bytes(dns[1])
    if not isinstance(fw, (bytes, bytearray)) or len(fw) not in SIZES: raise WfcError("not a DS firmware image (size)")
    user = struct.unpack_from("<H", fw, 0x20)[0] << 3
    if user < SLOT_COUNT * SLOT_SIZE + 0x100 or user + 0x200 > len(fw): raise WfcError("not a DS firmware image (user settings offset)")
    base = user - 0x400
    out = bytearray(fw)
    done = []

    def seal(o):
        struct.pack_into("<H", out, o + O_SUM, crc16(out[o:o + O_SUM]))

    for i in range(SLOT_COUNT):
        o = base + SLOT_SIZE * i
        if out[o + O_STATUS] == 0x00:                     # Normal: a configured connection (1 = AOSS, 0xFF = unused)
            out[o + O_DNS1:o + O_DNS1 + 4], out[o + O_DNS2:o + O_DNS2 + 4] = d1, d2
            seal(o); done.append(i + 1)
    if not done:
        free = [i for i in range(SLOT_COUNT) if out[base + SLOT_SIZE * i + O_STATUS] == 0xFF]
        if not free: raise WfcError("no free Wi-Fi slot")
        o = base + SLOT_SIZE * free[0]
        out[o:o + SLOT_SIZE] = bytes(SLOT_SIZE)
        out[o + 64:o + 64 + len(BUILTIN_SSID)] = BUILTIN_SSID
        out[o + O_SSIDLEN], out[o + O_STATUS], out[o + O_CONF] = len(BUILTIN_SSID), 0x00, 0x01
        out[o + O_DNS1:o + O_DNS1 + 4], out[o + O_DNS2:o + O_DNS2 + 4] = d1, d2
        seal(o); done.append(free[0] + 1)
    return bytes(out), {"slots": done}


def _sha1(data): return hashlib.sha1(data).hexdigest()


def _read_stamp(path):
    try:
        with open(path) as f: d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError): return {}


def _write(path, data):
    tmp = path + ".tmp"
    try:
        with open(tmp, "wb") as f: f.write(data)
        os.replace(tmp, path)
    except BaseException:       # a full card: do not leave the half file eating what space is left
        try: os.unlink(tmp)
        except OSError: pass
        raise


def prepare(service, orig, work, log=lambda *a: None):
    """-> {"path": the firmware melonDS should open, "service": what is in effect ("off" on any problem), "error": reason or None}."""
    off = {"path": orig, "service": "off", "error": None}
    dns = dns_for(service)
    if not dns: return off
    try:
        with open(orig, "rb") as f: data = f.read()
        sha = _sha1(data)
        patch_firmware(data, dns)                         # validates the user's file before anything is written
        stamp_path = os.path.splitext(work)[0] + ".json"
        base, fresh = None, True
        if os.path.isfile(work) and _read_stamp(stamp_path).get("orig") == sha:
            try:
                with open(work, "rb") as f: base = f.read()
                patch_firmware(base, dns); fresh = False
            except (WfcError, OSError): base, fresh = None, True       # a damaged copy is rebuilt from the user's file
        os.makedirs(os.path.dirname(work), exist_ok=True)
        if fresh:
            if os.path.isfile(work) and os.path.getsize(work) > 0: shutil.copyfile(work, work + ".prev")
            base = data
        out, rep = patch_firmware(base, dns)
        _write(work, out)
        _write(stamp_path, json.dumps({"orig": sha, "service": service}).encode())
        log("wfc", service, "slots", rep["slots"])
        return {"path": work, "service": service, "error": None}
    except (WfcError, OSError) as e:
        log("wfc: online service off:", e)
        return {"path": orig, "service": "off", "error": str(e)}
