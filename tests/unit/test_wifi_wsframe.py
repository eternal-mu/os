"""Wi-Fi transport: WebSocket handshake and framing (usbbridge/wsframe.py, RFC 6455 as far as the bridge needs it)."""
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from usbbridge import wsframe as W  # noqa: E402


def masked(opcode, payload=b"", fin=True, key=b"\x01\x02\x03\x04", rsv=0):
    """A client frame (always masked)."""
    n = len(payload)
    head = bytes([(0x80 if fin else 0) | rsv | opcode])
    if n < 126:
        head += bytes([0x80 | n])
    elif n < 65536:
        head += bytes([0x80 | 126]) + struct.pack(">H", n)
    else:
        head += bytes([0x80 | 127]) + struct.pack(">Q", n)
    return head + key + bytes(b ^ key[i % 4] for i, b in enumerate(payload))


GOOD = {"host": "192.168.1.23:8731", "upgrade": "websocket", "connection": "keep-alive, Upgrade",
        "sec-websocket-key": "dGhlIHNhbXBsZSBub25jZQ==", "sec-websocket-version": "13"}


class Handshake(unittest.TestCase):
    def test_accept_key_is_the_rfc_example(self):
        self.assertEqual(W.accept_key("dGhlIHNhbXBsZSBub25jZQ=="), "s3pPLMBiTxaQ9kYGzzhZRbK+xOo=")

    def test_good_request(self):
        self.assertEqual(W.check_handshake(GOOD), "s3pPLMBiTxaQ9kYGzzhZRbK+xOo=")

    def test_refusals(self):
        for drop, status in (("upgrade", 400), ("connection", 400), ("sec-websocket-key", 400)):
            h = dict(GOOD)
            del h[drop]
            with self.assertRaises(W.HandshakeError) as c:
                W.check_handshake(h)
            self.assertEqual(c.exception.status, status, drop)
        with self.assertRaises(W.HandshakeError) as c:
            W.check_handshake(dict(GOOD, **{"sec-websocket-version": "8"}))
        self.assertEqual(c.exception.status, 426)
        with self.assertRaises(W.HandshakeError) as c:   # the key must be base64 of 16 bytes
            W.check_handshake(dict(GOOD, **{"sec-websocket-key": "c2hvcnQ="}))
        self.assertEqual(c.exception.status, 400)


class Frames(unittest.TestCase):
    def test_server_frames_are_unmasked_with_the_right_length_form(self):
        self.assertEqual(W.frame(W.OP_BINARY, b"abc"), b"\x82\x03abc")
        self.assertEqual(W.frame(W.OP_BINARY, b"x" * 300)[:4], b"\x82\x7e\x01\x2c")
        self.assertEqual(W.frame(W.OP_BINARY, b"x" * 70000)[:10], b"\x82\x7f" + struct.pack(">Q", 70000))
        self.assertEqual(W.frame(W.OP_PING), b"\x89\x00")
        self.assertEqual(W.frame(W.OP_BINARY, b"a", fin=False)[0], 0x02)

    def test_close_payload(self):
        self.assertEqual(W.close_payload(1000, "bye"), struct.pack(">H", 1000) + b"bye")


class Reading(unittest.TestCase):
    def feed_all(self, data, step=None, **kw):
        p = W.Parser(**kw)
        out = []
        for i in range(0, len(data), step or len(data)):
            out += p.feed(data[i:i + (step or len(data))])
        return out

    def test_small_medium_and_large_messages(self):
        for n in (0, 5, 125, 126, 300, 65535, 65536, 70000):
            payload = bytes(range(256)) * (n // 256) + bytes(range(n % 256))
            self.assertEqual(self.feed_all(masked(W.OP_BINARY, payload)), [("message", payload)], n)

    def test_one_byte_at_a_time(self):
        data = masked(W.OP_BINARY, b"hello world" * 20)
        self.assertEqual(self.feed_all(data, step=1), [("message", b"hello world" * 20)])

    def test_two_messages_in_one_read(self):
        self.assertEqual(self.feed_all(masked(W.OP_BINARY, b"one") + masked(W.OP_BINARY, b"two")), [("message", b"one"), ("message", b"two")])

    def test_fragmented_message(self):
        data = masked(W.OP_BINARY, b"aaa", fin=False) + masked(W.OP_CONT, b"bbb", fin=False) + masked(W.OP_CONT, b"ccc")
        self.assertEqual(self.feed_all(data), [("message", b"aaabbbccc")])
        self.assertEqual(self.feed_all(data, step=1), [("message", b"aaabbbccc")])

    def test_ping_between_fragments_is_reported_and_the_message_survives(self):
        data = masked(W.OP_BINARY, b"aa", fin=False) + masked(W.OP_PING, b"p") + masked(W.OP_CONT, b"bb")
        self.assertEqual(self.feed_all(data), [("ping", b"p"), ("message", b"aabb")])

    def test_pong_and_close(self):
        self.assertEqual(self.feed_all(masked(W.OP_PONG, b"x")), [("pong", b"x")])
        self.assertEqual(self.feed_all(masked(W.OP_CLOSE, struct.pack(">H", 1000) + b"done")), [("close", 1000, "done")])
        self.assertEqual(self.feed_all(masked(W.OP_CLOSE)), [("close", 1005, "")])

    def violation(self, data, code, **kw):
        with self.assertRaises(W.WSError) as c:
            self.feed_all(data, **kw)
        self.assertEqual(c.exception.code, code)

    def test_unmasked_client_frame_is_a_protocol_error(self):
        self.violation(b"\x82\x03abc", 1002)

    def test_text_frames_are_refused(self):
        self.violation(masked(W.OP_TEXT, b"hi"), 1003)

    def test_reserved_bits_and_opcodes(self):
        self.violation(masked(W.OP_BINARY, b"x", rsv=0x40), 1002)
        self.violation(masked(3, b"x"), 1002)

    def test_control_frame_rules(self):
        self.violation(masked(W.OP_PING, b"x", fin=False), 1002)        # control frames are never fragmented
        self.violation(masked(W.OP_PING, b"x" * 126), 1002)             # and carry at most 125 bytes

    def test_fragment_order(self):
        self.violation(masked(W.OP_CONT, b"x"), 1002)                   # continuation with nothing to continue
        self.violation(masked(W.OP_BINARY, b"a", fin=False) + masked(W.OP_BINARY, b"b"), 1002)   # new message mid-message

    def test_message_size_limit_applies_to_the_whole_message_and_to_the_header(self):
        self.violation(masked(W.OP_BINARY, b"x" * 101), 1009, max_message=100)
        self.violation(masked(W.OP_BINARY, b"x" * 60, fin=False) + masked(W.OP_CONT, b"x" * 60), 1009, max_message=100)
        self.violation(b"\x82\xff" + struct.pack(">Q", 1 << 40), 1009, max_message=100)   # refused from the header, nothing is buffered


if __name__ == "__main__":
    unittest.main()
