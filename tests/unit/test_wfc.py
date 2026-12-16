"""Online service for DS games (docs/online-play.md): the DNS the guest's Wi-Fi slots carry, written into EternalOS' own copy of the user's firmware.
Synthetic firmware only (zeros plus the few fields the writer reads); no Nintendo file or name."""
import hashlib, os, struct, sys, tempfile, tomllib, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "modes", "common"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "sysbridge"))
import modelib  # noqa: E402
import wfc  # noqa: E402

SIZE = 0x40000
USER = SIZE - 0x200            # user settings block; the three Wi-Fi slots sit 0x400 below it
SLOTS = USER - 0x400
DNS1, DNS2, STATUS, CONF, SSID = 200, 204, 231, 239, 64


def crc16(data):
    c = 0
    for b in data:
        c ^= b
        for _ in range(8): c = (c >> 1) ^ 0xA001 if c & 1 else c >> 1
    return c


def make_fw(size=SIZE, configured=(0,), user=None, ssid=b"homenet"):
    """A firmware-shaped blob: header word 0x20 = user offset / 8; each slot in `configured` is a normal open-network slot, the rest are 0xFF-status (unused)."""
    user = size - 0x200 if user is None else user
    b = bytearray(size)
    struct.pack_into("<H", b, 0x20, user >> 3)
    for i in range(3):
        o = user - 0x400 + 0x100 * i
        if i in configured:
            b[o + SSID:o + SSID + len(ssid)] = ssid
            b[o + STATUS], b[o + CONF] = 0x00, 0x01
            b[o + 240:o + 246] = bytes([1, 2, 3, 4, 5, 6])          # the slot's friend-code seed: must survive
        else:
            b[o + STATUS], b[o + CONF] = 0xFF, 0x01
        struct.pack_into("<H", b, o + 254, crc16(b[o:o + 254]))
    return bytes(b)


def slot(fw, i, user=USER):
    o = user - 0x400 + 0x100 * i
    return fw[o:o + 0x100]


class Crc(unittest.TestCase):
    def test_arc_vector(self):
        self.assertEqual(wfc.crc16(b"123456789"), 0xBB3D)


class Services(unittest.TestCase):
    def test_table(self):
        self.assertEqual(wfc.dns_for("off"), None)
        self.assertEqual(wfc.dns_for("wiimmfi"), ("178.62.43.212", "178.62.43.212"))
        self.assertEqual(wfc.dns_for("wiilink"), ("5.161.56.11", "5.161.56.11"))

    def test_unknown_or_bad_value_is_off(self):
        for v in ("", "nope", None, 3, "WIIMMFI ", ["wiimmfi"]):
            self.assertIsNone(wfc.dns_for(v), v)

    def test_every_dns_is_a_dotted_quad(self):
        for k, v in wfc.SERVICES.items():
            if v: self.assertEqual(len(wfc.ip_bytes(v["dns"])), 4, k)

    def test_ip_bytes_refuses_garbage(self):
        for bad in ("", "1.2.3", "1.2.3.256", "a.b.c.d", "0.0.0.0", "1.2.3.4.5", None):
            with self.assertRaises(wfc.WfcError, msg=repr(bad)): wfc.ip_bytes(bad)


