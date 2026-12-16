"""Shared fixture for the OTA tests: a release server, fake images, a fake bootloader, an engine."""
import hashlib, io, json, os, shutil, sys, tarfile, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
from ota import release  # noqa: E402
from ota.bootctl import FakeBootControl  # noqa: E402
from ota.engine import Config, Engine  # noqa: E402
from ota.testkey import TEST_PUBLIC, TEST_SEED  # noqa: E402

DEV = "rpduo"
SLOT = 1 << 20


def blob(tag, n):
    out, i = bytearray(), 0
    while len(out) < n:
        out += hashlib.sha256(f"{tag}{i}".encode()).digest(); i += 1
    return bytes(out[:n])


def sha(b):
    return hashlib.sha256(b).hexdigest()


class Env:
    """One device + one release host. publish() adds a release; boot() 'reboots' and returns a fresh engine (a new process)."""

    def __init__(self, sys_size=400_000, boot_size=30_000, keys=(TEST_PUBLIC,)):
        self.tmp = tempfile.mkdtemp(prefix="ota-test-")
        self.host, self.imgs = os.path.join(self.tmp, "host"), os.path.join(self.tmp, "imgs")
        os.makedirs(self.imgs); os.makedirs(self.host)
        self.data = os.path.join(self.tmp, "data")  # stands in for the data partition: updates must not touch it
        os.makedirs(os.path.join(self.data, "private"))
        self.user_file = os.path.join(self.data, "private", "user.bin")
        open(self.user_file, "wb").write(blob("user", 5000))
        self.store = os.path.join(self.data, "settings.json")
        json.dump({"schema": 1, "values": {"audio.volume": 33}}, open(self.store, "w"))
        self.sys_size, self.boot_size, self.keys = sys_size, boot_size, keys
        self.bc = FakeBootControl(os.path.join(self.tmp, "disk"), slot_size=SLOT)
        self.v1 = {"system": blob("sys1", sys_size), "boot": blob("boot1", boot_size)}
        for s in "ab":  # the factory image: slot a holds v1, slot b is empty
            pass
        open(self.bc.target("system", "a"), "r+b").write(self.v1["system"])
        open(self.bc.target("boot", "a"), "r+b").write(self.v1["boot"])
        self.release = {"version": "0.1.0", "build": 10, "system_sha256": sha(self.v1["system"]), "boot_sha256": sha(self.v1["boot"]), "boot_rev": 1}
        self.srv = None
        self.fetcher = None
        self.engine = None

    def publish(self, version, build, system=None, boot=None, channel="stable", seed=TEST_SEED, boots_extra=None, **kw):
        system = system if system is not None else blob(f"sys{build}", self.sys_size)
        boot = boot if boot is not None else self.v1["boot"]
        sp, bp = os.path.join(self.imgs, f"s{build}"), os.path.join(self.imgs, f"b{build}")
        open(sp, "wb").write(system); open(bp, "wb").write(boot)
        boots = {DEV: (bp, kw.pop("kind", "raw"), kw.pop("rev", 1))}
        boots.update(boots_extra or {})
        m = release.build_release(self.host, channel, version, build, sp, boots, seed, notes=kw.pop("notes", f"notes {version}"), **kw)
        return system, boot, m

    def serve(self, **kw):
        if self.srv:
            self.srv.shutdown()
        self.srv, self.url = release.serve(self.host, **kw)
        return self.srv

    def cfg(self, **kw):
        kw.setdefault("manifest_urls", {c: f"{self.url}{c}/manifest.json" for c in ("stable", "beta")})
        kw.setdefault("allow_http", True)  # the local test server is plain http
        return Config(os.path.join(self.tmp, "state"), list(self.keys), DEV, dict(self.release), kw.pop("manifest_urls"), self.store, 1, **kw)

    def boot(self, wrap=None, cfg_kw=None):
        """A fresh engine, as after a reboot."""
        from ota.transfer import HttpFetcher
        f = HttpFetcher(allow_http=True)
        self.engine = Engine(self.cfg(**(cfg_kw or {})), self.bc, wrap(f) if wrap else f)
        return self.engine

    def close_srv(self):
        if self.srv:
            self.srv.shutdown(); self.srv.server_close(); self.srv = None

    def slot_bytes(self, kind, slot, n):
        return open(self.bc.target(kind, slot), "rb").read(n)

    def slot_hash(self, kind, slot):
        return sha(open(self.bc.target(kind, slot), "rb").read())

    def close(self):
        if self.srv:
            self.srv.shutdown(); self.srv.server_close()
        shutil.rmtree(self.tmp, ignore_errors=True)


def tar_of(files):
    bio = io.BytesIO()
    with tarfile.open(fileobj=bio, mode="w") as t:
        for name, data in files.items():
            ti = tarfile.TarInfo(name); ti.size = len(data)
            t.addfile(ti, io.BytesIO(data))
    return bio.getvalue()
