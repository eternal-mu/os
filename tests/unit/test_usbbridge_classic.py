"""CLASSIC (0x23): the read-only BIOS status Connect asks for when the card holds games of a console that needs a BIOS file (docs/classic-consoles.md).
It answers what sysbridge's classic.bios answers: file names, counts, present yes/no; never a hash, a path or a game name."""
import json, os, sys, unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
from usbbridge.files import FileService
from usbbridge.service import Bridge, ProtocolError
from usbbridge.wire import CMD, ERR

ANSWER = {"consoles": [{"system": "ps1", "name": "PlayStation", "dir": "ps1", "games": 2, "files": ["scph5500.bin"], "all_needed": False, "present": False}],
          "missing": ["PlayStation"]}


class ClassicVerb(unittest.TestCase):
    def test_wire_code_is_0x23_and_is_new(self):
        self.assertEqual(CMD["CLASSIC"], 0x23)
        self.assertEqual(len(set(CMD.values())), len(CMD))

    def test_read_only_json_from_sysbridge_and_advertised_in_info(self):
        calls = []
        b = Bridge(FileService({}), lambda: {}, classic_fn=lambda: calls.append(1) or ANSWER)
        self.assertEqual(json.loads(b.handle(CMD["CLASSIC"], b"{}")), ANSWER)
        self.assertEqual(json.loads(b.handle(CMD["CLASSIC"], b"")), ANSWER)
        self.assertTrue(json.loads(b.handle(CMD["INFO"], b""))["classic"])

    def test_unsupported_without_it_and_a_bad_request_is_refused(self):
        none = Bridge(FileService({}), lambda: {})
        with self.assertRaises(ProtocolError) as e:
            none.handle(CMD["CLASSIC"], b"{}")
        self.assertEqual(e.exception.code, ERR["UNSUPPORTED"])
        self.assertFalse(json.loads(none.handle(CMD["INFO"], b""))["classic"])
        b = Bridge(FileService({}), lambda: {}, classic_fn=lambda: ANSWER)
        with self.assertRaises(ProtocolError) as e:
            b.handle(CMD["CLASSIC"], b"[]")
        self.assertEqual(e.exception.code, ERR["BAD_REQUEST"])

    def test_a_failing_sysbridge_is_an_io_error_not_a_crash(self):
        def boom():
            raise OSError("no socket")
        with self.assertRaises(ProtocolError) as e:
            Bridge(FileService({}), lambda: {}, classic_fn=boom).handle(CMD["CLASSIC"], b"{}")
        self.assertEqual(e.exception.code, ERR["IO"])


if __name__ == "__main__":
    unittest.main()
