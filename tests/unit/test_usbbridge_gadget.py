"""Gadget and daemon of the USB bridge against a fake configfs (a temp dir) and a fake FunctionFS (socketpairs)."""
import json
import os
import socket
import struct
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from usbbridge import gadget as G  # noqa: E402
from usbbridge import usbd  # noqa: E402
from usbbridge.wire import CMD, REPLY_OK, decode, encode  # noqa: E402


def rd(*p):
    with open(os.path.join(*p)) as f:
        return f.read()


class Descriptors(unittest.TestCase):
    def test_descriptor_blob_is_wellformed(self):
        b = G.ffs_descriptors()
        magic, length, flags = struct.unpack_from("<III", b)
        self.assertEqual((magic, length, flags), (3, len(b), 1 | 2 | 8))
        fs_n, hs_n, os_n = struct.unpack_from("<III", b, 12)
        self.assertEqual((fs_n, hs_n, os_n), (3, 3, 1))
        o = 24
        for mps in (64, 512):
            self.assertEqual(b[o:o + 9], bytes([9, 4, 0, 0, 2, 0xFF, 0x44, 0x53, 1]))
            self.assertEqual(struct.unpack_from("<BBBBHB", b, o + 9), (7, 5, 0x01, 2, mps, 0))
            self.assertEqual(struct.unpack_from("<BBBBHB", b, o + 16), (7, 5, 0x82, 2, mps, 0))
            o += 23
        self.assertEqual(struct.unpack_from("<BIHHBB", b, o), (0, 35, 1, 4, 1, 0))
        self.assertEqual(b[o + 13:o + 21], b"WINUSB\0\0")
        self.assertEqual(o + 35, len(b))

    def test_strings_blob(self):
        s = G.ffs_strings()
        self.assertEqual(struct.unpack_from("<IIII", s), (2, len(s), 1, 1))
        self.assertTrue(s.endswith(b"EternalOS\0"))

    def test_constants(self):
        self.assertEqual(G.LANDING_URL, "https://eternal.mu/os/connect/")
        self.assertEqual(G.PRODUCT, "EternalOS")
        self.assertGreaterEqual(G.BCD_USB, 0x0201)  # BOS descriptors exist from USB 2.1


class TmpConfigfs(G.Configfs):
    """A temp dir has plain attribute files where configfs has none after rmdir: remove them with the directory."""
    def rmdir(self, *parts):
        d = self.p(*parts)
        for n in os.listdir(d):
            if os.path.isfile(os.path.join(d, n)) and not os.path.islink(os.path.join(d, n)):
                os.unlink(os.path.join(d, n))
        os.rmdir(d)