class Patch(unittest.TestCase):
    def test_dns_goes_into_the_configured_slot_and_the_checksum_follows(self):
        fw = make_fw()
        out, rep = wfc.patch_firmware(fw, ("178.62.43.212", "178.62.43.212"))
        s = slot(out, 0)
        self.assertEqual(s[DNS1:DNS1 + 4], bytes([178, 62, 43, 212]))
        self.assertEqual(s[DNS2:DNS2 + 4], bytes([178, 62, 43, 212]))
        self.assertEqual(struct.unpack_from("<H", s, 254)[0], crc16(s[:254]))
        self.assertEqual(rep["slots"], [1])

    def test_nothing_else_changes(self):
        fw = make_fw()
        out, _ = wfc.patch_firmware(fw, ("5.161.56.11", "5.161.56.11"))
        diff = [i for i in range(SIZE) if fw[i] != out[i]]
        lo, hi = SLOTS + DNS1, SLOTS + DNS2 + 4
        self.assertTrue(all(lo <= i < hi or SLOTS + 254 <= i < SLOTS + 256 for i in diff), diff[:8])
        self.assertEqual(slot(out, 0)[240:246], bytes([1, 2, 3, 4, 5, 6]))     # the WFC id stays
        self.assertEqual(slot(out, 0)[SSID:SSID + 7], b"homenet")

    def test_input_is_not_mutated_and_a_copy_comes_back(self):
        fw = bytearray(make_fw()); before = bytes(fw)
        out, _ = wfc.patch_firmware(fw, ("1.2.3.4", "1.2.3.4"))
        self.assertEqual(bytes(fw), before)
        self.assertIsInstance(out, bytes)

    def test_every_configured_slot_and_only_those(self):
        out, rep = wfc.patch_firmware(make_fw(configured=(0, 2)), ("1.2.3.4", "5.6.7.8"))
        self.assertEqual(rep["slots"], [1, 3])
        self.assertEqual(slot(out, 1)[DNS1:DNS1 + 4], b"\0\0\0\0")
        self.assertEqual(slot(out, 1)[STATUS], 0xFF)
        self.assertEqual(slot(out, 2)[DNS2:DNS2 + 4], bytes([5, 6, 7, 8]))

    def test_aoss_slot_is_left_alone(self):
        fw = bytearray(make_fw(configured=(0,)))
        fw[SLOTS + STATUS] = 0x01
        out, rep = wfc.patch_firmware(bytes(fw), ("1.2.3.4", "1.2.3.4"))
        self.assertNotIn(1, rep["slots"])

    def test_no_configured_slot_makes_slot_one_for_the_built_in_network(self):
        out, rep = wfc.patch_firmware(make_fw(configured=()), ("178.62.43.212", "178.62.43.212"))
        s = slot(out, 0)
        self.assertEqual(rep["slots"], [1])
        self.assertEqual(s[SSID:SSID + 7], b"melonAP")
        self.assertEqual((s[STATUS], s[CONF]), (0x00, 0x01))
        self.assertEqual(s[192:200], b"\0" * 8)                                  # address and gateway 0: the guest asks DHCP
        self.assertEqual(s[DNS1:DNS1 + 4], bytes([178, 62, 43, 212]))
        self.assertEqual(s[232], 7)                                             # SSID length
        self.assertEqual(struct.unpack_from("<H", s, 254)[0], crc16(s[:254]))
        self.assertEqual(slot(out, 1)[STATUS], 0xFF)

    def test_idempotent(self):
        a, _ = wfc.patch_firmware(make_fw(), ("1.2.3.4", "1.2.3.4"))
        b, _ = wfc.patch_firmware(a, ("1.2.3.4", "1.2.3.4"))
        self.assertEqual(a, b)

    def test_other_firmware_sizes(self):
        for size in (0x20000, 0x80000):
            out, rep = wfc.patch_firmware(make_fw(size=size), ("1.2.3.4", "1.2.3.4"))
            self.assertEqual(rep["slots"], [1], size)

    def test_refusals_never_return_bytes(self):
        bad = [b"", bytes(100), b"\xff" * SIZE, bytes(SIZE), make_fw(size=0x30000), make_fw(user=SIZE),     # all-FF / all-zero / odd size / user block past the end
               make_fw(user=0x200), None, "text", make_fw()[:-1]]
        for fw in bad:
            with self.assertRaises(wfc.WfcError, msg=repr(fw)[:30]): wfc.patch_firmware(fw, ("1.2.3.4", "1.2.3.4"))

    def test_bad_dns_is_refused(self):
        for dns in (("", ""), ("1.2.3.4",), None, ("x", "y"), ("0.0.0.0", "1.2.3.4")):
            with self.assertRaises(wfc.WfcError, msg=repr(dns)): wfc.patch_firmware(make_fw(), dns)


