"""Framing + command dispatch of the USB bridge (device side), against the vectors the JS client is also tested with."""
import json
import os
import struct
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", ".."))
from usbbridge.files import FileService  # noqa: E402
from usbbridge.service import Bridge  # noqa: E402
from usbbridge.wire import CMD, ERR, REPLY_ERR, REPLY_OK, ProtocolError, crc32, decode, encode  # noqa: E402

VECTORS = json.load(open(os.path.join(HERE, "..", "..", "installer", "test", "wire-vectors.json")))["vectors"]


class Wire(unittest.TestCase):
    def test_vectors(self):
        for v in VECTORS:
            self.assertEqual(encode(v["cmd"], v["seq"], bytes.fromhex(v["payload"])).hex(), v["hex"], v["name"])
            self.assertEqual(decode(bytes.fromhex(v["hex"])), (v["cmd"], v["seq"], bytes.fromhex(v["payload"])), v["name"])

    def test_512_multiple_gets_one_pad_byte(self):
        m = encode(1, 1, b"a" * (512 - 16))
        self.assertEqual((len(m), m[-1]), (513, 0))
        self.assertEqual(decode(m)[2], b"a" * 496)

    def test_damage_detected(self):
        m = bytearray(encode(1, 1, b"hello"))
        m[-1] ^= 1
        with self.assertRaises(ProtocolError) as c:
            decode(bytes(m))
        self.assertEqual(c.exception.code, ERR["BAD_CRC"])
        for bad in (b"", b"x" * 15, b"\0" * 16, encode(1, 1, b"abc")[:18]):
            with self.assertRaises(ProtocolError):
                decode(bad)


class BridgeDispatch(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.mkdir(os.path.join(self.tmp.name, "games"))
        self.b = Bridge(FileService({"games": {"path": os.path.join(self.tmp.name, "games")}}),
                        lambda: {"model": "test", "os_version": "1.2.3", "channel": "stable"}, max_chunk=1000)

    def tearDown(self):
        self.tmp.cleanup()

    def call(self, cmd, payload=b"", seq=5):
        c, s, p = decode(self.b.process(encode(cmd, seq, payload)))
        self.assertEqual(s, seq)
        return c, p

    def j(self, cmd, o):
        c, p = self.call(cmd, json.dumps(o).encode())
        return c, (json.loads(p) if c == cmd | REPLY_OK and p else p)

    def err(self, cmd, payload):
        c, p = self.call(cmd, payload)
        self.assertEqual(c, REPLY_ERR)
        return struct.unpack_from("<II", p)

    def test_hello_is_v2_running_os_with_file_cap(self):
        c, p = self.call(CMD["HELLO"])
        self.assertEqual(c, CMD["HELLO"] | REPLY_OK)
        self.assertEqual(struct.unpack("<IIQQII", p), (2, 1000, 0, 0xFFFFFFFFFFFFFFFF, 2, 2))

    def test_info_lists_roots(self):
        _, i = self.j(CMD["INFO"], {})
        self.assertEqual((i["proto"], i["model"], i["os_version"], i["channel"]), (2, "test", "1.2.3", "stable"))
        self.assertEqual(i["roots"], [{"name": "games", "readonly": False}])

    def test_install_commands_are_unsupported_here(self):
        for c in (CMD["BEGIN"], CMD["CHUNK"], CMD["END_ENTRY"], CMD["DONE"], CMD["ABORT"], 0x7E):
            self.assertEqual(self.err(c, b"")[0], ERR["UNSUPPORTED"])

    def test_bad_crc_is_answered_with_the_request_seq(self):
        m = bytearray(encode(CMD["LIST"], 77, b"{}"))
        m[-1] ^= 1
        c, s, p = decode(self.b.process(bytes(m)))
        self.assertEqual((c, s, struct.unpack_from("<I", p)[0]), (REPLY_ERR, 77, ERR["BAD_CRC"]))

    def test_bad_json_and_fields_are_bad_request(self):
        self.assertEqual(self.err(CMD["LIST"], b"not json")[0], ERR["BAD_REQUEST"])
        self.assertEqual(self.err(CMD["LIST"], b"[1]")[0], ERR["BAD_REQUEST"])
        self.assertEqual(self.err(CMD["GET"], b'{"root":"games","path":"a","offset":-1}')[0], ERR["BAD_REQUEST"])
        self.assertEqual(self.err(CMD["PUT_BEGIN"], b'{"root":"games","path":"a","size":"x","crc":0}')[0], ERR["BAD_REQUEST"])

    def test_put_get_delete_through_the_wire_with_chunking_and_resume(self):
        data = os.urandom(2500)
        _, p = self.call(CMD["PUT_BEGIN"], json.dumps({"root": "games", "path": "d/x.bin", "size": 2500, "crc": crc32(data)}).encode())
        h, committed = struct.unpack("<IQ", p)
        self.assertEqual(committed, 0)
        self.call(CMD["PUT_CHUNK"], struct.pack("<IQ", h, 0) + data[:1000])
        self.b.disconnect()  # cable pulled
        _, p = self.call(CMD["PUT_BEGIN"], json.dumps({"root": "games", "path": "d/x.bin", "size": 2500, "crc": crc32(data), "resume": True}).encode())
        h, committed = struct.unpack("<IQ", p)
        self.assertEqual(committed, 1000)
        for o in range(committed, 2500, 1000):
            self.call(CMD["PUT_CHUNK"], struct.pack("<IQ", h, o) + data[o:o + 1000])
        _, p = self.call(CMD["PUT_END"], struct.pack("<I", h))
        self.assertEqual(struct.unpack("<Q", p)[0], 2500)
        out = b""
        while len(out) < 2500:
            _, p = self.call(CMD["GET"], json.dumps({"root": "games", "path": "d/x.bin", "offset": len(out), "length": 999999}).encode())
            size, = struct.unpack_from("<Q", p)
            self.assertLessEqual(len(p) - 8, 1000)  # capped at max_chunk
            out += p[8:]
        self.assertEqual((size, out), (2500, data))
        _, st = self.j(CMD["STAT"], {"root": "games", "path": "d/x.bin"})
        self.assertEqual(st["size"], 2500)
        self.assertEqual(self.j(CMD["DELETE"], {"root": "games", "path": "d/x.bin"})[0], CMD["DELETE"] | REPLY_OK)
        self.assertEqual(self.err(CMD["STAT"], b'{"root":"games","path":"d/x.bin"}')[0], ERR["NOT_FOUND"])

    def test_delete_outside_root_refused_over_the_wire(self):
        self.assertEqual(self.err(CMD["DELETE"], b'{"root":"games","path":"../../etc/passwd"}')[0], ERR["BAD_PATH"])
        self.assertEqual(self.err(CMD["DELETE"], b'{"root":"games"}')[0], ERR["BAD_PATH"])
        self.assertEqual(self.err(CMD["DELETE"], b'{}')[0], ERR["BAD_ROOT"])


if __name__ == "__main__":
    unittest.main()
