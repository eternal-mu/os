"""File service of the USB bridge: root scoping, path refusal, resumable put, and the destructive paths (delete,
overwrite). Written before usbbridge/files.py (TDD)."""
import errno
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from usbbridge.files import FileService  # noqa: E402
from usbbridge.wire import ERR, ProtocolError, crc32  # noqa: E402


MAX_OPEN_UPLOADS_PLUS = 6


def rd(p):
    with open(p, "rb") as f:
        return f.read()


def code(fn, *a, **kw):
    try:
        fn(*a, **kw)
    except ProtocolError as e:
        return e.code
    return None


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.t = os.path.realpath(self.tmp.name)
        self.games, self.saves, self.outside = (os.path.join(self.t, n) for n in ("games", "saves", "outside"))
        for d in (self.games, self.saves, self.outside):
            os.mkdir(d)
        self.svc = FileService({"games": {"path": self.games}, "saves": {"path": self.saves},
                                "reports": {"path": os.path.join(self.t, "reports"), "readonly": True}})
        os.mkdir(os.path.join(self.t, "reports"))

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, root, rel, data=b"x"):
        p = os.path.join(root, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(data)
        return p

    def put(self, root, path, data, overwrite=False, chunk=1000):
        h, committed = self.svc.put_begin(root, path, len(data), crc32(data), overwrite)
        for o in range(committed, len(data), chunk):
            self.svc.put_chunk(h, o, data[o:o + chunk])
        return self.svc.put_end(h)


class DeletePaths(Base):
    def test_delete_removes_one_file_only(self):
        a = self.write(self.games, "a.bin"); b = self.write(self.games, "b.bin")
        self.svc.delete("games", "a.bin")
        self.assertFalse(os.path.exists(a)); self.assertTrue(os.path.exists(b))

    def test_delete_refuses_dotdot_absolute_and_empty(self):
        victim = self.write(self.outside, "victim.bin")
        for bad in ("../outside/victim.bin", "/etc/passwd", self.outside + "/victim.bin", "", ".", "a/../../outside/victim.bin",
                    "a//b", "a/", "./a", "a\\b", "a\0b"):
            self.assertEqual(code(self.svc.delete, "games", bad), ERR["BAD_PATH"], repr(bad))
        self.assertTrue(os.path.exists(victim))

    def test_delete_refuses_directory(self):
        d = os.path.join(self.games, "sub"); os.mkdir(d); self.write(d, "keep.bin")
        self.assertEqual(code(self.svc.delete, "games", "sub"), ERR["IS_DIR"])
        self.assertTrue(os.path.exists(os.path.join(d, "keep.bin")))

    def test_delete_refuses_symlink_file_and_leaves_target(self):
        victim = self.write(self.outside, "victim.bin")
        os.symlink(victim, os.path.join(self.games, "link.bin"))
        self.assertEqual(code(self.svc.delete, "games", "link.bin"), ERR["BAD_PATH"])
        self.assertTrue(os.path.exists(victim)); self.assertTrue(os.path.islink(os.path.join(self.games, "link.bin")))

    def test_delete_refuses_path_through_symlinked_directory(self):
        victim = self.write(self.outside, "victim.bin")
        os.symlink(self.outside, os.path.join(self.games, "escape"))
        self.assertEqual(code(self.svc.delete, "games", "escape/victim.bin"), ERR["BAD_PATH"])
        self.assertTrue(os.path.exists(victim))

    def test_delete_unknown_root_missing_file_and_readonly_root(self):
        self.assertEqual(code(self.svc.delete, "etc", "passwd"), ERR["BAD_ROOT"])
        self.assertEqual(code(self.svc.delete, "games", "nope.bin"), ERR["NOT_FOUND"])
        r = self.write(os.path.join(self.t, "reports"), "r.txt")
        self.assertEqual(code(self.svc.delete, "reports", "r.txt"), ERR["READONLY"])
        self.assertTrue(os.path.exists(r))

    def test_delete_with_empty_or_junk_input_deletes_nothing(self):
        self.write(self.games, "a.bin")
        for args in (("", ""), (None, None), ("games", None), ("games", 5)):
            self.assertIsNotNone(code(self.svc.delete, *args), args)
        self.assertEqual(os.listdir(self.games), ["a.bin"])

    def test_delete_of_part_file_is_allowed(self):
        self.write(self.games, "x.bin.part")
        self.svc.delete("games", "x.bin.part")
        self.assertEqual(os.listdir(self.games), [])


class PutPaths(Base):
    def test_partial_write_then_full_card_can_retry_without_publishing(self):
        path = "User data é.bin"
        original = self.write(self.saves, path, b"original")
        data = b"replacement"
        h, _ = self.svc.put_begin("saves", path, len(data), crc32(data), overwrite=True)
        write = os.pwrite

        def fill_card(fd, chunk, offset):
            if offset == 0:
                return write(fd, chunk[:3], offset)
            raise OSError(errno.ENOSPC, "disk full")

        with patch("usbbridge.files.os.pwrite", side_effect=fill_card):
            self.assertEqual(code(self.svc.put_chunk, h, 0, data), ERR["NO_SPACE"])

        self.assertEqual(rd(original), b"original")
        self.assertEqual(code(self.svc.put_end, h), ERR["BAD_STATE"])
        self.assertEqual(self.svc.put_chunk(h, 0, data), len(data))
        self.svc.put_end(h)
        self.assertEqual(rd(original), data)

    def test_user_part_file_is_preserved_during_restart_resume_and_refusal(self):
        original = self.write(self.saves, "g.sav.part", b"user file")
        data = b"replacement"
        h, committed = self.svc.put_begin("saves", "g.sav", len(data), crc32(data), resume=True)
        self.assertEqual(committed, 0)
        self.svc.put_chunk(h, 0, data[:3])
        self.svc.abandon_all()
        self.assertEqual([e["name"] for e in self.svc.list("saves")["entries"]], ["g.sav.part"])
        h, committed = self.svc.put_begin("saves", "g.sav", len(data), 0, resume=True)
        self.assertEqual(committed, 3)
        self.svc.put_chunk(h, committed, data[committed:])
        self.assertEqual(code(self.svc.put_end, h), ERR["VERIFY"])
        self.assertEqual(rd(original), b"user file")
        self.assertEqual(os.listdir(self.saves), ["g.sav.part"])

    def test_a_replaced_staging_file_is_never_resumed_or_deleted(self):
        data = b"abcdef"
        h, _ = self.svc.put_begin("saves", "g.sav", len(data), crc32(data))
        self.svc.put_chunk(h, 0, data[:3])
        self.svc.abandon_all()
        name, = os.listdir(self.saves)
        staged = os.path.join(self.saves, name)
        os.rename(staged, staged + ".moved")
        self.write(self.saves, name, b"user")
        h, committed = self.svc.put_begin("saves", "g.sav", len(data), crc32(data), resume=True)
        self.assertEqual(committed, 0)
        self.svc.put_chunk(h, 0, data)
        self.svc.put_end(h)
        self.assertEqual(rd(staged), b"user")
        self.assertEqual(rd(staged + ".moved"), data[:3])

    def test_refusal_does_not_unlink_a_replaced_staging_file(self):
        h, _ = self.svc.put_begin("saves", "g.sav", 3, 0)
        self.svc.put_chunk(h, 0, b"bad")
        name, = os.listdir(self.saves)
        staged = os.path.join(self.saves, name)
        os.rename(staged, staged + ".moved")
        self.write(self.saves, name, b"user")
        self.assertEqual(code(self.svc.put_end, h), ERR["VERIFY"])
        self.assertEqual(rd(staged), b"user")

    def test_put_roundtrip_creates_parents_and_renames_from_part(self):
        data = os.urandom(5000)
        h, c = self.svc.put_begin("saves", "a/b/s.sav", len(data), crc32(data), False)
        self.assertEqual(c, 0)
        staged, = os.listdir(os.path.join(self.saves, "a/b"))
        self.assertTrue(staged.startswith(".eternalos-upload-"))
        self.assertFalse(os.path.exists(os.path.join(self.saves, "a/b/s.sav")))
        for o in range(0, len(data), 1000):
            self.svc.put_chunk(h, o, data[o:o + 1000])
        self.svc.put_end(h)
        self.assertEqual(rd(os.path.join(self.saves, "a/b/s.sav")), data)
        self.assertEqual(os.listdir(os.path.join(self.saves, "a/b")), ["s.sav"])

    def test_put_never_overwrites_without_flag_and_leaves_original(self):
        p = self.write(self.games, "g.bin", b"original")
        self.assertEqual(code(self.svc.put_begin, "games", "g.bin", 3, crc32(b"new"), False), ERR["EXISTS"])
        self.assertEqual(rd(p), b"original")
        self.assertEqual(os.listdir(self.games), ["g.bin"])

    def test_put_overwrite_flag_replaces_only_on_completion(self):
        p = self.write(self.games, "g.bin", b"original")
        h, _ = self.svc.put_begin("games", "g.bin", 3, crc32(b"new"), True)
        self.assertEqual(rd(p), b"original")  # still intact while the upload is in flight
        self.svc.put_chunk(h, 0, b"new"); self.svc.put_end(h)
        self.assertEqual(rd(p), b"new")

    def test_put_exists_check_repeats_at_end(self):
        data = b"abc"; h, _ = self.svc.put_begin("games", "g.bin", 3, crc32(data), False)
        self.svc.put_chunk(h, 0, data)
        p = self.write(self.games, "g.bin", b"appeared meanwhile")
        self.assertEqual(code(self.svc.put_end, h), ERR["EXISTS"])
        self.assertEqual(rd(p), b"appeared meanwhile")

    def test_put_wrong_crc_discards_part_and_does_not_publish(self):
        h, _ = self.svc.put_begin("games", "g.bin", 3, 0x12345678, False)
        self.svc.put_chunk(h, 0, b"abc")
        self.assertEqual(code(self.svc.put_end, h), ERR["VERIFY"])
        self.assertEqual(os.listdir(self.games), [])

    def test_put_end_before_all_bytes_refused_keeps_part(self):
        data = b"abcdef"; h, _ = self.svc.put_begin("games", "g.bin", 6, crc32(data), False)
        self.svc.put_chunk(h, 0, b"abc")
        self.assertEqual(code(self.svc.put_end, h), ERR["BAD_STATE"])
        staged, = os.listdir(self.games)
        self.assertTrue(staged.startswith(".eternalos-upload-"))
        self.assertEqual(rd(os.path.join(self.games, staged)), b"abc")

    def test_put_refuses_bad_paths_and_creates_nothing(self):
        for bad in ("../x", "/abs", "a/../../x", "", "a//b", "x\0"):
            self.assertEqual(code(self.svc.put_begin, "games", bad, 1, 0, False), ERR["BAD_PATH"], repr(bad))
        os.symlink(self.outside, os.path.join(self.games, "escape"))
        self.assertEqual(code(self.svc.put_begin, "games", "escape/new.bin", 1, 0, False), ERR["BAD_PATH"])
        self.assertEqual(os.listdir(self.outside), [])

    def test_put_into_readonly_root_refused(self):
        self.assertEqual(code(self.svc.put_begin, "reports", "r.txt", 1, 0, False), ERR["READONLY"])
        self.assertEqual(os.listdir(os.path.join(self.t, "reports")), [])

    def test_put_leaves_a_legacy_part_symlink_untouched(self):
        victim = self.write(self.outside, "victim.bin", b"keep")
        legacy = os.path.join(self.games, "g.bin.part")
        os.symlink(victim, legacy)
        h, committed = self.svc.put_begin("games", "g.bin", 4, crc32(b"data"), resume=True)
        self.assertEqual(committed, 0)
        self.svc.put_chunk(h, 0, b"data")
        self.svc.put_end(h)
        self.assertEqual(os.readlink(legacy), victim)
        self.assertEqual(rd(victim), b"keep")

    def test_put_resume_continues_from_the_part_size(self):
        data = os.urandom(4000)
        h, _ = self.svc.put_begin("games", "g.bin", len(data), crc32(data), False)
        self.svc.put_chunk(h, 0, data[:1500])
        self.svc.abandon_all()  # cable pulled: the session is gone, the .part stays
        h2, c = self.svc.put_begin("games", "g.bin", len(data), crc32(data), False, resume=True)
        self.assertEqual(c, 1500)
        self.svc.put_chunk(h2, c, data[c:]); self.svc.put_end(h2)
        self.assertEqual(rd(os.path.join(self.games, "g.bin")), data)

    def test_put_begin_again_for_the_same_file_replaces_the_stale_handle(self):
        h1, _ = self.svc.put_begin("games", "g.bin", 4, 0, False)
        self.svc.put_chunk(h1, 0, b"ab")
        h2, c = self.svc.put_begin("games", "g.bin", 4, crc32(b"abcd"), False, resume=True)  # the first client died without a disconnect
        self.assertEqual((c, len(self.svc.uploads)), (2, 1))
        self.assertEqual(code(self.svc.put_chunk, h1, 2, b"cd"), ERR["BAD_STATE"])
        for _ in range(MAX_OPEN_UPLOADS_PLUS):  # repeated restarts never fill the table
            self.svc.put_begin("games", "g.bin", 4, 0, False, resume=True)
        self.assertEqual(len(self.svc.uploads), 1)

    def test_put_without_resume_restarts_from_zero(self):
        h, _ = self.svc.put_begin("games", "g.bin", 4, crc32(b"abcd"), False)
        self.svc.put_chunk(h, 0, b"ab"); self.svc.abandon_all()
        _, c = self.svc.put_begin("games", "g.bin", 4, crc32(b"abcd"), False)
        self.assertEqual(c, 0)

    def test_put_chunk_gap_refused_with_committed_in_aux(self):
        h, _ = self.svc.put_begin("games", "g.bin", 10, 0, False)
        self.svc.put_chunk(h, 0, b"abc")
        with self.assertRaises(ProtocolError) as cm:
            self.svc.put_chunk(h, 5, b"zz")
        self.assertEqual((cm.exception.code, cm.exception.aux), (ERR["GAP"], 3))

    def test_put_chunk_resend_is_acknowledged_without_rewrite(self):
        h, _ = self.svc.put_begin("games", "g.bin", 6, crc32(b"abcdef"), False)
        self.svc.put_chunk(h, 0, b"abc")
        self.assertEqual(self.svc.put_chunk(h, 0, b"XXX"), 3)  # same range again: ignored
        self.svc.put_chunk(h, 3, b"def"); self.svc.put_end(h)
        self.assertEqual(rd(os.path.join(self.games, "g.bin")), b"abcdef")

    def test_put_chunk_past_declared_size_refused(self):
        h, _ = self.svc.put_begin("games", "g.bin", 3, 0, False)
        self.assertEqual(code(self.svc.put_chunk, h, 0, b"abcd"), ERR["TOO_BIG"])

    def test_put_unknown_handle_refused(self):
        self.assertEqual(code(self.svc.put_chunk, 99, 0, b"a"), ERR["BAD_STATE"])
        self.assertEqual(code(self.svc.put_end, 99), ERR["BAD_STATE"])

    def test_put_too_big_for_free_space_refused_before_any_write(self):
        svc = FileService({"games": {"path": self.games}}, free_fn=lambda p: (100, 50))
        self.assertEqual(code(svc.put_begin, "games", "g.bin", 51, 0, False), ERR["NO_SPACE"])
        self.assertEqual(os.listdir(self.games), [])

    def test_put_accepts_a_full_length_destination_name(self):
        name = "n" * 255
        h, _ = self.svc.put_begin("saves", name, 3, crc32(b"abc"))
        self.svc.put_chunk(h, 0, b"abc")
        self.svc.put_end(h)
        self.assertEqual(rd(os.path.join(self.saves, name)), b"abc")
        self.assertEqual(code(self.svc.put_begin, "saves", "n" * 256, 1, 0), ERR["BAD_PATH"])


class ReadPaths(Base):
    def test_list_stat_get_free(self):
        self.write(self.games, "a.bin", b"hello world"); self.write(self.games, "sub/b.bin", b"x" * 10)
        os.symlink(self.outside, os.path.join(self.games, "lnk"))
        r = self.svc.list("games", "")
        self.assertEqual([(e["name"], e["type"]) for e in r["entries"]], [("a.bin", "file"), ("sub", "dir")])  # links hidden
        self.assertEqual(r["entries"][0]["size"], 11); self.assertIsNone(r["next"])
        self.assertEqual(self.svc.stat("games", "sub/b.bin")["size"], 10)
        self.assertEqual(self.svc.read("games", "a.bin", 6, 100), (b"world", 11))
        self.assertEqual(self.svc.read("games", "a.bin", 11, 10), (b"", 11))
        f = self.svc.free("games"); self.assertGreater(f["total"], 0); self.assertGreaterEqual(f["free"], 0)

    def test_list_pages(self):
        for i in range(5):
            self.write(self.games, "f%d" % i)
        a = self.svc.list("games", "", 0, 2); b = self.svc.list("games", "", a["next"], 2); c = self.svc.list("games", "", b["next"], 2)
        self.assertEqual([e["name"] for e in a["entries"] + b["entries"] + c["entries"]], ["f%d" % i for i in range(5)])
        self.assertIsNone(c["next"])

    def test_read_refusals(self):
        self.write(self.outside, "victim.bin", b"secret")
        os.symlink(os.path.join(self.outside, "victim.bin"), os.path.join(self.games, "l.bin"))
        os.symlink(self.outside, os.path.join(self.games, "d"))
        for p in ("l.bin", "d/victim.bin", "../outside/victim.bin", "/etc/passwd"):
            self.assertEqual(code(self.svc.read, "games", p, 0, 10), ERR["BAD_PATH"], p)
        self.assertEqual(code(self.svc.read, "games", "nope", 0, 1), ERR["NOT_FOUND"])
        self.assertEqual(code(self.svc.read, "nope", "a", 0, 1), ERR["BAD_ROOT"])
        os.mkdir(os.path.join(self.games, "dir"))
        self.assertEqual(code(self.svc.read, "games", "dir", 0, 1), ERR["IS_DIR"])
        self.assertEqual(code(self.svc.list, "games", "../outside"), ERR["BAD_PATH"])

    def test_missing_root_directory_is_not_found_not_a_crash(self):
        svc = FileService({"games": {"path": os.path.join(self.t, "absent")}})
        self.assertEqual(code(svc.list, "games", ""), ERR["NOT_FOUND"])
        self.assertEqual(svc.list("games", "", missing_ok=True)["entries"], [])


if __name__ == "__main__":
    unittest.main()
