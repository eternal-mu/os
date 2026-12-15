"""TEST signing key. The seed is public on purpose: it exists so tests and `tools/ota-make-release --test-key` can sign.
A device image must never ship TEST_PUBLIC in its key file; the real key is generated offline and is never in this repo."""
import hashlib

from . import ed25519

TEST_SEED = hashlib.sha256(b"eternalos-ota TEST KEY - public, never trusted by a real image").digest()
TEST_PUBLIC = ed25519.public_key(TEST_SEED)
OTHER_SEED = hashlib.sha256(b"eternalos-ota second test key (wrong-key tests)").digest()