class FakeConfigfs(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfs = TmpConfigfs(self.tmp.name)
        self.g = os.path.join(self.tmp.name, "usb_gadget", "eternalos")

    def tearDown(self):
        self.tmp.cleanup()

    def test_create_with_ncm_first_and_webusb_and_os_desc(self):
        gad = G.Gadget({"ncm": {"host_addr": "02:00:00:00:00:01"}, "serial": "abc", "max_speed": "high-speed"}, self.cfs)
        gad.build()
        self.assertEqual(rd(self.g, "idVendor"), "0x1209"); self.assertEqual(rd(self.g, "idProduct"), "0x0002")
        self.assertEqual(rd(self.g, "bcdUSB"), "0x0210"); self.assertEqual(rd(self.g, "bDeviceClass"), "0xEF")
        self.assertEqual(rd(self.g, "strings/0x409/product"), "EternalOS")
        self.assertEqual(rd(self.g, "strings/0x409/serialnumber"), "abc")
        self.assertEqual(rd(self.g, "functions/ncm.usb0/host_addr"), "02:00:00:00:00:01")
        self.assertEqual(rd(self.g, "webusb/landingPage"), "https://eternal.mu/os/connect/")
        self.assertEqual((rd(self.g, "webusb/use"), rd(self.g, "webusb/bVendorCode")), ("1", "0xce"))
        self.assertEqual((rd(self.g, "os_desc/qw_sign"), rd(self.g, "os_desc/b_vendor_code"), rd(self.g, "os_desc/use")), ("MSFT100", "0xcd", "1"))
        self.assertTrue(os.path.islink(os.path.join(self.g, "os_desc", "c.1")))
        self.assertTrue(os.path.islink(os.path.join(self.g, "configs/c.1/ncm.usb0")))
        self.assertTrue(os.path.islink(os.path.join(self.g, "configs/c.1/ffs.eternalos")))
        # function link order = creation order (ctime, then name as the tiebreak is irrelevant: ncm is linked in build() first)
        self.assertLess(os.lstat(os.path.join(self.g, "configs/c.1/ncm.usb0")).st_ino, os.lstat(os.path.join(self.g, "configs/c.1/ffs.eternalos")).st_ino)
        self.assertEqual(gad.bind("fake-udc"), "fake-udc"); self.assertEqual(rd(self.g, "UDC"), "fake-udc")

    def test_without_ncm_only_the_vendor_function(self):
        G.Gadget({}, self.cfs).build()
        self.assertFalse(os.path.exists(os.path.join(self.g, "functions", "ncm.usb0")))
        self.assertEqual(rd(self.g, "bDeviceClass") if os.path.exists(os.path.join(self.g, "bDeviceClass")) else "", "")

    def test_adopt_existing_gadget_adds_function_and_rebinds(self):
        base = self.cfs.p("g1")
        os.makedirs(os.path.join(base, "configs", "b.1"))
        os.makedirs(os.path.join(base, "functions", "ncm.usb0"))
        os.symlink(os.path.join(base, "functions", "ncm.usb0"), os.path.join(base, "configs", "b.1", "ncm.usb0"))
        with open(os.path.join(base, "UDC"), "w") as f:
            f.write("fe800000.usb\n")
        gad = G.Gadget({"adopt": "g1"}, self.cfs)
        gad.build()
        self.assertTrue(os.path.islink(os.path.join(base, "configs", "b.1", "ffs.eternalos")))
        self.assertTrue(os.path.islink(os.path.join(base, "configs", "b.1", "ncm.usb0")))  # untouched
        self.assertEqual(rd(base, "UDC").strip(), "")  # unbound while it changed
        self.assertEqual(gad.bind(), "fe800000.usb")  # back on the UDC it had
        gad.teardown()
        self.assertFalse(os.path.exists(os.path.join(base, "configs", "b.1", "ffs.eternalos")))
        self.assertTrue(os.path.islink(os.path.join(base, "configs", "b.1", "ncm.usb0")))
        self.assertEqual(rd(base, "UDC"), "fe800000.usb")

    def test_teardown_removes_what_build_made(self):
        gad = G.Gadget({"ncm": True}, self.cfs); gad.build(); gad.teardown()
        self.assertFalse(os.path.exists(self.g))


class DaemonLoop(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.mkdir(os.path.join(self.tmp.name, "games"))
        self.profile = {"name": "t", "usb_bridge": {"model": "Test", "roots": {"games": {"path": os.path.join(self.tmp.name, "games")}}}}
        ota = {"release": os.path.join(self.tmp.name, "release.json"), "state_dir": self.tmp.name, "channel_default": "stable"}
        for path, o in ((ota["release"], {"version": "0.9.1", "build": 12}), (os.path.join(self.tmp.name, "state.json"), {"channel": "beta"}),
                        (os.path.join(self.tmp.name, "ota.json"), ota)):
            with open(path, "w") as f:
                json.dump(o, f)
        self.ota = os.path.join(self.tmp.name, "ota.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_device_info_reads_profile_release_and_channel(self):
        i = usbd.device_info(self.profile, self.ota)
        self.assertEqual((i["model"], i["os_version"], i["channel"], i["build"]), ("Test", "0.9.1", "beta", 12))
        self.assertEqual(usbd.device_info({"name": "n"}, "/nonexistent")["os_version"], "unknown")

    def test_serve_answers_over_transfer_boundaries_and_survives_a_dead_read(self):
        host, dev = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        bridge, lock, stop = usbd.make_bridge(self.profile, self.ota), threading.Lock(), threading.Event()
        fail = [1]

        def read():
            if fail[0]:
                fail[0] = 0
                raise OSError("ESHUTDOWN")
            return dev.recv(1 << 20)
        t = threading.Thread(target=usbd.serve, args=(read, dev.send, bridge, lock, stop), daemon=True); t.start()
        host.settimeout(5)
        host.send(encode(CMD["INFO"], 1))
        c, s, p = decode(host.recv(1 << 20))
        info = json.loads(p)
        self.assertEqual((c, s, info["model"], info["proto"]), (CMD["INFO"] | REPLY_OK, 1, "Test", 2))
        stop.set(); host.close(); dev.close(); t.join(2)

    def test_disconnect_event_drops_open_uploads(self):
        a, b = socket.socketpair()
        bridge, lock, stop = usbd.make_bridge(self.profile, self.ota), threading.Lock(), threading.Event()
        h, _ = bridge.files.put_begin("games", "g.3dsx", 10, 0, False)
        self.assertEqual(bridge.files.put_chunk(h, 0, b"3DSX"), 4)
        self.assertEqual(len(bridge.files.uploads), 1)
        th = threading.Thread(target=usbd.ep0_events, args=(b.fileno(), bridge, lock, stop), daemon=True); th.start()
        a.send(struct.pack("<8sB3x", b"", G.EV_DISABLE))
        for _ in range(100):
            if not bridge.files.uploads:
                break
            threading.Event().wait(0.02)
        self.assertEqual(len(bridge.files.uploads), 0)
        self.assertEqual(bridge.files.list("games")["entries"], [])
        _, committed = bridge.files.put_begin("games", "g.3dsx", 10, 0, resume=True)
        self.assertEqual(committed, 4)
        bridge.disconnect()
        stop.set(); a.close(); th.join(2); b.close()


if __name__ == "__main__":
    unittest.main()
