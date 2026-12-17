"""saves/archive.py: export a zip of the saves (or of a backup) and import one. Import is DESTRUCTIVE (it overwrites saves from a
file the user brought): written first. Validation (manifest, sha256, paths, sizes) happens before anything is touched, and the
current saves are backed up before anything is placed."""
import errno
import io
import json
import os
import stat
import sys
import zipfile
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", ".."))
from saves import archive, store  # noqa: E402
from saves.errors import SavesError  # noqa: E402
from saveshelp import DS_SAV, DSI_SAV, EXTDATA, GAME, NANDSAVE, SAVE, SAVE2, DeviceCase, sha, tree  # noqa: E402


def code(fn, *a, **kw):
    try:
        fn(*a, **kw)
    except SavesError as e:
        return e.code
    return None


def make_zip(path, files, manifest=None, extra=(), mutate=None):
    """files: {"azahar/rel": bytes}. manifest None = a correct one. extra: [(ZipInfo-or-name, bytes)] added raw."""
    m = manifest if manifest is not None else {"format": 1, "created": "2027-01-01T00:00:00Z", "from_version": "9.9.9", "kind": "export",
        "files": [{"file": n, "size": len(b), "sha256": sha(b)} for n, b in files.items()]}
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        if m != "omit":
            z.writestr("manifest.json", m if isinstance(m, (str, bytes)) else json.dumps(m))
        for n, b in files.items():
            z.writestr(n, b)
        for n, b in extra:
            z.writestr(n, b)
        if mutate:
            mutate(z)
    return path


class Export(DeviceCase):
    def test_zip_has_manifest_and_every_save_but_no_games(self):
        self.populate()
        dest = os.path.join(self.transfer, "saves-export.zip")
        r = archive.export_zip(self.roots, dest)
        self.assertEqual(r["files"], 6)
        with zipfile.ZipFile(dest) as z:
            self.assertIsNone(z.testzip())
            names = set(z.namelist())
            self.assertEqual(names, {"manifest.json", "azahar/" + SAVE, "azahar/" + SAVE2, "azahar/" + EXTDATA, "azahar/" + NANDSAVE,
                                     "saves/" + DS_SAV, "saves/" + DSI_SAV})
            m = json.loads(z.read("manifest.json"))
            for f in m["files"]:
                self.assertEqual(sha(z.read(f["file"])), f["sha256"])
        self.assertEqual(os.listdir(self.transfer), ["saves-export.zip"])      # no .partial left behind

    def test_export_of_a_backup_is_that_backups_state(self):
        self.populate(); bid = self.snap()["id"]
        self.put("azahar", SAVE, b"changed later")
        dest = os.path.join(self.transfer, "e.zip")
        archive.export_zip(self.roots, dest, backups_dir=self.backups, backup_id=bid)
        with zipfile.ZipFile(dest) as z:
            self.assertEqual(z.read("azahar/" + SAVE), b"save-one" * 100)

    def test_export_of_a_damaged_or_unknown_backup_is_refused_and_leaves_no_file(self):
        self.populate(); bid = self.snap()["id"]
        dest = os.path.join(self.transfer, "e.zip")
        self.assertEqual(code(archive.export_zip, self.roots, dest, backups_dir=self.backups, backup_id="nope"), "not_found")
        open(os.path.join(self.backups, bid, "manifest.json"), "w").write("x")
        self.assertEqual(code(archive.export_zip, self.roots, dest, backups_dir=self.backups, backup_id=bid), "damaged")
        self.assertEqual(os.listdir(self.transfer), [])

    def test_export_with_no_saves_is_an_empty_but_valid_zip(self):
        dest = os.path.join(self.transfer, "e.zip")
        self.assertEqual(archive.export_zip(self.roots, dest)["files"], 0)
        self.assertEqual(archive.validate_zip(self.roots, dest)["files"], [])

    def test_disk_full_while_writing_leaves_no_partial_and_no_zip(self):
        self.populate()
        dest = os.path.join(self.transfer, "e.zip")
        with mock.patch.object(archive, "_add_file", side_effect=OSError(errno.ENOSPC, "full")):
            self.assertEqual(code(archive.export_zip, self.roots, dest), "no_space")
        self.assertEqual(os.listdir(self.transfer), [])

    def test_export_overwrites_an_older_export_only_when_complete(self):
        self.populate()
        dest = os.path.join(self.transfer, "e.zip")
        open(dest, "wb").write(b"old export")
        with mock.patch.object(archive, "_add_file", side_effect=OSError(errno.EIO, "io")):
            with self.assertRaises(OSError):
                archive.export_zip(self.roots, dest)
        self.assertEqual(open(dest, "rb").read(), b"old export")

    def test_roundtrip_export_validates(self):
        self.populate()
        dest = os.path.join(self.transfer, "e.zip")
        archive.export_zip(self.roots, dest)
        self.assertEqual(len(archive.validate_zip(self.roots, dest)["files"]), 6)

    def test_export_names_the_root_saves_never_the_old_name(self):
        self.populate()
        dest = os.path.join(self.transfer, "e.zip")
        archive.export_zip(self.roots, dest)
        with zipfile.ZipFile(dest) as z:
            self.assertFalse([n for n in z.namelist() if n.startswith("eternalos-saves")])
            self.assertIn("saves/" + DS_SAV, z.namelist())


