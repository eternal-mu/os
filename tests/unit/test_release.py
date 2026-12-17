"""tools/release: channel layout, signing, the forbidden-content gate, publish dry run, and the full device loop
(release tool -> local static server -> a device on the previous image checks, downloads, verifies, stages, switches)."""
import contextlib, io, importlib.machinery, importlib.util, json, os, shutil, subprocess, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(__file__))
from otahelp import DEV, Env, sha  # noqa: E402
from ota import ed25519, manifest as mf, publish  # noqa: E402
from ota.errors import OtaError  # noqa: E402
from ota.testkey import OTHER_SEED, TEST_PUBLIC  # noqa: E402

REPO = os.path.realpath(os.path.join(os.path.dirname(__file__), "..", ".."))
_l = importlib.machinery.SourceFileLoader("release_tool", os.path.join(REPO, "tools", "release"))
tool = importlib.util.module_from_spec(importlib.util.spec_from_loader("release_tool", _l))
_l.exec_module(tool)

SEED = bytes(range(32))
PUB = ed25519.public_key(SEED)


def squash(path, files):
    d = tempfile.mkdtemp()
    for n, data in files.items():
        os.makedirs(os.path.dirname(os.path.join(d, n)), exist_ok=True)
        open(os.path.join(d, n), "wb").write(data)
    subprocess.run(["mksquashfs", d, path, "-noappend", "-quiet", "-no-progress"], check=True, stdout=subprocess.DEVNULL)
    shutil.rmtree(d)


def fat(path, extra=b""):
    """A tiny FAT image (the device boot piece format)."""
    if os.path.exists(path):
        os.remove(path)
    subprocess.run(["mkfs.vfat", "-C", path, "64"], check=True, stdout=subprocess.DEVNULL)
    if extra:
        with open(path, "r+b") as f:
            f.seek(40000); f.write(extra)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="rel-test-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.key = os.path.join(self.tmp, "seed")
        fd = os.open(self.key, os.O_WRONLY | os.O_CREAT, 0o600); os.write(fd, SEED.hex().encode()); os.close(fd)
        self.trust = os.path.join(self.tmp, "trust"); open(self.trust, "w").write("# t\n" + PUB.hex() + "\n")
        self.dist = os.path.join(self.tmp, "dist")
        self.sys = os.path.join(self.tmp, "system.img"); squash(self.sys, {"etc/os-release": b"eternalos 2\n", "usr/bin/x": b"x" * 3000})
        self.boot = os.path.join(self.tmp, "boot.img"); fat(self.boot)

    def build(self, *extra, channel="stable", version="0.2.0", build="20", system=None, boot=None, key=None):
        a = ["build", "--channel", channel, "--version", version, "--build", build, "--out", self.dist, "--key", key or self.key,
             "--system", system or self.sys, "--boot", f"{DEV}={boot or self.boot}:raw:3", "--notes", "Faster HOME.", *extra]
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return tool.main(a)


