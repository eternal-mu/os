"""TEST signing key. The seed is public on purpose: it exists so tests and `tools/ota-make-release --test-key` can sign.
A device image must never ship TEST_PUBLIC in its key file; the real key is generated offline and is never in this repo."""
import hashlib

# The seeds keep the name they had when the first TEST-signed releases were published: those manifests verify against this key, so renaming the string
# would make every one of them "bad_signature" (tests/ota-rc-vm.sh). Two pieces so tools/rename-ids.py leaves them alone (tests/unit/test_wire_constants.py).

from . import ed25519

TEST_SEED = hashlib.sha256(b"du" + b"o3ds-ota TEST KEY - public, never trusted by a real image").digest()
TEST_PUBLIC = ed25519.public_key(TEST_SEED)
OTHER_SEED = hashlib.sha256(b"du" + b"o3ds-ota second test key (wrong-key tests)").digest()
