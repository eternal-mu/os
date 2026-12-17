"""Music library: put checks, the sync plan, delete safety, music.status, the DSi SD config. Files are synthetic (an MP4 'ftyp' box, an
ID3 tag, zeros): never real music."""
import json
import os
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from music import sync as S  # noqa: E402
from music.check import MUSIC_CHECKS, PER_FOLDER  # noqa: E402
from usbbridge.files import FileService  # noqa: E402
from usbbridge.service import Bridge  # noqa: E402
from usbbridge.usbd import MusicSync  # noqa: E402
from usbbridge.wire import CMD, ERR, ProtocolError, crc32, decode, encode  # noqa: E402

M4A = struct.pack(">I", 24) + b"ftypM4A " + b"\0" * 12 + b"fake aac"
MP3 = b"ID3\x03\0\0\0\0\0\0" + b"\0" * 20


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        r = os.path.realpath(self.tmp.name)
        self.lib, self.az, self.dsi, self.state = (os.path.join(r, n) for n in ("music", "azahar", "dsi-sd", "state"))
        os.makedirs(self.lib)
        self.busy = False
        self.logs = []
        self.m = S.Music(self.lib, self.state, self.az, self.dsi, lambda: self.busy, self.logs.append)
        self.t3, self.td = self.m.targets["3ds"], self.m.targets["dsi"]

    def tearDown(self):
        self.tmp.cleanup()

    def add(self, rel, data=M4A):
        p = os.path.join(self.lib, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(data)

    def rm(self, rel):
        os.unlink(os.path.join(self.lib, rel))

    def has(self, base, rel):
        return os.path.isfile(os.path.join(base, rel))


class Checks(unittest.TestCase):
    def put(self, name, data):
        with tempfile.TemporaryDirectory() as d:
            svc = FileService({"music": {"path": d}}, checks=MUSIC_CHECKS)
            try:
                h, _ = svc.put_begin("music", name, len(data), crc32(data))
                svc.put_chunk(h, 0, data)
                svc.put_end(h)
                return None
            except ProtocolError as e:
                self.assertEqual(e.code, ERR["GAME_REFUSED"])
                self.assertEqual([n for n in os.listdir(d) if n.endswith(".part")], [])
                return json.loads(e.message)["reason"]

    def test_accepts_each_type(self):
        for n, d in (("a.m4a", M4A), ("a.mp4", M4A), ("a.3gp", M4A), ("A.M4A", M4A), ("a.mp3", MP3), ("b.mp3", b"\xff\xfb\x90\x00" + b"\0" * 8),
                     ("x/y/z.m4a", M4A)):
            self.assertIsNone(self.put(n, d), n)

    def test_refuses_with_a_reason(self):
        self.assertEqual(self.put("a.flac", M4A), "unknown_format")
        self.assertEqual(self.put("a.aac", M4A), "unknown_format")
        self.assertEqual(self.put("noext", M4A), "unknown_format")
        self.assertEqual(self.put("a.m4a", b"not audio at all"), "mismatch")
        self.assertEqual(self.put("a.mp3", b"RIFFxxxxWAVE"), "mismatch")
        self.assertEqual(self.put("a.m4a", b"tiny"), "mismatch")
        self.assertEqual(self.put(".hidden.m4a", M4A), "bad_name")
        self.assertEqual(self.put("a/b/c/d/e/f/g.m4a", M4A), "too_deep")

    def test_no_space(self):
        with tempfile.TemporaryDirectory() as d:
            svc = FileService({"music": {"path": d}}, checks=MUSIC_CHECKS, free_fn=lambda p: (10, 10))
            with self.assertRaises(ProtocolError) as c:
                h, _ = svc.put_begin("music", "a.m4a", 1000, 0)
                svc.put_chunk(h, 0, M4A * 50)
            self.assertEqual(json.loads(c.exception.message)["reason"], "no_space")


class Plan(unittest.TestCase):
    def test_dsi_skips_mp3_with_reason(self):
        f = {"a.m4a": (1, 1), "b.mp3": (1, 1), "c/d.mp3": (1, 1)}
        w3, s3 = S.plan(f, "3ds")
        wd, sd = S.plan(f, "dsi")
        self.assertEqual((sorted(w3), s3), (["a.m4a", "b.mp3", "c/d.mp3"], []))
        self.assertEqual(sorted(wd), ["a.m4a"])
        self.assertEqual(sd, [{"path": "b.mp3", "reason": "mp3_not_supported"}, {"path": "c/d.mp3", "reason": "mp3_not_supported"}])

    def test_folder_limit(self):
        f = {"d/%03d.m4a" % i: (1, 1) for i in range(PER_FOLDER + 2)}
        w, s = S.plan(f, "3ds")
        self.assertEqual((len(w), [x["reason"] for x in s]), (PER_FOLDER, ["folder_limit"] * 2))
        self.assertIn("d/000.m4a", w)

    def test_diff(self):
        want = {"a": (1, 1), "b": (2, 2)}
        self.assertEqual(S.diff(want, {"a": [1, 1], "c": [3, 3]}), (["b"], ["c"]))


class Sync(Base):
    def test_copy_both_and_mp3_only_to_3ds(self):
        self.add("Album/one.m4a"); self.add("two.mp3", MP3)
        r = self.m.sync()
        self.assertEqual((r["3ds"]["visible"], r["dsi"]["visible"]), (2, 1))
        self.assertTrue(self.has(self.t3, "Album/one.m4a") and self.has(self.t3, "two.mp3"))
        self.assertTrue(self.has(self.td, "Album/one.m4a") and not self.has(self.td, "two.mp3"))
        self.assertIn(os.path.join("Music", "EternalOS"), self.t3)

    def test_idempotent_and_updates_changed_file(self):
        self.add("a.m4a"); self.m.sync()
        st = os.stat(os.path.join(self.t3, "a.m4a")).st_ino
        self.m.sync()
        self.assertEqual(os.stat(os.path.join(self.t3, "a.m4a")).st_ino, st)
        self.add("a.m4a", M4A + b"more"); self.m.sync()
        with open(os.path.join(self.t3, "a.m4a"), "rb") as f:
            self.assertEqual(f.read(), M4A + b"more")

    # ---- delete safety (written first) ----
    def test_empty_library_and_missing_library(self):
        r = self.m.sync()
        self.assertEqual(r["3ds"]["visible"], 0)
        os.rmdir(self.lib)
        self.assertEqual(self.m.sync()["3ds"]["visible"], 0)
        self.assertEqual(self.m.status()["tracks"], 0)

    def test_delete_removes_the_copy_and_empty_dirs_only(self):
        self.add("A/x.m4a"); self.add("A/y.m4a"); self.m.sync()
        self.rm("A/x.m4a"); self.m.sync()
        self.assertFalse(self.has(self.t3, "A/x.m4a")); self.assertTrue(self.has(self.t3, "A/y.m4a"))
        self.rm("A/y.m4a"); self.m.sync()
        self.assertFalse(os.path.exists(os.path.join(self.t3, "A")))
        self.assertTrue(os.path.isdir(self.t3))

    def test_missing_target_dir_when_deleting(self):
        self.add("a.m4a"); self.m.sync()
        import shutil
        shutil.rmtree(self.az); shutil.rmtree(self.dsi)
        self.rm("a.m4a")
        r = self.m.sync()
        self.assertEqual(r["3ds"]["visible"], 0)

    def test_user_files_in_the_target_are_never_touched(self):
        os.makedirs(os.path.join(self.t3, "A")); os.makedirs(os.path.join(self.dsi, "Music"))
        for p in (os.path.join(self.t3, "mine.m4a"), os.path.join(self.t3, "A", "notes.txt"), os.path.join(self.dsi, "Music", "keep.m4a"),
                  os.path.join(self.dsi, "DCIM.txt")):
            with open(p, "wb") as f:
                f.write(b"user")
        self.add("A/x.m4a"); self.m.sync(); self.rm("A/x.m4a"); self.m.sync()
        self.assertEqual(open(os.path.join(self.t3, "mine.m4a"), "rb").read(), b"user")
        self.assertTrue(os.path.exists(os.path.join(self.t3, "A", "notes.txt")))      # A kept: not empty
        self.assertTrue(os.path.exists(os.path.join(self.dsi, "Music", "keep.m4a")))
        self.assertTrue(os.path.exists(os.path.join(self.dsi, "DCIM.txt")))

    def test_a_user_file_with_the_same_name_is_not_overwritten(self):
        os.makedirs(self.t3)
        with open(os.path.join(self.t3, "a.m4a"), "wb") as f:
            f.write(b"user")
        self.add("a.m4a"); self.m.sync(); self.rm("a.m4a"); self.m.sync()
        self.assertEqual(open(os.path.join(self.t3, "a.m4a"), "rb").read(), b"user")

    def test_poisoned_manifest_cannot_delete_outside(self):
        victim = os.path.join(self.tmp.name, "victim.txt")
        open(victim, "w").write("x")
        os.makedirs(self.state)
        json.dump({"files": {"../../../victim.txt": [1, 1], "/etc/passwd": [1, 1]}}, open(os.path.join(self.state, "music-3ds.json"), "w"))
        self.m.sync()
        self.assertTrue(os.path.exists(victim))

    def test_symlinks_in_the_library_are_ignored(self):
        os.symlink("/etc/hostname", os.path.join(self.lib, "link.m4a"))
        self.m.sync()
        self.assertFalse(os.path.lexists(os.path.join(self.t3, "link.m4a")))

    def test_dsi_is_not_written_while_melonds_runs(self):
        self.add("a.m4a"); self.busy = True
        r = self.m.sync()
        self.assertTrue(r["dsi"]["pending"]); self.assertTrue(self.has(self.t3, "a.m4a"))
        self.assertFalse(os.path.exists(self.td))
        self.assertTrue(self.m.status()["per_app"]["dsi"]["pending"])
        self.busy = False; self.m.sync()
        self.assertTrue(self.has(self.td, "a.m4a")); self.assertFalse(self.m.status()["per_app"]["dsi"]["pending"])

    def test_dsi_deletes_wait_for_melonds_too(self):
        self.add("a.m4a"); self.m.sync(); self.rm("a.m4a"); self.busy = True; self.m.sync()
        self.assertTrue(self.has(self.td, "a.m4a")); self.assertFalse(self.has(self.t3, "a.m4a"))


class Status(Base):
    def test_shape(self):
        self.add("a.m4a"); self.add("b.mp3", MP3); self.m.sync()
        s = self.m.status()
        self.assertEqual(set(s), {"tracks", "bytes", "free_bytes", "per_app"})
        self.assertEqual((s["tracks"], s["bytes"]), (2, len(M4A) + len(MP3)))
        self.assertGreater(s["free_bytes"], 0)
        self.assertEqual(s["per_app"]["3ds"]["visible"], 2)
        self.assertEqual(s["per_app"]["dsi"]["visible"], 1)
        self.assertEqual(s["per_app"]["dsi"]["skipped"], [{"path": "b.mp3", "reason": "mp3_not_supported"}])

    def test_bridge_command(self):
        svc = FileService({"music": {"path": self.lib}}, checks=MUSIC_CHECKS)
        b = Bridge(svc, lambda: {}, music=self.m)
        self.add("a.m4a"); self.m.sync()
        cmd, _, payload = decode(b.process(encode(CMD["MUSIC"], 1, b'{"cmd":"music.status"}')))
        self.assertEqual(cmd, CMD["MUSIC"] | 0x80)
        self.assertEqual(json.loads(payload)["tracks"], 1)
        r = b.process(encode(CMD["MUSIC"], 3, b'{"cmd":"x"}'))
        self.assertEqual(struct.unpack_from("<I", r, 16)[0], ERR["BAD_REQUEST"])
        r = Bridge(svc, lambda: {}).process(encode(CMD["MUSIC"], 4, b'{"cmd":"music.status"}'))
        self.assertEqual(struct.unpack_from("<I", r, 16)[0], ERR["UNSUPPORTED"])


class Hook(Base):
    def test_music_put_triggers_one_coalesced_sync(self):
        import threading, time
        calls, gate = [], threading.Event()

        class Fake:
            def sync(s):
                calls.append(1); gate.wait(2); return {}
        h = MusicSync(Fake(), lambda m: None)
        h("games", "x", "put"); self.assertEqual(calls, [])       # other roots are ignored
        h("music", "a.m4a", "put"); time.sleep(0.1)
        for _ in range(5):
            h("music", "b.m4a", "put")
        gate.set()
        for _ in range(1200):
            if not h.running:
                break
            time.sleep(0.05)
        self.assertEqual(len(calls), 2)


class ConnectEndToEnd(Base):
    """A generated 440 Hz tone (ffmpeg, if the host has it) goes through the real put path: refused types leave nothing, an AAC file lands in
    the library, the hook syncs it into the Azahar sdmc folder and the DSi SD folder, and a delete removes both copies."""
    def tone(self, ext, codec):
        import shutil, subprocess
        if not shutil.which("ffmpeg"):
            self.skipTest("no ffmpeg on this host")
        p = os.path.join(self.tmp.name, "tone." + ext)
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=1", "-c:a", codec, p], check=True)
        return open(p, "rb").read()

    def test_m4a_and_mp3(self):
        import time
        hook = MusicSync(self.m, lambda m: None)
        svc = FileService({"music": {"path": self.lib}}, checks=MUSIC_CHECKS, on_change=hook)

        def put(name, data):
            h, _ = svc.put_begin("music", name, len(data), crc32(data))
            svc.put_chunk(h, 0, data); svc.put_end(h)
            for _ in range(1200):
                if not (hook.running or hook.dirty):
                    return
                time.sleep(0.05)
        put("Tones/a.m4a", self.tone("m4a", "aac"))
        self.assertTrue(self.has(self.t3, "Tones/a.m4a") and self.has(self.td, "Tones/a.m4a"))
        mp3 = self.tone("mp3", "libmp3lame")
        put("b.mp3", mp3)
        self.assertTrue(self.has(self.t3, "b.mp3") and not self.has(self.td, "b.mp3"))
        s = self.m.status()
        self.assertEqual((s["tracks"], s["per_app"]["3ds"]["visible"], s["per_app"]["dsi"]["visible"]), (2, 2, 1))
        svc.delete("music", "Tones/a.m4a")
        for _ in range(1200):
            if not (hook.running or hook.dirty):
                break
            time.sleep(0.05)
        self.assertFalse(self.has(self.t3, "Tones/a.m4a") or self.has(self.td, "Tones/a.m4a"))


class DsiConfig(unittest.TestCase):
    def test_dsi_sd_folder_sync_is_configured(self):
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "modes", "common"))
        import modelib as ml
        with open(os.path.join(os.path.dirname(__file__), "..", "..", "modes", "modes.json")) as f:
            modes = json.load(f)
        text, _ = ml.build_config("dsi", modes, {}, storage="/storage")
        self.assertIn("FolderSync", text); self.assertIn("/storage/eternalos/dsi-sd", text)
        ds, _ = ml.build_config("ds", modes, {}, storage="/storage")
        self.assertNotIn("dsi-sd", ds)


if __name__ == "__main__":
    unittest.main()
