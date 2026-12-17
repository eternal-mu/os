"""saves/store.py: snapshot, list, prune, verify, restore. DESTRUCTIVE code (prune deletes backups, restore overwrites saves): these
tests were written first and run red before any implementation. Every delete/overwrite path has a fail-safe case (empty, missing,
unexpected input) and the 'never the only copy' cases."""
import errno
import json
import os
import re
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", ".."))
from saves import store  # noqa: E402
from saves.errors import SavesError  # noqa: E402
from saveshelp import (DS_SAV, DSI_SAV, EXTDATA, GAME, NANDSAVE, SAVE, SAVE2, TID, DeviceCase, rd, sha, tree)  # noqa: E402


def code(fn, *a, **kw):
    try:
        fn(*a, **kw)
    except SavesError as e:
        return e.code
    return None


class Scan(DeviceCase):
    def test_finds_only_saves_not_games(self):
        self.populate()
        found = {(r, rel) for r, rel, _, _ in store.scan(self.roots)}
        self.assertEqual(found, {("azahar", SAVE), ("azahar", SAVE2), ("azahar", EXTDATA), ("azahar", NANDSAVE),
                                 ("saves", DS_SAV), ("saves", DSI_SAV)})

    def test_missing_roots_and_empty_dirs_are_zero_files(self):
        self.assertEqual(store.scan(self.roots), [])
        os.makedirs(os.path.join(self.azahar, "sdmc", "Nintendo 3DS"))
        self.assertEqual(store.scan(self.roots), [])
        roots = {"gone": {"path": os.path.join(self.tmp.name, "nope"), "include": ["**"]}}
        self.assertEqual(store.scan(roots), [])

    def test_symlinks_are_not_followed(self):
        self.populate()
        outside = os.path.join(self.tmp.name, "secret.txt")
        open(outside, "w").write("secret")
        os.symlink(outside, os.path.join(self.ms, "ds", "link.sav"))
        os.symlink(self.tmp.name, os.path.join(self.ms, "dirlink"))
        found = {rel for r, rel, _, _ in store.scan(self.roots) if r == "saves"}
        self.assertEqual(found, {DS_SAV, DSI_SAV})


