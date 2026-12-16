"""Wi-Fi transport: the password challenge (sysbridge/connectwifi.py Auth). No cleartext password on the wire, 5 failures = 60 s lockout,
a nonce works once."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "sysbridge"))
import connectwifi as C  # noqa: E402

PW = "abcd2345"


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def mk(password=PW, clock=None, **kw):
    cred = C.make_credential(password, salt=b"\x07" * 16)
    clock = clock or Clock()
    return C.Auth(lambda: cred, clock=clock, **kw), clock, cred


def login(auth, password=PW):
    ch = auth.challenge()
    return auth.verify(ch["nonce"], C.client_proof(password, ch["salt"], ch["iterations"], ch["nonce"]))


class Passwords(unittest.TestCase):
    def test_eight_characters_from_an_unambiguous_alphabet(self):
        seen = set()
        for _ in range(200):
            p = C.new_password()
            self.assertEqual(len(p), 8)
            self.assertTrue(set(p) <= set(C.ALPHABET), p)
            seen.add(p)
        self.assertGreater(len(seen), 190)
        self.assertFalse(set("0o1liO") & set(C.ALPHABET))

    def test_credential_holds_no_password(self):
        cred = C.make_credential(PW)
        self.assertEqual(set(cred), {"salt", "iterations", "key"})
        self.assertNotIn(PW, repr(cred))
        self.assertEqual(cred["iterations"], C.ITERATIONS)
        self.assertNotEqual(C.make_credential(PW)["salt"], cred["salt"])   # a fresh salt each time

    def test_what_the_user_types_is_normalised(self):
        self.assertEqual(C.normalize("  ABCD2345 "), PW)


class Challenge(unittest.TestCase):
    def test_good_password_logs_in(self):
        a, _, _ = mk()
        self.assertTrue(login(a))

    def test_challenge_carries_the_kdf_parameters_and_no_secret(self):
        a, _, cred = mk()
        ch = a.challenge()
        self.assertEqual((ch["salt"], ch["iterations"], len(bytes.fromhex(ch["nonce"]))), (cred["salt"], cred["iterations"], 16))
        self.assertNotIn(cred["key"], repr(ch))
        self.assertNotEqual(a.challenge()["nonce"], ch["nonce"])

    def test_wrong_password_and_garbage_proofs_fail(self):
        a, _, _ = mk()
        self.assertFalse(login(a, "wrong234"))
        ch = a.challenge()
        for bad in ("", "zz", "00" * 32, "0" * 63):
            self.assertFalse(a.verify(ch["nonce"], bad))

    def test_replay_of_an_old_proof_fails(self):
        a, _, _ = mk()
        ch = a.challenge()
        p = C.client_proof(PW, ch["salt"], ch["iterations"], ch["nonce"])
        self.assertTrue(a.verify(ch["nonce"], p))
        self.assertFalse(a.verify(ch["nonce"], p))                       # the same nonce twice
        ch2 = a.challenge()                                              # a new connection gets a new nonce: the old proof is useless
        self.assertFalse(a.verify(ch2["nonce"], p))

    def test_unknown_and_expired_nonces_fail(self):
        a, clk, _ = mk()
        self.assertFalse(a.verify("11" * 16, C.client_proof(PW, "07" * 16, C.ITERATIONS, "11" * 16)))
        ch = a.challenge()
        clk.t += C.NONCE_TTL_S + 1
        self.assertFalse(a.verify(ch["nonce"], C.client_proof(PW, ch["salt"], ch["iterations"], ch["nonce"])))

    def test_new_password_invalidates_the_old_one(self):
        cred = [C.make_credential(PW)]
        a = C.Auth(lambda: cred[0], clock=Clock())
        self.assertTrue(login(a))
        cred[0] = C.make_credential("zzzz9999")
        self.assertFalse(login(a))
        self.assertTrue(login(a, "zzzz9999"))

    def test_no_credential_is_an_error_not_a_login(self):
        a = C.Auth(lambda: None, clock=Clock())
        with self.assertRaises(C.NoCredential):
            a.challenge()


class Lockout(unittest.TestCase):
    def test_five_failures_lock_for_sixty_seconds(self):
        a, clk, _ = mk()
        for i in range(4):
            self.assertFalse(login(a, "wrong234"))
            self.assertEqual(a.tries_left(), 4 - i)
        self.assertFalse(login(a, "wrong234"))                           # the fifth
        with self.assertRaises(C.Locked) as c:
            a.challenge()
        self.assertEqual(c.exception.seconds, 60)
        ch = None
        clk.t += 59
        with self.assertRaises(C.Locked) as c:                           # still locked, and the right password does not help
            a.challenge()
        self.assertEqual(c.exception.seconds, 1)
        clk.t += 1
        self.assertTrue(login(a))

    def test_a_proof_sent_while_locked_is_refused_even_if_correct(self):
        a, clk, _ = mk()
        ch = a.challenge()
        good = C.client_proof(PW, ch["salt"], ch["iterations"], ch["nonce"])
        for _ in range(5):
            login(a, "wrong234")
        with self.assertRaises(C.Locked):
            a.verify(ch["nonce"], good)

    def test_success_resets_the_count(self):
        a, _, _ = mk()
        for _ in range(4):
            login(a, "wrong234")
        self.assertTrue(login(a))
        self.assertEqual(a.tries_left(), 5)
        for _ in range(4):
            self.assertFalse(login(a, "wrong234"))
        self.assertEqual(a.tries_left(), 1)

    def test_after_the_lockout_the_count_starts_again(self):
        a, clk, _ = mk()
        for _ in range(5):
            login(a, "wrong234")
        clk.t += 61
        self.assertEqual(a.tries_left(), 5)
        self.assertFalse(login(a, "wrong234"))
        self.assertEqual(a.tries_left(), 4)


if __name__ == "__main__":
    unittest.main()
