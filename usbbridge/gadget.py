"""USB gadget for the running OS: a composite configfs gadget with the network function first (NCM, the SSH path the
RG DS uses) and one FunctionFS vendor interface (class FF/44/53, bulk in/out) that speaks installer/PROTOCOL.md.

Descriptor facts (sources in docs/usb-bridge.md):
- WebUSB: configfs `webusb/` makes the kernel's composite core add the WebUSB platform capability to the BOS and answer
  the landing-page vendor request (drivers/usb/gadget/composite.c, bos_desc() and the WEBUSB_GET_URL branch).
- Windows: MS OS 1.0 (string 0xEE "MSFT100" + extended compat ID "WINUSB"), which the kernel serves from configfs
  `os_desc/` plus FunctionFS's FUNCTIONFS_HAS_MS_OS_DESC. composite.c's BOS builder has no MS OS 2.0 platform
  capability and FunctionFS has no hook for one, so OS 2.0 cannot be served without a kernel patch.
- bcdUSB: the cutoff is 0x0201. A BOS descriptor exists "for USB versions 2.1 and greater" (MS OS 2.0 spec, "Use Standard BOS
  Descriptor"), and the kernel's composite core answers GET_DESCRIPTOR(DEVICE) with bcdUSB 0x0201 on a non-SuperSpeed UDC
  when webusb is enabled (0x0210 below SS speed on an SS-capable UDC such as the RG DS's DWC3, 0x0320 at SS), whatever
  configfs `bcdUSB` holds (composite.c, USB_REQ_GET_DESCRIPTOR/USB_DT_DEVICE). The VM test reads 0x0201 off the wire.
  We still write 0x0210 to configfs so the intent is on record.
"""
import os
import struct
import subprocess

LANDING_URL = "https://eternal.mu/os/connect/"  # WebUSB landing page (Chrome offers to open it when the device is plugged in)
VID, PID = 0x1209, 0x0002  # pid.codes test range; 0x0001 is the installer loader. Replace both before release.
PRODUCT = MANUFACTURER = "EternalOS"
BCD_USB = 0x0210
WEBUSB_VENDOR_CODE, MSOS_VENDOR_CODE = 0xCE, 0xCD
IFACE_CLASS, IFACE_SUBCLASS, IFACE_PROTOCOL = 0xFF, 0x44, 0x53
EP_OUT, EP_IN = 1, 2

FFS_DESCRIPTORS_MAGIC_V2, FFS_STRINGS_MAGIC = 3, 2
HAS_FS, HAS_HS, HAS_MS_OS = 1, 2, 8
EV_BIND, EV_UNBIND, EV_ENABLE, EV_DISABLE, EV_SETUP, EV_SUSPEND, EV_RESUME = range(7)


def ffs_descriptors():
    """FunctionFS descriptor blob: FS + HS (one interface, bulk OUT 1, bulk IN 2) and an MS OS 1.0 extended compat ID."""
    def iface():
        return struct.pack("<BBBBBBBBB", 9, 4, 0, 0, 2, IFACE_CLASS, IFACE_SUBCLASS, IFACE_PROTOCOL, 1)

    def ep(addr, mps):
        return struct.pack("<BBBBHB", 7, 5, addr, 2, mps, 0)
    fs = iface() + ep(EP_OUT, 64) + ep(0x80 | EP_IN, 64)
    hs = iface() + ep(EP_OUT, 512) + ep(0x80 | EP_IN, 512)
    os_hdr = struct.pack("<BIHHBB", 0, 11 + 24, 1, 4, 1, 0)  # interface (function-relative), dwLength, bcd 1.00, wIndex 4, 1 section
    os_sec = struct.pack("<BB8s8s6s", 0, 1, b"WINUSB\0\0", b"\0" * 8, b"\0" * 6)
    body = struct.pack("<III", 3, 3, 1) + fs + hs + os_hdr + os_sec
    return struct.pack("<III", FFS_DESCRIPTORS_MAGIC_V2, 12 + len(body), HAS_FS | HAS_HS | HAS_MS_OS) + body


def ffs_strings(text=PRODUCT):
    s = text.encode() + b"\0"
    body = struct.pack("<II", 1, 1) + struct.pack("<H", 0x409) + s
    return struct.pack("<II", FFS_STRINGS_MAGIC, 8 + len(body)) + body