class Snapshot(DeviceCase):
    def test_creates_backup_with_manifest_and_copies(self):
        self.populate()
        r = self.snap("0.3.1")
        self.assertEqual((r["status"], r["files"]), ("created", 6))
        self.assertRegex(r["id"], r"^20270115T080000Z-0\.3\.1$")
        self.assertEqual(self.backup_dirs(), [r["id"]])
        d = os.path.join(self.backups, r["id"])
        m = json.loads(rd(os.path.join(d, "manifest.json")))
        self.assertEqual((m["format"], m["from_version"], m["kind"]), (1, "0.3.1", "update"))
        by = {f["file"]: f for f in m["files"]}
        self.assertEqual(set(by), {"azahar/" + SAVE, "azahar/" + SAVE2, "azahar/" + EXTDATA, "azahar/" + NANDSAVE,
                                   "saves/" + DS_SAV, "saves/" + DSI_SAV})
        self.assertEqual(by["azahar/" + SAVE]["size"], 800)
        self.assertEqual(by["azahar/" + SAVE]["sha256"], sha(b"save-one" * 100))
        self.assertEqual(rd(os.path.join(d, "data", "azahar", SAVE)), b"save-one" * 100)
        self.assertFalse(os.path.exists(os.path.join(d, "data", "azahar", GAME)))

    def test_originals_are_untouched(self):
        self.populate()
        before = self.saves_state()
        self.assertEqual(self.snap()["status"], "created")
        self.assertEqual(self.saves_state(), before)

    def test_no_saves_means_no_backup_and_no_prune(self):
        self.populate(); self.snap("0.1.0")
        for d, _, fs in os.walk(self.ms):
            for f in fs:
                os.unlink(os.path.join(d, f))
        import shutil
        shutil.rmtree(os.path.join(self.azahar, "sdmc")); shutil.rmtree(os.path.join(self.azahar, "nand"))
        self.clock[0] += 60
        r = self.snap("0.2.0")
        self.assertEqual(r["status"], "empty")
        self.assertEqual(len(self.backup_dirs()), 1)       # the old backup is the only copy: kept

    def test_missing_backups_dir_is_created(self):
        self.populate()
        import shutil
        shutil.rmtree(self.backups)
        self.assertEqual(self.snap()["status"], "created")
        self.assertEqual(len(self.backup_dirs()), 1)

    def test_version_with_odd_characters_is_a_safe_name(self):
        self.populate()
        r = self.snap("../../etc/x y")
        self.assertRegex(r["id"], r"^20270115T080000Z-[A-Za-z0-9._+]+$")
        self.assertNotIn("/", r["id"])
        self.assertEqual(self.backup_dirs(), [r["id"]])

    def test_two_backups_in_one_second_do_not_collide(self):
        self.populate()
        a, b = self.snap("0.3.1"), self.snap("0.3.1")
        self.assertNotEqual(a["id"], b["id"])
        self.assertEqual(len(self.backup_dirs()), 2)

    def test_free_space_below_twice_the_saves_is_skipped_with_a_reason(self):
        self.populate()
        total = sum(len(v) for v in (b"save-one" * 100, b"save-two", b"ext", b"nand", b"ds-save", b"dsi-save"))
        self.free[0] = 2 * total - 1
        r = self.snap()
        self.assertEqual((r["status"], r["reason"]), ("skipped", "no_space"))
        self.assertEqual(r["need_bytes"], 2 * total)
        self.assertEqual(r["free_bytes"], 2 * total - 1)
        self.assertEqual(self.backup_dirs(), [])
        self.free[0] = 2 * total
        self.assertEqual(self.snap()["status"], "created")

    def test_skip_for_space_never_prunes(self):
        self.populate()
        for i in range(6):
            self.clock[0] += 60; self.snap("0.%d.0" % i)
        keep = self.backup_dirs()
        self.assertEqual(len(keep), 5)
        self.free[0] = 1
        self.clock[0] += 60
        self.assertEqual(self.snap("0.9.0")["status"], "skipped")
        self.assertEqual(self.backup_dirs(), keep)

    def test_disk_full_mid_copy_leaves_nothing_half_made_and_old_backups(self):
        self.populate(); old = self.snap("0.1.0")["id"]
        self.clock[0] += 60
        real, n = store.copy_file, [0]

        def flaky(src, dst):
            n[0] += 1
            if n[0] == 3:
                raise OSError(errno.ENOSPC, "No space left on device")
            return real(src, dst)
        with mock.patch.object(store, "copy_file", flaky):
            r = self.snap("0.2.0")
        self.assertEqual((r["status"], r["reason"]), ("skipped", "no_space"))
        self.assertEqual(self.backup_dirs(), [old])         # no .partial left, the old backup is intact and verifies
        store.verify_backup(self.backups, old)

    def test_other_io_error_mid_copy_raises_and_leaves_no_partial(self):
        self.populate(); old = self.snap("0.1.0")["id"]
        self.clock[0] += 60
        with mock.patch.object(store, "copy_file", side_effect=OSError(errno.EIO, "io")):
            with self.assertRaises(OSError):
                self.snap("0.2.0")
        self.assertEqual(self.backup_dirs(), [old])

    def test_leftover_partial_from_power_loss_is_ignored_then_cleaned(self):
        self.populate()
        p = os.path.join(self.backups, "20270101T000000Z-0.0.1.partial")
        os.makedirs(os.path.join(p, "data", "azahar"))
        open(os.path.join(p, "data", "azahar", "half"), "wb").write(b"h")
        self.assertEqual(store.list_backups(self.backups), [])          # never offered
        self.assertEqual(code(store.restore, self.roots, self.backups, "20270101T000000Z-0.0.1.partial"), "not_found")
        r = self.snap()
        self.assertEqual(r["status"], "created")
        self.assertEqual(self.backup_dirs(), [r["id"]])                  # partial gone, only after a complete backup

    def test_leftover_partial_is_not_cleaned_when_the_new_backup_fails(self):
        self.populate()
        p = os.path.join(self.backups, "20270101T000000Z-0.0.1.partial")
        os.makedirs(p)
        self.free[0] = 1
        self.assertEqual(self.snap()["status"], "skipped")
        self.assertTrue(os.path.isdir(p))

    def test_backups_dir_inside_a_save_root_is_refused(self):
        self.populate()
        bad = os.path.join(self.ms, "backups")
        self.assertEqual(code(store.snapshot, self.roots, bad, "1", now=self.now, free_fn=self.free_fn), "bad_request")
        self.assertEqual(code(store.snapshot, self.roots, "", "1", now=self.now, free_fn=self.free_fn), "bad_request")
        self.assertEqual(code(store.snapshot, self.roots, "/", "1", now=self.now, free_fn=self.free_fn), "bad_request")

    def test_label_makes_a_safety_backup(self):
        self.populate()
        r = self.snap(label="before-restore")
        self.assertRegex(r["id"], r"^20270115T080000Z-before-restore$")
        (b,) = store.list_backups(self.backups)
        self.assertEqual((b["kind"], b["id"]), ("before-restore", r["id"]))

    def test_verify_detects_every_kind_of_damage(self):
        self.populate(); bid = self.snap()["id"]
        d = os.path.join(self.backups, bid)
        m = store.verify_backup(self.backups, bid)
        self.assertEqual(len(m["files"]), 6)
        victim = os.path.join(d, "data", "azahar", SAVE)
        data = rd(victim)
        open(victim, "wb").write(data[:-1] + b"?")                       # flipped byte
        self.assertEqual(code(store.verify_backup, self.backups, bid), "damaged")
        open(victim, "wb").write(data[:-1])                              # short
        self.assertEqual(code(store.verify_backup, self.backups, bid), "damaged")
        os.unlink(victim)                                                # missing
        self.assertEqual(code(store.verify_backup, self.backups, bid), "damaged")
        open(victim, "wb").write(data)
        store.verify_backup(self.backups, bid)
        open(os.path.join(d, "manifest.json"), "w").write("{not json")  # corrupt manifest
        self.assertEqual(code(store.verify_backup, self.backups, bid), "damaged")
        os.unlink(os.path.join(d, "manifest.json"))                      # no manifest
        self.assertEqual(code(store.verify_backup, self.backups, bid), "damaged")


