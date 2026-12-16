"""STUB (red phase)."""


class Session:
    def __init__(self, bridge, auth, lock, registry=None):
        pass
    def process(self, msg): return None
    def retire(self): return None


class Registry:
    def take(self, session): return None


class Context:
    def __init__(self, bridge, auth, lock, webroot, registry=None, idle_s=30, max_idle=3, hosts_fn=None):
        pass


def serve_connection(sock, ctx, peer=("", 0)): return None


class Listener:
    def __init__(self, ctx, enabled_fn, addr_fn, port=0, bind=None):
        pass
    def reconcile(self): return None
    def close(self): return None


def main(argv=None): return None