class BuildTest(Base):
    def test_build_verify_and_latest_json(self):
        self.assertEqual(self.build(), 0)
        m = publish.verify_channel(self.dist, "stable", [PUB], DEV)
        self.assertEqual((m["version"], m["build"], m["notes"], m["boot"][DEV]["rev"]), ("0.2.0", 20, "Faster HOME.", 3))
        lj = json.load(open(os.path.join(self.dist, "channels/stable/latest.json")))
        self.assertEqual((lj["version"], lj["build"], lj["notes"], lj["manifest"], lj["devices"]), ("0.2.0", 20, "Faster HOME.", "manifest.json", [DEV]))
        blobs = os.listdir(os.path.join(self.dist, "channels/stable/blobs"))
        self.assertTrue(all(b.split(".")[0] == sha(open(os.path.join(self.dist, "channels/stable/blobs", b), "rb").read()) for b in blobs))
        self.assertEqual(tool.main(["verify", "--out", self.dist, "--channel", "stable", "--trust", self.trust]), 0)

    def test_changelog_file(self):
        cl = os.path.join(self.tmp, "CHANGES.md"); open(cl, "w").write("- one\n- two\n")
        self.assertEqual(tool.main(["build", "--channel", "beta", "--version", "0.3.0b1", "--build", "21", "--out", self.dist, "--key", self.key,
                                    "--system", self.sys, "--boot", f"{DEV}={self.boot}", "--changelog", cl]), 0)
        self.assertEqual(json.load(open(os.path.join(self.dist, "channels/beta/latest.json")))["notes"], "- one\n- two")

    def test_wrong_key_and_tampering_refused(self):
        self.build()
        with self.assertRaises(OtaError) as c:
            publish.verify_channel(self.dist, "stable", [ed25519.public_key(OTHER_SEED)])
        self.assertEqual(c.exception.code, "bad_signature")
        with self.assertRaises(OtaError):
            publish.verify_channel(self.dist, "stable", [TEST_PUBLIC])
        p = os.path.join(self.dist, "channels/stable/manifest.json")
        open(p, "ab").write(b" ")
        self.assertEqual(tool.main(["verify", "--out", self.dist, "--channel", "stable", "--trust", self.trust]), 1)

    def test_blob_swapped_after_signing_refused(self):
        self.build()
        b = os.path.join(self.dist, "channels/stable/blobs"); f = [x for x in os.listdir(b) if x.endswith(".img")][0]
        open(os.path.join(b, f), "ab").write(b"x")
        with self.assertRaises(OtaError) as c:
            publish.verify_channel(self.dist, "stable", [PUB])
        self.assertEqual(c.exception.code, "blob_mismatch")

    def test_build_must_be_newer(self):
        self.assertEqual(self.build(), 0)
        self.assertEqual(self.build(build="20"), 1)
        self.assertEqual(self.build(build="19"), 1)
        self.assertEqual(self.build(build="19", version="0.1.9", *["--force"]), 0)

    def test_loose_key_permissions_refused(self):
        os.chmod(self.key, 0o644)
        self.assertEqual(self.build(), 1)

    def test_key_inside_repo_refused(self):
        with self.assertRaises(OtaError) as c:
            publish.ensure_key(os.path.join(REPO, "x.seed"), repo=REPO)
        self.assertEqual(c.exception.code, "key_in_repo")

    def test_ensure_key_creates_once_and_never_returns_the_seed(self):
        p = os.path.join(self.tmp, "k", "release.seed")
        pub, created = publish.ensure_key(p)
        self.assertTrue(created); self.assertEqual(oct(os.stat(p).st_mode & 0o777), "0o600")
        pub2, created2 = publish.ensure_key(p)
        self.assertEqual((pub, False), (pub2, created2))
        self.assertEqual(ed25519.public_key(bytes.fromhex(open(p).read().strip())).hex(), pub)

    def test_repo_trust_store_has_a_real_key_and_not_the_test_key(self):
        keys = tool.trust_keys()
        self.assertTrue(keys); self.assertNotIn(TEST_PUBLIC, keys)

    def test_notes_too_long_refused(self):
        self.assertEqual(self.build("--notes", "x" * 5000), 1)


class ForbiddenContentTest(Base):
    def refused(self, system=None, boot=None):
        self.assertEqual(self.build(system=system, boot=boot), 1)
        self.assertFalse(os.path.exists(os.path.join(self.dist, "channels/stable/manifest.json")))

    def test_nintendo_files_in_system_refused(self):
        for name in ("home/kiosk/.local/share/azahar-emu/sysdata/aes_keys.txt", "x/game.cia", "a/b/Example.3ds", "d/boot9.bin",
                     "home/kiosk/.local/share/azahar-emu/nand/x", "u/movable.sed"):
            squash(self.sys, {"etc/os-release": b"x", name: b"secret"})
            self.refused()

    def test_our_key_material_refused(self):
        squash(self.sys, {"etc/release.seed": b"x"}); self.refused()
        raw = os.path.join(self.tmp, "s.bin"); fat(raw, extra=b"-----BEGIN OPENSSH PRIVATE KEY-----\n")
        self.refused(boot=raw)
        fat(raw, extra=SEED.hex().encode()); self.refused(boot=raw)

    def test_nintendo_name_in_fat_boot_piece_refused(self):
        raw = os.path.join(self.tmp, "b2.img"); fat(raw, extra="aes_keys.txt".encode("utf-16-le")); self.refused(boot=raw)

    def test_unknown_system_format_refused(self):
        raw = os.path.join(self.tmp, "x.img"); open(raw, "wb").write(os.urandom(5000)); self.refused(system=raw)

    def test_check_subcommand(self):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(tool.main(["check", self.sys, self.boot]), 0)
            squash(self.sys, {"a/aes_keys.txt": b"k"})
            self.assertEqual(tool.main(["check", self.sys]), 1)

    def test_public_cert_files_are_fine(self):
        squash(self.sys, {"etc/ssl/certs/ca.pem": b"cert", "usr/lib/firmware/wifi.bin": b"fw"})
        self.assertEqual(self.build(), 0)