class ListBackups(DeviceCase):
    def test_newest_first_with_date_version_size(self):
        self.populate()
        a = self.snap("0.1.0")["id"]; self.clock[0] += 3600
        b = self.snap("0.2.0")["id"]
        got = store.list_backups(self.backups)
        self.assertEqual([x["id"] for x in got], [b, a])
        self.assertEqual((got[0]["version"], got[0]["created"], got[0]["files"], got[0]["kind"]), ("0.2.0", "2027-01-15T09:00:00Z", 6, "update"))
        self.assertEqual(got[0]["bytes"], 800 + 8 + 3 + 4 + 7 + 8)

    def test_empty_missing_and_junk(self):
        self.assertEqual(store.list_backups(self.backups), [])
        self.assertEqual(store.list_backups(os.path.join(self.tmp.name, "nope")), [])
        os.makedirs(os.path.join(self.backups, "random-dir"))
        open(os.path.join(self.backups, "file.txt"), "w").write("x")
        os.makedirs(os.path.join(self.backups, "20270101T000000Z-1.0"))     # no manifest: not a backup
        self.assertEqual(store.list_backups(self.backups), [])

    def test_corrupt_manifest_is_not_listed_and_not_deleted(self):
        self.populate(); bid = self.snap()["id"]
        open(os.path.join(self.backups, bid, "manifest.json"), "w").write("]")
        self.assertEqual(store.list_backups(self.backups), [])
        self.assertTrue(os.path.isdir(os.path.join(self.backups, bid)))