class Validate(DeviceCase):
    def z(self, files, **kw):
        return make_zip(os.path.join(self.transfer, "in.zip"), files, **kw)

    def bad(self, files, want="bad_archive", **kw):
        self.assertEqual(code(archive.validate_zip, self.roots, self.z(files, **kw)), want)

    def test_valid_zip_passes(self):
        m = archive.validate_zip(self.roots, self.z({"azahar/" + SAVE: b"abc", "saves/" + DS_SAV: b"d"}))
        self.assertEqual(sorted(f["file"] for f in m["files"]), sorted(["azahar/" + SAVE, "saves/" + DS_SAV]))

    def test_pre_release_eternalos_saves_root_is_an_alias_of_saves(self):
        m = archive.validate_zip(self.roots, self.z({"eternalos-saves/" + DS_SAV: b"d"}))
        self.assertEqual([(f["root"], f["rel"]) for f in m["files"]], [("saves", DS_SAV)])

    def test_alias_does_not_open_other_roots(self):
        for name in ("eternalos-saves2/" + DS_SAV, "eternalos/" + DS_SAV, "Eternalos-saves/" + DS_SAV, "eternalos-saves/../azahar/x"):
            self.bad({name: b"x"})

    def test_dotdot_absolute_and_odd_paths_refused(self):
        for name in ("azahar/../../../etc/cron.d/x", "azahar/sdmc/../../x", "/etc/passwd", "azahar//" + SAVE, "azahar/./" + SAVE,
                     "azahar/" + SAVE + "/..", "..\\x", "azahar/sdmc\\Nintendo 3DS", "azahar/" + SAVE + "\x00.sav", "saves/../azahar/x", ""):
            self.bad({name: b"x"})

    def test_paths_outside_the_save_dirs_refused(self):
        for name in ("azahar/etc/passwd", "azahar/" + GAME, "azahar/sdmc/Nintendo 3DS/" + "0" * 32 + "/title/00040000/x/content/a.app",
                     "azahar/boot/kernel", "unknownroot/x.sav", "x.sav", "manifest.json.d/x", "azahar/"):
            self.bad({name: b"x"})

    def test_corrupt_missing_or_wrong_manifest(self):
        self.bad({"azahar/" + SAVE: b"x"}, manifest="{not json")
        self.bad({"azahar/" + SAVE: b"x"}, manifest="omit")
        self.bad({"azahar/" + SAVE: b"x"}, manifest=[])
        self.bad({"azahar/" + SAVE: b"x"}, manifest={"format": 99, "files": []})
        self.bad({"azahar/" + SAVE: b"x"}, manifest={"format": 1, "files": "no"})
        self.bad({"azahar/" + SAVE: b"x"}, manifest={"format": 1, "files": [{"file": "azahar/" + SAVE, "size": "1", "sha256": sha(b"x")}]})
        self.bad({"azahar/" + SAVE: b"x"}, manifest={"format": 1, "files": [{"file": "azahar/" + SAVE, "size": 1, "sha256": "zz"}]})

    def test_hash_or_size_mismatch(self):
        good = {"file": "azahar/" + SAVE, "size": 1, "sha256": sha(b"x")}
        self.bad({"azahar/" + SAVE: b"y"}, manifest={"format": 1, "files": [good]})                         # same size, other bytes
        self.bad({"azahar/" + SAVE: b"xx"}, manifest={"format": 1, "files": [good]})                        # other size
        self.bad({"azahar/" + SAVE: b"x"}, manifest={"format": 1, "files": [dict(good, size=2)]})

    def test_file_in_zip_but_not_in_manifest_or_the_reverse(self):
        good = {"file": "azahar/" + SAVE, "size": 1, "sha256": sha(b"x")}
        self.bad({"azahar/" + SAVE: b"x", "azahar/" + SAVE2: b"y"}, manifest={"format": 1, "files": [good]})
        self.bad({}, manifest={"format": 1, "files": [good]})

    def test_duplicate_entries_and_manifest_duplicates(self):
        p = self.z({"azahar/" + SAVE: b"x"}, extra=[("azahar/" + SAVE, b"x")])
        self.assertEqual(code(archive.validate_zip, self.roots, p), "bad_archive")
        e = {"file": "azahar/" + SAVE, "size": 1, "sha256": sha(b"x")}
        self.bad({"azahar/" + SAVE: b"x"}, manifest={"format": 1, "files": [e, e]})

    def test_symlink_and_special_entries_refused(self):
        def link(z):
            zi = zipfile.ZipInfo("azahar/" + SAVE2); zi.external_attr = (stat.S_IFLNK | 0o777) << 16
            z.writestr(zi, "/etc/passwd")
        p = self.z({"azahar/" + SAVE: b"x"}, mutate=link, manifest={"format": 1, "files": [
            {"file": "azahar/" + SAVE, "size": 1, "sha256": sha(b"x")}, {"file": "azahar/" + SAVE2, "size": 11, "sha256": sha(b"/etc/passwd")}]})
        self.assertEqual(code(archive.validate_zip, self.roots, p), "bad_archive")

    def test_not_a_zip_empty_truncated(self):
        p = os.path.join(self.transfer, "in.zip")
        for blob in (b"", b"not a zip", b"PK\x03\x04" + b"\0" * 10):
            open(p, "wb").write(blob)
            self.assertEqual(code(archive.validate_zip, self.roots, p), "bad_archive")
        self.assertEqual(code(archive.validate_zip, self.roots, os.path.join(self.transfer, "missing.zip")), "not_found")
        self.z({"azahar/" + SAVE: b"x" * 5000})
        data = open(p, "rb").read()
        open(p, "wb").write(data[: len(data) // 2])
        self.assertEqual(code(archive.validate_zip, self.roots, p), "bad_archive")

    def test_zip_bomb_and_oversize_refused_by_declared_and_actual_size(self):
        p = self.z({"azahar/" + SAVE: b"\0" * 100_000})
        self.assertEqual(code(archive.validate_zip, self.roots, p, max_bytes=50_000), "no_space")
        # manifest lies small, the entry is big: the read is bounded by the declared size
        m = {"format": 1, "files": [{"file": "azahar/" + SAVE, "size": 10, "sha256": sha(b"\0" * 10)}]}
        self.assertEqual(code(archive.validate_zip, self.roots, self.z({"azahar/" + SAVE: b"\0" * 100_000}, manifest=m)), "bad_archive")

    def test_encrypted_entries_refused(self):
        p = self.z({"azahar/" + SAVE: b"x"})
        raw = bytearray(open(p, "rb").read())
        i = raw.find(b"PK\x01\x02", 0)
        while i != -1:                       # set the encrypted bit in every central directory header
            raw[i + 8] |= 1
            i = raw.find(b"PK\x01\x02", i + 4)
        open(p, "wb").write(bytes(raw))
        self.assertEqual(code(archive.validate_zip, self.roots, p), "bad_archive")


class Import(DeviceCase):
    def setUp(self):
        super().setUp()
        self.populate()
        self.zip = os.path.join(self.transfer, "in.zip")

    def imp(self, **kw):
        kw.setdefault("now", self.now); kw.setdefault("free_fn", self.free_fn)
        return archive.import_zip(self.roots, self.backups, self.zip, "0.4.0", **kw)

    def test_old_zip_with_eternalos_saves_imports_into_the_saves_root(self):
        make_zip(self.zip, {"eternalos-saves/ds/old.sav": b"from a pre-release export"})
        r = self.imp()
        self.assertEqual(r["imported"], 1)
        self.assertEqual(self.get("saves", "ds/old.sav"), b"from a pre-release export")

    def test_unknown_root_in_a_zip_is_still_refused_and_changes_nothing(self):
        before = self.saves_state()
        make_zip(self.zip, {"mystery/ds/x.sav": b"no"})
        self.assertEqual(code(self.imp), "bad_archive")
        self.assertEqual(self.saves_state(), before)

    def test_places_files_after_backing_up_the_current_saves(self):
        before = self.saves_state()
        make_zip(self.zip, {"azahar/" + SAVE: b"IMPORTED", "saves/ds/other.sav": b"new device"})
        r = self.imp()
        self.assertEqual((r["imported"], r["files"] if "files" in r else 2), (2, 2))
        self.assertEqual(self.get("azahar", SAVE), b"IMPORTED")
        self.assertEqual(self.get("saves", "ds/other.sav"), b"new device")
        self.assertEqual(self.get("azahar", SAVE2), b"save-two")                 # not in the zip: left alone
        d = os.path.join(self.backups, r["safety"])
        self.assertRegex(r["safety"], r"before-import$")
        self.assertEqual(tree(os.path.join(d, "data", "azahar"))[SAVE], b"save-one" * 100)
        store.verify_backup(self.backups, r["safety"])
        self.assertEqual(before["azahar"][SAVE], b"save-one" * 100)

    def test_any_validation_failure_changes_nothing_and_makes_no_backup(self):
        before = self.saves_state()
        for files in ({"azahar/../../x": b"x"}, {"/abs": b"x"}, {"azahar/etc/passwd": b"x"}, {"azahar/" + GAME: b"x"}):
            make_zip(self.zip, dict({"azahar/" + SAVE: b"GOOD"}, **files))
            self.assertEqual(code(self.imp), "bad_archive", files)
            self.assertEqual(self.saves_state(), before)
        make_zip(self.zip, {"azahar/" + SAVE: b"x"}, manifest="{bad")
        self.assertEqual(code(self.imp), "bad_archive")
        self.assertEqual(self.saves_state(), before)
        self.assertEqual(self.backup_dirs(), [])
        self.assertFalse(os.path.exists("/etc/passwd.restoring"))

    def test_refused_when_the_current_saves_cannot_be_backed_up(self):
        before = self.saves_state()
        make_zip(self.zip, {"azahar/" + SAVE: b"IMPORTED"})
        self.free[0] = 10
        self.assertEqual(code(self.imp), "no_space")
        self.assertEqual(self.saves_state(), before)
        self.assertEqual(self.backup_dirs(), [])

    def test_import_into_empty_device_needs_no_safety_backup(self):
        import shutil
        shutil.rmtree(os.path.join(self.azahar, "sdmc")); shutil.rmtree(os.path.join(self.azahar, "nand")); shutil.rmtree(self.ms)
        make_zip(self.zip, {"azahar/" + SAVE: b"IMPORTED"})
        r = self.imp()
        self.assertIsNone(r["safety"])
        self.assertEqual(self.get("azahar", SAVE), b"IMPORTED")

    def test_symlinked_directory_in_the_way_is_refused(self):
        outside = os.path.join(self.tmp.name, "outside"); os.makedirs(outside)
        import shutil
        shutil.rmtree(os.path.join(self.ms, "ds"))
        os.symlink(outside, os.path.join(self.ms, "ds"))
        make_zip(self.zip, {"saves/ds/0001.sav": b"IMPORTED"})
        self.assertEqual(code(self.imp), "bad_request")
        self.assertEqual(os.listdir(outside), [])

    def test_no_temp_files_and_import_is_reversible(self):
        before = self.saves_state()
        make_zip(self.zip, {"azahar/" + SAVE: b"IMPORTED"})
        r = self.imp()
        for rt in self.roots.values():
            for d, _, fs in os.walk(rt["path"]):
                self.assertEqual([f for f in fs if f.endswith((".restoring", ".partial"))], [])
        self.clock[0] += 60
        store.restore(self.roots, self.backups, r["safety"], "0.4.0", now=self.now, free_fn=self.free_fn)
        self.assertEqual(self.saves_state(), before)

    def test_zip_deleted_after_use_is_the_callers_job(self):
        make_zip(self.zip, {"azahar/" + SAVE: b"IMPORTED"})
        self.imp()
        self.assertTrue(os.path.exists(self.zip))