class PublishTest(Base):
    def test_dry_run_runs_nothing_and_orders_files(self):
        self.build()
        calls = []
        plan = publish.publish(self.dist, "stable", [PUB], "r2:eternalos", runner=calls.append)
        self.assertEqual(calls, [])
        keys = [k for _, k, _ in plan]
        self.assertTrue(keys[0].startswith("channels/stable/blobs/") and "immutable" in plan[0][2])
        self.assertEqual(keys[-3:], ["channels/stable/manifest.json.sig", "channels/stable/manifest.json", "channels/stable/latest.json"])

    def test_execute_uploads_in_plan_order_and_dry_run_cli_uploads_nothing(self):
        self.build()
        calls = []
        plan = publish.publish(self.dist, "stable", [PUB], "r2:eternalos", execute=True, runner=calls.append)
        self.assertEqual(len(calls), len(plan)); self.assertTrue(all(c[0] == "rclone" for c in calls))
        self.assertTrue(calls[-1][-1].endswith("channels/stable/latest.json"))
        bin_ = os.path.join(self.tmp, "bin"); os.makedirs(bin_)
        spy = os.path.join(self.tmp, "spied"); open(os.path.join(bin_, "rclone"), "w").write(f"#!/bin/sh\necho x >> {spy}\n")
        os.chmod(os.path.join(bin_, "rclone"), 0o755)
        old = os.environ["PATH"]; os.environ["PATH"] = bin_ + ":" + old
        try:
            self.assertEqual(tool.main(["publish", "--out", self.dist, "--channel", "stable", "--trust", self.trust, "--remote", "r2:x"]), 0)
        finally:
            os.environ["PATH"] = old
        self.assertFalse(os.path.exists(spy))

    def test_publish_refuses_test_key_build_and_foreign_key(self):
        self.build("--test-key")
        with self.assertRaises(OtaError):
            publish.publish(self.dist, "stable", [PUB], "r2:eternalos", execute=True, runner=lambda a: self.fail("uploaded"))
        self.assertEqual(tool.main(["publish", "--out", self.dist, "--channel", "stable", "--trust", self.trust, "--remote", "r2:x", "--publish"]), 1)


class DeviceLoopTest(Base):
    """Release tool output served by the local range server; a device on the previous image updates from it."""

    def setUp(self):
        super().setUp()
        self.env = Env(keys=(PUB,)); self.addCleanup(self.env.close)

    def release_and_serve(self, channel="stable", **kw):
        self.assertEqual(self.build(channel=channel, **kw), 0)
        self.env.host = os.path.join(self.dist, "channels")
        self.env.serve()
        return self.env.boot()

    def test_check_download_verify_stage_switch_confirm(self):
        e = self.release_and_serve()
        info = e.check()
        self.assertEqual((info["available"], info["version"], info["notes"]), (True, "0.2.0", "Faster HOME."))
        r = e.apply()
        self.assertEqual((r["reboot_required"], r["slot"]), (True, "b"))
        self.assertEqual(self.env.slot_bytes("system", "b", os.path.getsize(self.sys)), open(self.sys, "rb").read())
        self.assertEqual(self.env.bc.reboot(), "b")
        e = self.env.boot(); e.mark_good()
        s = e.status()
        self.assertEqual((s["version"], s["slot"], s["state"]), ("0.2.0", "b", "idle"))

    def test_beta_channel_is_separate(self):
        e = self.release_and_serve(channel="beta", version="0.3.0b1", build="25")
        i = e.check()  # stable has nothing published: no update right now, no error (docs/ota.md "Hosting")
        self.assertFalse(i["available"]); self.assertNotIn("unreachable", i)
        e.set_channel("beta")
        self.assertEqual((e.check()["available"], e.check()["version"]), (True, "0.3.0b1"))

    def test_wrong_key_release_refused_by_device(self):
        other = os.path.join(self.tmp, "other"); fd = os.open(other, os.O_WRONLY | os.O_CREAT, 0o600); os.write(fd, OTHER_SEED.hex().encode()); os.close(fd)
        self.assertEqual(self.build(key=other), 0)
        self.env.host = os.path.join(self.dist, "channels"); self.env.serve(); e = self.env.boot()
        with self.assertRaises(OtaError) as c:
            e.check()
        self.assertEqual(c.exception.code, "bad_signature")

    def test_tampered_manifest_refused_by_device(self):
        e = self.release_and_serve()
        p = os.path.join(self.dist, "channels/stable/manifest.json")
        m = json.load(open(p)); m["build"] = 99; open(p, "w").write(json.dumps(m))
        with self.assertRaises(OtaError) as c:
            e.check()
        self.assertEqual(c.exception.code, "bad_signature")

    def test_tampered_blob_never_switches(self):
        e = self.release_and_serve()
        b = os.path.join(self.dist, "channels/stable/blobs"); f = [x for x in os.listdir(b) if x.endswith(".img")][0]
        data = bytearray(open(os.path.join(b, f), "rb").read()); data[100] ^= 1; open(os.path.join(b, f), "wb").write(data)
        e.check()
        with self.assertRaises(OtaError):
            e.apply()
        self.assertEqual(self.env.bc.active(), "a")


if __name__ == "__main__":
    unittest.main()