class Prune(DeviceCase):
    def make(self, n, label=None):
        ids = []
        for i in range(n):
            self.clock[0] += 60
            ids.append(self.snap("0.%d.0" % i, label=label)["id"])
        return ids

    def test_keeps_newest_five_only_after_the_new_one_is_complete(self):
        self.populate()
        ids = self.make(5)
        self.assertEqual(len(self.backup_dirs()), 5)
        ids += self.make(1)
        self.assertEqual(self.backup_dirs(), sorted(ids[1:]))

    def test_fewer_than_five_deletes_nothing(self):
        self.populate(); ids = self.make(4)
        self.assertEqual(store.prune(self.backups), [])
        self.assertEqual(self.backup_dirs(), sorted(ids))

    def test_prune_on_missing_empty_or_junk_dir_deletes_nothing(self):
        self.assertEqual(store.prune(os.path.join(self.tmp.name, "nope")), [])
        self.assertEqual(store.prune(self.backups), [])
        for bad in ("", "/", None):
            self.assertEqual(code(store.prune, bad), "bad_request")
        os.makedirs(os.path.join(self.backups, "mine"))
        open(os.path.join(self.backups, "keep.txt"), "w").write("x")
        self.assertEqual(store.prune(self.backups), [])
        self.assertEqual(self.backup_dirs(), ["keep.txt", "mine"])

    def test_prune_ignores_foreign_entries_and_partials(self):
        self.populate(); ids = self.make(7)
        os.makedirs(os.path.join(self.backups, "photos"))
        open(os.path.join(self.backups, "notes.txt"), "w").write("n")
        store.prune(self.backups)
        self.assertEqual([d for d in self.backup_dirs() if d[0] == "2"], sorted(ids[-5:]))
        self.assertTrue(os.path.isdir(os.path.join(self.backups, "photos")))
        self.assertTrue(os.path.isfile(os.path.join(self.backups, "notes.txt")))

    def test_never_deletes_the_only_valid_backup_when_the_rest_are_damaged(self):
        """Newer backups with a corrupt manifest do not count: the one good old backup must survive."""
        self.populate(); good = self.snap("0.1.0")["id"]
        for i in range(6):
            self.clock[0] += 60
            bid = self.snap("0.%d.0" % (i + 2))["id"]
            open(os.path.join(self.backups, bid, "manifest.json"), "w").write("{")
        self.assertIn(good, self.backup_dirs())

    def test_safety_backups_have_their_own_quota(self):
        self.populate()
        safety = self.make(5, label="before-restore")
        upd = self.make(5)
        self.make(1)
        left = self.backup_dirs()
        self.assertEqual(len([d for d in left if "before-" in d]), store.KEEP_SAFETY)
        self.assertEqual(len([d for d in left if "before-" not in d]), 5)
        self.assertEqual([d for d in left if "before-" in d], sorted(safety[-store.KEEP_SAFETY:]))


