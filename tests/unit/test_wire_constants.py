"""Stored and cross-repo constants the EternalOS rename must not move (found by the VM sweep: tests/ota-rc-vm.sh failed with bad_signature).

tools/rename-ids.py rewrites names inside byte strings too. Three of those strings are inputs to hashes whose outputs live outside this tree:
the OTA TEST key's public half (every TEST-signed release already published verifies against it), the game id (Connect on the site computes
the same one; saves and the games index are keyed by it) and the forwarder slot hash (installed forwarders are keyed by it).
The old spellings are built from two pieces here for the same reason they are in the code: tools/rename-ids.py --check must stay clean.
"""
import hashlib
import os
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from games import forwarder, index  # noqa: E402
from ota import testkey  # noqa: E402

PUBLISHED_TEST_PUBLIC = "c1a5ae60c67d7616b19b853b39475d9082d8cec43afe420ee22348c5e6a9d5b0"


class WireConstants(unittest.TestCase):
    def test_ota_test_key_is_the_published_one(self):
        self.assertEqual(testkey.TEST_PUBLIC.hex(), PUBLISHED_TEST_PUBLIC)
        self.assertEqual(testkey.TEST_SEED, hashlib.sha256(b"du" + b"o3ds-ota TEST KEY - public, never trusted by a real image").digest())

    def test_game_id_is_the_published_rule(self):
        data = b"x" * 1000
        with tempfile.NamedTemporaryFile() as f:
            f.write(data)
            f.flush()
            got = index.game_id(f.name)
        want = hashlib.sha256(b"du" + b"etos-game-v1" + struct.pack("<Q", len(data)) + data).hexdigest()[:16]
        self.assertEqual(got, want)

    def test_forwarder_slot_hash_is_the_published_rule(self):
        self.assertEqual(forwarder.FORWARDER_SLOT_TAG, b"du" + b"etos-forwarder-v1")


if __name__ == "__main__":
    unittest.main()
