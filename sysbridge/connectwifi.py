"""STUB (red phase)."""
ALPHABET = ""
PW_LEN = 8
ITERATIONS = 50000
MAX_FAILS = 5
LOCKOUT_S = 60
NONCE_TTL_S = 30


class Locked(Exception):
    def __init__(self, seconds=0):
        super().__init__("locked")
        self.seconds = seconds


class NoCredential(Exception):
    pass


def new_password(): return ""
def normalize(pw): return pw
def derive_key(password, salt, iterations): return b""
def make_credential(password, salt=None): return {}
def proof(key, nonce): return b""
def client_proof(password, salt_hex, iterations, nonce_hex): return ""


class Auth:
    def __init__(self, load, clock=None, rand=None, max_fails=MAX_FAILS, lockout_s=LOCKOUT_S, ttl_s=NONCE_TTL_S):
        pass

    def challenge(self): return None
    def verify(self, nonce_hex, proof_hex): return None
    def tries_left(self): return None


class Connect:
    def __init__(self, store, profile=None, state_dir=None, run_dir="/run/eternalos-connect", runner=None, addr=None, avahi=None, hostname=None):
        pass
    def enabled(self): return None
    def status(self): return None
    def password(self): return None
    def rotate(self): return None
    def reconcile(self, force=False): return None
    def loop(self, every=5): return None


def wifi_iface(profile): return None
def avahi_running(run="/run/avahi-daemon/pid"): return None
def choose_name(profile, avahi, hostname): return None