class Restore(DeviceCase):
    def setUp(self):
        super().setUp()
        self.populate()
        self.bid = self.snap("0.3.1")["id"]
        self.clock[0] += 120
        self.put("azahar", SAVE, b"NEWER progress")                  # played on after the backup
        self.put("saves", DS_SAV, b"newer ds")
        self.put("saves", "ds/new-game.sav", b"only in the newer state")

    def rest(self, *bid, **kw):
        kw.setdefault("now", self.now)
        kw.setdefault("free_fn", self.free_fn)
        return store.restore(self.roots, self.backups, bid[0] if bid else self.bid, "0.4.0", **kw)

    def test_restores_a_pre_release_backup_that_names_the_root_eternalos_saves(self):
        d = os.path.join(self.backups, self.bid)
        os.rename(os.path.join(d, "data", "saves"), os.path.join(d, "data", "eternalos-saves"))
        mp = os.path.join(d, "manifest.json")
        m = json.load(open(mp))
        for e in m["files"]:
            e["file"] = e["file"].replace("saves/", "eternalos-saves/", 1) if e["file"].startswith("saves/") else e["file"]
        json.dump(m, open(mp, "w"))
        self.rest()
        self.assertEqual(self.get("saves", DS_SAV), b"ds-save")

    def test_restores_files_and_keeps_the_newer_ones_in_before_restore(self):
        newer = self.saves_state()
        r = self.rest()
        self.assertEqual(self.get("azahar", SAVE), b"save-one" * 100)
        self.assertEqual(self.get("saves", DS_SAV), b"ds-save")
        self.assertEqual(r["restored"], 6)
        self.assertRegex(r["safety"], r"^20270115T080200Z-before-restore$")
        # the newer data survives in the safety backup, byte for byte
        d = os.path.join(self.backups, r["safety"], "data")
        self.assertEqual(rd(os.path.join(d, "azahar", SAVE)), b"NEWER progress")
        self.assertEqual(rd(os.path.join(d, "saves", "ds/new-game.sav")), b"only in the newer state")
        store.verify_backup(self.backups, r["safety"])
        self.assertEqual(newer["azahar"][GAME], b"G" * 5000)

    def test_restore_is_reversible(self):
        newer = self.saves_state()
        r = self.rest()
        self.clock[0] += 60
        self.rest(r["safety"])                                         # restoring the safety copy brings the newer state back
        self.assertEqual(self.saves_state(), newer)

    def test_files_not_in_the_backup_are_left_alone(self):
        self.rest()
        self.assertEqual(self.get("saves", "ds/new-game.sav"), b"only in the newer state")
        self.assertEqual(self.get("azahar", GAME), b"G" * 5000)        # games are never touched

    def test_no_temp_files_left_in_the_saves(self):
        self.rest()
        for r in self.roots.values():
            for d, _, fs in os.walk(r["path"]):
                self.assertEqual([f for f in fs if f.endswith((".restoring", ".partial"))], [])

    def test_missing_directories_are_recreated(self):
        import shutil
        shutil.rmtree(os.path.join(self.azahar, "sdmc"))
        shutil.rmtree(self.ms)
        r = self.rest()
        self.assertEqual(r["restored"], 6)
        self.assertEqual(self.get("azahar", SAVE2), b"save-two")

    def test_restore_when_current_saves_are_empty_needs_no_safety_backup(self):
        import shutil
        shutil.rmtree(os.path.join(self.azahar, "sdmc")); shutil.rmtree(os.path.join(self.azahar, "nand")); shutil.rmtree(self.ms)
        r = self.rest()
        self.assertIsNone(r["safety"])
        self.assertEqual(r["restored"], 6)

    def test_corrupt_manifest_refused_and_saves_untouched(self):
        before = self.saves_state(); n = self.backup_dirs()
        open(os.path.join(self.backups, self.bid, "manifest.json"), "w").write("{bad")
        self.assertEqual(code(self.rest), "damaged")
        self.assertEqual(self.saves_state(), before)
        self.assertEqual(self.backup_dirs(), n)                         # no safety backup made for a refused restore

    def test_damaged_backup_file_refused_and_saves_untouched(self):
        before = self.saves_state()
        p = os.path.join(self.backups, self.bid, "data", "azahar", SAVE2)
        open(p, "wb").write(b"rotten")
        self.assertEqual(code(self.rest), "damaged")
        self.assertEqual(self.saves_state(), before)

    def test_manifest_with_hostile_paths_refused(self):
        before = self.saves_state()
        mp = os.path.join(self.backups, self.bid, "manifest.json")
        m = json.loads(rd(mp))
        for bad in ("azahar/../../etc/passwd", "/etc/passwd", "azahar/" + "sdmc/../../x", "nowhere/x", "azahar/etc/passwd", "azahar//" + SAVE, ""):
            m2 = dict(m); m2["files"] = m["files"] + [{"file": bad, "size": 1, "sha256": sha(b"x")}]
            open(mp, "w").write(json.dumps(m2))
            self.assertEqual(code(self.rest), "damaged", bad)
        self.assertEqual(self.saves_state(), before)

    def test_unknown_or_hostile_ids_refused(self):
        before = self.saves_state()
        for bad in ("", "nope", "../x", "/", self.bid + "/..", "20270115T080000Z-0.3.1.partial", None, 5, "."):
            self.assertIn(code(self.rest, bad), ("not_found", "bad_request"), repr(bad))
        self.assertEqual(self.saves_state(), before)
        self.assertEqual(self.backup_dirs(), [self.bid])

    def test_no_space_for_the_safety_backup_refuses_the_restore(self):
        before = self.saves_state()
        self.free[0] = 10
        self.assertEqual(code(self.rest), "no_space")
        self.assertEqual(self.saves_state(), before)

    def test_restore_dir_symlinked_out_of_the_root_is_refused(self):
        outside = os.path.join(self.tmp.name, "outside"); os.makedirs(outside)
        import shutil
        shutil.rmtree(os.path.join(self.ms, "ds"))
        os.symlink(outside, os.path.join(self.ms, "ds"))
        self.assertEqual(code(self.rest), "bad_request")
        self.assertEqual(os.listdir(outside), [])

    def test_power_loss_mid_restore_leaves_a_leftover_temp_and_the_safety_copy(self):
        real, n = store.copy_file, [0]

        def dying(src, dst):
            n[0] += 1
            if n[0] > 7 + 3:            # 7 for the safety backup, then 3 restored files, then the lights go out
                raise KeyboardInterrupt
            return real(src, dst)
        newer = {r: dict(t) for r, t in self.saves_state().items()}
        with mock.patch.object(store, "copy_file", dying):
            with self.assertRaises(KeyboardInterrupt):
                self.rest()
        (safety,) = [b for b in store.list_backups(self.backups) if b["kind"] == "before-restore"]
        store.verify_backup(self.backups, safety["id"])              # the newer state is safe whatever the restore got to
        for rel, data in newer["azahar"].items():
            self.assertIn(rel, tree(self.azahar))