def parse_event(raw):
    """usb_functionfs_event: 8-byte setup packet, type u8, 3 pad."""
    setup, typ = struct.unpack("<8sB3x", raw)
    return typ, setup


class Configfs:
    """Thin writer over /sys/kernel/config (or a temp dir in tests)."""
    def __init__(self, root="/sys/kernel/config"):
        self.root = root

    def p(self, *parts):
        return os.path.join(self.root, "usb_gadget", *parts)

    def mk(self, *parts):
        os.makedirs(self.p(*parts), exist_ok=True)

    def w(self, parts, value):
        with open(self.p(*parts), "w") as f:
            f.write(str(value))

    def r(self, *parts):
        try:
            with open(self.p(*parts)) as f:
                return f.read().strip()
        except OSError:
            return ""

    def link(self, target, *parts):
        dst = self.p(*parts)
        if not os.path.islink(dst):
            os.symlink(self.p(*target), dst)

    def rmdir(self, *parts):
        os.rmdir(self.p(*parts))

    def unlink(self, *parts):
        try:
            os.unlink(self.p(*parts))
        except OSError:
            pass


def find_udc(sysfs="/sys/class/udc"):
    try:
        names = sorted(n for n in os.listdir(sysfs) if not n.startswith("."))
    except OSError:
        return None
    return names[0] if names else None


class Gadget:
    """cfg keys (all optional): name ("eternalos"), adopt (name of an existing gadget to add the function to), ncm (bool or
    {"host_addr","dev_addr"}), serial, landing_url, max_speed, udc, ffs_dir, vid, pid."""
    FUNC = "ffs.eternalos"

    def __init__(self, cfg=None, cfs=None):
        self.cfg, self.cfs = dict(cfg or {}), cfs or Configfs()
        self.adopted = bool(self.cfg.get("adopt"))
        self.name = self.cfg.get("adopt") or self.cfg.get("name", "eternalos")
        self.ffs_dir = self.cfg.get("ffs_dir", "/dev/ffs-eternalos")
        self.udc_was = None

    def _config_dir(self):
        names = sorted(n for n in os.listdir(self.cfs.p(self.name, "configs")) if "." in n)
        return names[0] if names else None

    def build(self):
        c, g, cfg = self.cfs, self.name, self.cfg
        c.mk(g)
        if self.adopted:
            self.udc_was = c.r(g, "UDC")
            if self.udc_was:
                c.w((g, "UDC"), "\n")
            conf = self._config_dir()
            if conf is None:
                raise RuntimeError("gadget %s has no configuration to extend" % g)
        else:
            conf = "c.1"
            c.w((g, "idVendor"), "0x%04x" % cfg.get("vid", VID))
            c.w((g, "idProduct"), "0x%04x" % cfg.get("pid", PID))
            c.w((g, "bcdUSB"), "0x%04x" % BCD_USB)
            c.w((g, "bcdDevice"), "0x0100")
            if cfg.get("ncm"):
                for f, v in (("bDeviceClass", "0xEF"), ("bDeviceSubClass", "0x02"), ("bDeviceProtocol", "0x01")):
                    c.w((g, f), v)  # IAD composite
            if cfg.get("max_speed"):
                c.w((g, "max_speed"), cfg["max_speed"])
            c.mk(g, "strings", "0x409")
            c.w((g, "strings", "0x409", "manufacturer"), MANUFACTURER)
            c.w((g, "strings", "0x409", "product"), PRODUCT)
            c.w((g, "strings", "0x409", "serialnumber"), cfg.get("serial", "eternalos"))
            c.mk(g, "configs", conf, "strings", "0x409")
            c.w((g, "configs", conf, "strings", "0x409", "configuration"), PRODUCT)
            c.w((g, "configs", conf, "MaxPower"), 250)
            if cfg.get("ncm"):  # first, so it keeps the first interface numbers the SSH link was built on
                n = cfg["ncm"] if isinstance(cfg["ncm"], dict) else {}
                c.mk(g, "functions", "ncm.usb0")
                for k in ("host_addr", "dev_addr"):
                    if n.get(k):
                        c.w((g, "functions", "ncm.usb0", k), n[k])
                c.link((g, "functions", "ncm.usb0"), g, "configs", conf, "ncm.usb0")
        c.mk(g, "functions", self.FUNC)
        c.mk(g, "webusb")
        c.w((g, "webusb", "bVendorCode"), "0x%02x" % WEBUSB_VENDOR_CODE)
        c.w((g, "webusb", "landingPage"), cfg.get("landing_url", LANDING_URL))
        c.w((g, "webusb", "use"), 1)
        c.mk(g, "os_desc")
        c.w((g, "os_desc", "b_vendor_code"), "0x%02x" % MSOS_VENDOR_CODE)
        c.w((g, "os_desc", "qw_sign"), "MSFT100")
        c.w((g, "os_desc", "use"), 1)
        c.link((g, "configs", conf), g, "os_desc", conf)
        c.link((g, "functions", self.FUNC), g, "configs", conf, self.FUNC)
        self.conf = conf

    def bind(self, udc=None):
        udc = udc or self.cfg.get("udc") or (self.udc_was if self.adopted and self.udc_was else None) or find_udc()
        if not udc:
            raise RuntimeError("no UDC in /sys/class/udc")
        self.cfs.w((self.name, "UDC"), udc)
        return udc

    def teardown(self):
        c, g = self.cfs, self.name
        try:
            c.w((g, "UDC"), "\n")
        except OSError:
            pass
        c.unlink(g, "os_desc", self.conf)
        c.unlink(g, "configs", self.conf, self.FUNC)
        c.unlink(g, "configs", self.conf, ADB_FUNC)  # added later by sysbridge (dev.adb.usb)
        try:
            c.rmdir(g, "functions", ADB_FUNC)
        except OSError:
            pass
        for d in ((g, "functions", self.FUNC),):
            try:
                c.rmdir(*d)
            except OSError:
                pass
        if not self.adopted:
            c.unlink(g, "configs", self.conf, "ncm.usb0")
            # real configfs refuses to remove its built-in groups (strings, functions, ...) and drops them with the gadget;
            # the attempts are harmless there and are what empties a plain directory tree in the tests
            for d in ((g, "configs", self.conf, "strings", "0x409"), (g, "configs", self.conf, "strings"), (g, "configs", self.conf),
                      (g, "functions", "ncm.usb0"), (g, "strings", "0x409"), (g, "strings"), (g, "functions"), (g, "configs"),
                      (g, "os_desc"), (g, "webusb"), (g,)):
                try:
                    c.rmdir(*d)
                except OSError:
                    pass
        elif self.udc_was:
            c.w((g, "UDC"), self.udc_was)