class Prepare(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.orig = os.path.join(self.d, "system", "ds", "fw.bin")
        os.makedirs(os.path.dirname(self.orig))
        open(self.orig, "wb").write(make_fw())
        self.work = os.path.join(self.d, "state", "ds", "firmware-online.bin")
        self.sha = lambda p: hashlib.sha1(open(p, "rb").read()).hexdigest()

    def go(self, service="wiimmfi", orig=None, log=None):
        return wfc.prepare(service, orig or self.orig, self.work, log=log or (lambda *a: None))

    def test_off_returns_the_original_and_writes_nothing(self):
        for v in ("off", "", "nope", None):
            self.assertEqual(self.go(v), {"path": self.orig, "service": "off", "error": None})
        self.assertFalse(os.path.exists(os.path.dirname(self.work)))

    def test_on_builds_the_copy_and_never_touches_the_original(self):
        before = self.sha(self.orig)
        r = self.go()
        self.assertEqual((r["path"], r["service"], r["error"]), (self.work, "wiimmfi", None))
        self.assertEqual(self.sha(self.orig), before)
        out = open(self.work, "rb").read()
        self.assertEqual(slot(out, 0)[DNS1:DNS1 + 4], bytes([178, 62, 43, 212]))

    def test_the_guest_can_keep_its_own_changes_between_launches(self):
        self.go()
        fw = bytearray(open(self.work, "rb").read())
        fw[SLOTS + 240:SLOTS + 246] = bytes([9, 9, 9, 9, 9, 9])           # the game wrote its WFC id
        open(self.work, "wb").write(bytes(fw))
        self.go()
        self.assertEqual(slot(open(self.work, "rb").read(), 0)[240:246], bytes([9] * 6))

    def test_a_service_change_rewrites_the_dns_only(self):
        self.go("wiimmfi"); self.go("wiilink")
        self.assertEqual(slot(open(self.work, "rb").read(), 0)[DNS1:DNS1 + 4], bytes([5, 161, 56, 11]))

    def test_a_replaced_original_rebuilds_the_copy_and_keeps_the_old_one_once(self):
        self.go()
        old = open(self.work, "rb").read()
        open(self.orig, "wb").write(make_fw(ssid=b"othernet"))
        self.go()
        self.assertEqual(open(self.work + ".prev", "rb").read(), old)
        self.assertEqual(slot(open(self.work, "rb").read(), 0)[SSID:SSID + 8], b"othernet")

    def test_missing_or_empty_or_bad_original_is_offline_and_writes_nothing(self):
        logs = []
        for content in (None, b"", b"\xff" * 64):
            p = os.path.join(self.d, "x.bin")
            if os.path.exists(p): os.unlink(p)
            if content is not None: open(p, "wb").write(content)
            r = self.go(orig=p, log=lambda *a: logs.append(a))
            self.assertEqual((r["path"], r["service"]), (p, "off"))
            self.assertTrue(r["error"])
        self.assertFalse(os.path.exists(os.path.dirname(self.work)))
        self.assertTrue(logs)

    def test_a_failed_patch_keeps_the_last_good_copy(self):
        self.go()
        good = open(self.work, "rb").read()
        open(self.work, "wb").write(b"")                                  # the copy got damaged
        open(self.orig, "wb").write(b"")                                  # and the original too
        r = self.go()
        self.assertEqual(r["service"], "off")
        self.assertEqual(open(self.work, "rb").read(), b"")               # not replaced by a guess; the caller runs on the original path
        self.assertNotEqual(good, b"")

    def test_no_tmp_file_is_left(self):
        self.go()
        self.assertEqual(sorted(os.listdir(os.path.dirname(self.work))), ["firmware-online.bin", "firmware-online.json"])


class Config(unittest.TestCase):
    MODES = modelib.load_modes()

    def cfg(self, **kw):
        text, env = modelib.build_config("ds", self.MODES, {}, storage="/storage", **kw)
        return tomllib.loads(text)

    def test_default_firmware_path_is_the_onboarding_copy_never_the_users_file(self):
        self.assertEqual(self.cfg()["DS"]["FirmwarePath"], "/storage/eternalos/state/ds/firmware.bin")

    def test_firmware_override_wins(self):
        self.assertEqual(self.cfg(firmware="/storage/eternalos/state/ds/firmware-online.bin")["DS"]["FirmwarePath"],
                         "/storage/eternalos/state/ds/firmware-online.bin")

    def test_dsi_ignores_the_override(self):
        text, _ = modelib.build_config("dsi", self.MODES, {}, storage="/storage", firmware="/x/fw.bin")
        self.assertNotIn("/x/fw.bin", text)


class OnTopOfTheOnboardingCopy(unittest.TestCase):
    """runtime.Real._prepare_online builds firmware-online.bin from state/ds/firmware.bin (workcopy.prepare_firmware), not from the user's file."""

    def setUp(self):
        import runtime
        self.rt = runtime
        self.d = tempfile.mkdtemp()
        os.makedirs(self.d + "/eternalos/system/ds"); os.makedirs(self.d + "/eternalos/state/ds")
        self.user = self.d + "/eternalos/system/ds/firmware.bin"; self.copy = self.d + "/eternalos/state/ds/firmware.bin"
        open(self.user, "wb").write(make_fw(ssid=b"usernet"))
        open(self.copy, "wb").write(make_fw(ssid=b"copynet"))                # the onboarding copy differs: it carries the guest's own edits
        self.real = runtime.Real(modelib.load_modes(), self.d, log=lambda *a: None)
        self.real._own = lambda p: None
        self.svc = "wiimmfi"
        self._orig = runtime.sbclient.settings
        runtime.sbclient.settings = lambda: {"online.ds": self.svc}

    def tearDown(self):
        self.rt.sbclient.settings = self._orig

    def test_built_from_the_copy_and_used_by_config(self):
        self.real._prepare_online("ds", self.copy)
        out = self.d + "/eternalos/state/ds/firmware-online.bin"
        self.assertEqual(self.real.firmware, out)
        self.assertEqual(slot(open(out, "rb").read(), 0)[SSID:SSID + 7], b"copynet")
        self.assertEqual(open(self.user, "rb").read(), make_fw(ssid=b"usernet"))
        self.assertEqual(open(self.copy, "rb").read(), make_fw(ssid=b"copynet"))     # neither base file is written

    def test_off_and_onboarding_use_the_plain_copy(self):
        self.svc = "off"; self.real._prepare_online("ds", self.copy); self.assertIsNone(self.real.firmware)
        self.svc = "wiimmfi"; type(self.real).onboarding = property(lambda s: True)
        try:
            self.real._prepare_online("ds", self.copy); self.assertIsNone(self.real.firmware)
        finally: del type(self.real).onboarding

    def test_dsi_never(self):
        self.real._prepare_online("dsi", self.copy); self.assertIsNone(self.real.firmware)


class Schema(unittest.TestCase):
    def test_key_and_row(self):
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "sysbridge"))
        import schema
        t, lo, hi, default = schema.KEYS["online.ds"]
        self.assertEqual((t, default), (str, "off"))
        self.assertEqual(schema.META["online.ds"]["choices"], ["off", "wiimmfi", "wiilink"])
        self.assertEqual(list(schema.META["online.ds"]["choices"]), [k for k in wfc.SERVICES])
        rows = [r for p in schema.DS_PAGES if p["id"] == "developer" for r in p["rows"]]   # the advanced page; home tiles are full (8 on a DS screen)
        self.assertNotIn("online.ds", [r.get("key") for p in schema.PAGES for r in p["rows"]])       # 3DS: no cheap online service yet
        self.assertIn("localplay.enabled", [r.get("key") for p in schema.PAGES for r in p["rows"]])
        self.assertIn({"kind": "setting", "key": "online.ds"}, rows)


if __name__ == "__main__":
    unittest.main()
