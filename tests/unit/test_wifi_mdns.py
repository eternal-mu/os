"""Wi-Fi transport: the .local name (usbbridge/mdns.py, a stdlib responder; the image's avahi is used instead when it runs)."""
import os
import socket
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "sysbridge"))
from usbbridge import mdns  # noqa: E402
import connectwifi as C  # noqa: E402


def query(name, qtype=1, qclass=1, qid=0, flags=0):
    q = b"".join(bytes([len(p)]) + p.encode() for p in name.split(".")) + b"\0"
    return struct.pack(">HHHHHH", qid, flags, 1, 0, 0, 0) + q + struct.pack(">HH", qtype, qclass)


class Answer(unittest.TestCase):
    def test_a_query_for_our_name_gets_our_address(self):
        r = mdns.build_answer(query("eternalos.local"), "eternalos", "192.168.1.23")
        qid, flags, qd, an = struct.unpack(">HHHH", r[:8])
        self.assertEqual((flags, qd, an), (0x8400, 0, 1))                # response, authoritative, no question echoed (RFC 6762 6)
        self.assertTrue(r.endswith(socket.inet_aton("192.168.1.23")))
        self.assertIn(b"\x09eternalos\x05local\x00", r)
        self.assertEqual(struct.unpack(">HHIH", r[r.index(b"\x00", 12) + 1:r.index(b"\x00", 12) + 11]), (1, 0x8001, 120, 4))   # A, cache-flush IN, ttl, rdlen

    def test_name_match_ignores_case(self):
        self.assertIsNotNone(mdns.build_answer(query("EternalOS.Local"), "eternalos", "10.0.0.2"))

    def test_other_names_types_and_responses_are_ignored(self):
        self.assertIsNone(mdns.build_answer(query("other.local"), "eternalos", "10.0.0.2"))
        self.assertIsNone(mdns.build_answer(query("eternalos.local", qtype=28), "eternalos", "10.0.0.2"))     # AAAA: we have no IPv6 answer
        self.assertIsNone(mdns.build_answer(query("eternalos.local", flags=0x8400), "eternalos", "10.0.0.2"))  # somebody else's response
        self.assertIsNone(mdns.build_answer(b"\x00" * 5, "eternalos", "10.0.0.2"))
        self.assertIsNone(mdns.build_answer(query("eternalos.local")[:-3], "eternalos", "10.0.0.2"))
        self.assertIsNone(mdns.build_answer(query("eternalos.local"), "eternalos", None))                      # no Wi-Fi address: say nothing

    def test_unicast_bit_is_accepted(self):
        self.assertIsNotNone(mdns.build_answer(query("eternalos.local", qclass=0x8001), "eternalos", "10.0.0.2"))


class Choice(unittest.TestCase):
    def test_default_name_and_profile_override(self):
        self.assertEqual(C.choose_name({}, False, "rgds"), ("eternalos", True))
        self.assertEqual(C.choose_name({"connect": {"hostname": "mydevice"}}, False, "rgds"), ("mydevice", True))

    def test_garbage_names_fall_back(self):
        self.assertEqual(C.choose_name({"connect": {"hostname": "bad name!"}}, False, "x"), ("eternalos", True))
        self.assertEqual(C.choose_name({"connect": {"hostname": "a" * 64}}, False, "x"), ("eternalos", True))

    def test_avahi_running_means_its_host_name_and_no_responder_of_ours(self):
        self.assertEqual(C.choose_name({}, True, "rgds"), ("rgds", False))

    def test_avahi_detection_is_a_pid_file_of_a_live_process(self):
        import tempfile
        d = tempfile.mkdtemp()
        self.assertFalse(C.avahi_running(d + "/none"))
        open(d + "/pid", "w").write(str(os.getpid()))
        self.assertTrue(C.avahi_running(d + "/pid"))
        open(d + "/pid", "w").write("999999999")
        self.assertFalse(C.avahi_running(d + "/pid"))
        open(d + "/pid", "w").write("junk")
        self.assertFalse(C.avahi_running(d + "/pid"))


class Serving(unittest.TestCase):
    def test_responder_answers_a_datagram_on_a_socket(self):
        srv = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        srv.bind(("127.0.0.1", 0))
        srv.settimeout(2)
        cli = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        cli.settimeout(2)
        cli.sendto(query("eternalos.local"), srv.getsockname())
        mdns.Responder(srv, "eternalos", lambda: "192.168.1.23").serve_once()
        data, _ = cli.recvfrom(1500)
        self.assertTrue(data.endswith(socket.inet_aton("192.168.1.23")))
        cli.sendto(query("nope.local"), srv.getsockname())
        mdns.Responder(srv, "eternalos", lambda: "192.168.1.23").serve_once()
        cli.settimeout(0.2)
        with self.assertRaises(socket.timeout):
            cli.recvfrom(1500)
        srv.close(); cli.close()


if __name__ == "__main__":
    unittest.main()