ADB_FUNC = "ffs.adb"  # the optional adb interface (eternalos-adb.service, ewdbd): class FF/42/01, FunctionFS instance "adb"


def config_dir(cfs, gadget):
    try:
        names = sorted(n for n in os.listdir(cfs.p(gadget, "configs")) if "." in n)
    except OSError:
        return None
    return names[0] if names else None


def function_linked(cfs, gadget, func=ADB_FUNC):
    conf = config_dir(cfs, gadget)
    return bool(conf) and os.path.islink(cfs.p(gadget, "configs", conf, func))


def add_function(cfs, gadget, func=ADB_FUNC):
    """Create the function and link it into the gadget's first configuration. The UDC must be unbound (the kernel refuses otherwise)."""
    conf = config_dir(cfs, gadget)
    if conf is None:
        raise RuntimeError("gadget %s has no configuration" % gadget)
    cfs.mk(gadget, "functions", func)
    cfs.link((gadget, "functions", func), gadget, "configs", conf, func)


def remove_function(cfs, gadget, func=ADB_FUNC):
    conf = config_dir(cfs, gadget)
    if conf:
        cfs.unlink(gadget, "configs", conf, func)
    try:
        cfs.rmdir(gadget, "functions", func)
    except OSError:
        pass


def rebound(cfs, gadget, change, udc=None):
    """Run `change` with the UDC unbound, then bind it again (NCM and the bridge function stay linked; the host re-enumerates once).
    Returns the UDC name that was bound, or None when the gadget had none (then nothing is rebound)."""
    was = udc or cfs.r(gadget, "UDC")
    if was:
        cfs.w((gadget, "UDC"), "\n")
    try:
        change()
    finally:
        if was:
            cfs.w((gadget, "UDC"), was)
    return was or None


def mount_ffs(ffs_dir, instance="eternalos"):
    os.makedirs(ffs_dir, exist_ok=True)
    r = subprocess.run(["mount", "-t", "functionfs", instance, ffs_dir], capture_output=True)
    if r.returncode != 0 and b"busy" not in r.stderr:
        raise RuntimeError("mount functionfs: " + r.stderr.decode(errors="replace").strip())