class Durability(DeviceCase):
    def test_backup_is_fsynced_before_it_is_renamed_into_place(self):
        self.populate()
        calls = []
        real_rename = os.rename
        with mock.patch.object(store, "SYNC", True), mock.patch("os.fsync", side_effect=lambda fd: calls.append("fsync")), \
                mock.patch("os.rename", side_effect=lambda a, b: (calls.append("rename"), real_rename(a, b))[1]):
            r = self.snap()
        self.assertEqual(r["status"], "created")
        i = calls.index("rename")
        self.assertGreaterEqual(calls[:i].count("fsync"), 7)            # 6 files + the manifest, all before the rename
        self.assertIn("fsync", calls[i:])                               # and the parent directory after


class Safety(DeviceCase):
    def test_never_keeps_the_only_copy_when_the_snapshot_fails_to_verify(self):
        """A snapshot whose verification fails is discarded; the older, good backups are untouched even at the keep limit."""
        self.populate()
        ids = []
        for i in range(5):
            self.clock[0] += 60; ids.append(self.snap("0.%d.0" % i)["id"])
        self.clock[0] += 60
        real = store.copy_file

        def corrupting(src, dst):
            r = real(src, dst)
            with open(dst, "ab") as f:
                f.write(b"junk")
            return r
        with mock.patch.object(store, "copy_file", corrupting):
            self.assertEqual(code(self.snap, "0.9.0"), "damaged")
        self.assertEqual(self.backup_dirs(), sorted(ids))
