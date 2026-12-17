"""First-boot logic (sysbridge/firstboot.py, docs/firstboot.md): the system-files check, which screen a boot shows, the wizard's
settings writes, the one-shot language hand-off to Azahar, the install steps and the boot-health "mark good" rule."""
import json, os, struct, sys, tempfile, unittest
import errno
from pathlib import Path
import subprocess
from unittest.mock import patch
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "sysbridge"))
sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
import firstboot as fb  # noqa: E402
from backends import FakeWifi  # noqa: E402
from store import Store  # noqa: E402
from sysbridge import Bridge, make_server  # noqa: E402
from test_sysbridge import Client  # noqa: E402
import threading, time  # noqa: E402


def cia(path, size=70_000, header=0x2020):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(struct.pack("<I", header)); f.truncate(size)


def keys(path, n=5):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, "w").write("\n".join("slot0x%02XKeyX=%s" % (i, "ab" * 16) for i in range(n)) + "\n")


def blob(path, size):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.truncate(size)


def put_3ds(root):
    keys(root + "/3ds/sysdata/aes_keys.txt"); cia(root + "/3ds/firmware/a.cia"); cia(root + "/3ds/firmware/b.cia")


def put_ds(root):
    blob(root + "/ds/bios7.bin", 16384); blob(root + "/ds/bios9.bin", 4096); blob(root + "/ds/firmware.bin", 262144)


def put_dsi(root):
    blob(root + "/dsi/bios7i.bin", 65536); blob(root + "/dsi/bios9i.bin", 65536); blob(root + "/dsi/firmware.bin", 131072)
    blob(root + "/dsi/nand.bin", 240 * 1024 * 1024)


class T(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="fb-test-")
        self.root = self.tmp + "/system"
        os.makedirs(self.root)

    def found(self, res):
        return {i["id"]: i["found"] for i in res["items"]}


class Scan(T):
    def test_empty_root_is_not_ready_and_lists_every_item(self):
        r = fb.scan([self.root])
        self.assertFalse(r["ready"])
        self.assertEqual(set(self.found(r)), {"3ds.home", "3ds.keys", "ds.files", "dsi.files", "dsi.nand"})
        self.assertFalse(any(self.found(r).values()))

    def test_missing_or_odd_roots_fail_safe(self):
        for roots in ([], [self.tmp + "/nope"], [__file__], [""], [None]):
            r = fb.scan(roots)
            self.assertFalse(r["ready"], roots)
            self.assertEqual(len(r["items"]), 5, roots)          # still reports every item, all "not found"
            self.assertFalse(any(i["found"] for i in r["items"]), roots)

    def test_3ds_files_make_it_ready_ds_dsi_stay_optional(self):
        put_3ds(self.root)
        r = fb.scan([self.root])
        self.assertTrue(r["ready"])
        self.assertEqual(self.found(r), {"3ds.home": True, "3ds.keys": True, "ds.files": False, "dsi.files": False, "dsi.nand": False})
        self.assertEqual({m: v["ok"] for m, v in r["modes"].items()}, {"3ds": True, "ds": False, "dsi": False, "hb": False, "twilight": False})
        self.assertFalse(any(i["required"] for i in r["items"]))

    def test_one_part_is_not_enough(self):
        keys(self.root + "/3ds/sysdata/aes_keys.txt")
        self.assertFalse(fb.scan([self.root])["ready"])
        os.remove(self.root + "/3ds/sysdata/aes_keys.txt"); cia(self.root + "/3ds/firmware/a.cia")
        self.assertFalse(fb.scan([self.root])["ready"])

    def test_bad_key_file_and_bad_or_cut_off_packages_do_not_count(self):
        put_3ds(self.root)
        open(self.root + "/3ds/sysdata/aes_keys.txt", "w").write("hello\nworld\n")
        self.assertFalse(self.found(fb.scan([self.root]))["3ds.keys"])
        keys(self.root + "/3ds/sysdata/aes_keys.txt")
        for f in os.listdir(self.root + "/3ds/firmware"):
            os.remove(self.root + "/3ds/firmware/" + f)
        cia(self.root + "/3ds/firmware/bad.cia", header=0x1234)
        cia(self.root + "/3ds/firmware/short.cia", size=100)
        self.assertFalse(self.found(fb.scan([self.root]))["3ds.home"])
        cia(self.root + "/3ds/firmware/good.CIA")
        self.assertTrue(self.found(fb.scan([self.root]))["3ds.home"])

    def test_ds_and_dsi_need_every_part_at_a_plausible_size(self):
        put_3ds(self.root); put_ds(self.root); put_dsi(self.root)
        r = fb.scan([self.root])
        self.assertTrue(all(self.found(r).values()))
        self.assertTrue(r["modes"]["ds"]["ok"] and r["modes"]["dsi"]["ok"])
        blob(self.root + "/ds/bios9.bin", 10)
        blob(self.root + "/dsi/nand.bin", 1024)
        f = self.found(fb.scan([self.root]))
        self.assertFalse(f["ds.files"]); self.assertFalse(f["dsi.nand"]); self.assertFalse(f["dsi.files"])  # DSi shares the DS BIOS

    def test_symlinks_are_ignored(self):
        outside = self.tmp + "/outside"; keys(outside + "/aes_keys.txt"); cia(outside + "/x.cia")
        os.makedirs(self.root + "/3ds/sysdata"); os.makedirs(self.root + "/3ds/firmware")
        os.symlink(outside + "/aes_keys.txt", self.root + "/3ds/sysdata/aes_keys.txt")
        os.symlink(outside + "/x.cia", self.root + "/3ds/firmware/x.cia")
        self.assertFalse(fb.scan([self.root])["ready"])

    def test_roots_are_merged(self):
        a, b = self.tmp + "/a", self.tmp + "/b"
        keys(a + "/3ds/sysdata/aes_keys.txt"); cia(b + "/3ds/firmware/x.cia")
        self.assertTrue(fb.scan([a, b])["ready"])


class Phase(unittest.TestCase):
    def test_table(self):
        P = fb.phase
        self.assertEqual(P(done=False, installed=False, ready=False), "missing")   # no EternalOS setup screen any more (docs/native-onboarding.md)
        self.assertEqual(P(done=False, installed=True, ready=True), "home")
        self.assertEqual(P(done=True, installed=True, ready=False), "home")
        self.assertEqual(P(done=True, installed=True, ready=True), "home")
        self.assertEqual(P(done=True, installed=False, ready=True), "install")
        self.assertEqual(P(done=True, installed=False, ready=False), "missing")
        self.assertEqual(P(done=True, installed=False, ready=True, three_ds=False), "home")     # DS or DSi only: start that home
        self.assertEqual(P(done=True, installed=False, ready=True, three_ds=True), "install")


class Region(T):
    """The installed HOME Menu's region decides the console region and which languages the wizard offers (docs/firstboot.md)."""
    def home(self, tid, nand="n"):
        d = "%s/%s/0/title/00040030/%s/content" % (self.tmp, nand, tid)
        os.makedirs(d); open(d + "/0000008a.app", "w").close()
        return self.tmp + "/" + nand

    def test_table_matches_azahars_region_languages(self):  # azahar-src src/core/hle/service/cfg/cfg.cpp AdjustLanguageInfoBlock; ids from cfg.h SystemLanguage
        want = {"jpn": [0], "usa": [1, 2, 5, 9], "eur": [1, 2, 3, 4, 5, 8, 9, 10], "kor": [7], "chn": [6], "twn": [11]}
        self.assertEqual({r: sorted(fb.region_language_ids(r)) for r in want}, want)

    def test_azahar_region_values(self):  # azahar-src src/common/settings.h: 0 JPN 1 USA 2 EUR 3 AUS 4 CHN 5 KOR 6 TWN
        self.assertEqual({r: fb.region_value(r) for r in ("jpn", "usa", "eur", "chn", "kor", "twn")}, {"jpn": 0, "usa": 1, "eur": 2, "chn": 4, "kor": 5, "twn": 6})

    def test_region_follows_the_installed_home_title(self):
        for tid, r in (("00008202", "jpn"), ("00008F02", "usa"), ("00009802", "eur"), ("0000a102", "chn"), ("0000a902", "kor"), ("0000b102", "twn")):
            self.assertEqual(fb.home_region(self.home(tid, "n" + tid)), r)

    def test_no_home_installed_keeps_the_usa_default(self):
        self.assertIsNone(fb.home_region(self.tmp + "/none"))
        self.assertEqual(fb.region_value(fb.home_region(self.tmp + "/none") or fb.DEFAULT_REGION), 1)
        self.assertEqual(fb.DEFAULT_REGION, "usa")

    def test_wizard_lists_only_the_regions_languages(self):
        f = fb.FirstBoot(self.tmp + "/fb.json", None, roots=[self.root], nand=self.home("00008F02"))
        self.assertEqual([l["english"] for l in f.languages()], ["English", "French", "Spanish", "Portuguese"])
        g = fb.FirstBoot(self.tmp + "/fb2.json", None, roots=[self.root], nand=self.home("00009802", "e"))
        self.assertEqual(len(g.languages()), 8); self.assertNotIn("Japanese", [l["english"] for l in g.languages()])
        h = fb.FirstBoot(self.tmp + "/fb3.json", None, roots=[self.root], nand=self.home("00008202", "j"))
        self.assertEqual([l["english"] for l in h.languages()], ["Japanese"])

    def test_no_home_lists_the_usa_languages(self):
        f = fb.FirstBoot(self.tmp + "/fb.json", None, roots=[self.root], nand=self.tmp + "/none")
        self.assertEqual([l["id"] for l in f.languages()], [1, 2, 5, 9])

    def test_options_command_carries_the_filtered_list(self):
        f = fb.FirstBoot(self.tmp + "/fb.json", None, roots=[self.root], nand=self.home("00008F02"))
        self.assertEqual(f.options()["region"], "usa")
        self.assertEqual(len(f.options()["languages"]), 4)

    def test_cli_region_value(self):
        import subprocess
        self.home("00009802", "nand")
        json.dump({"nand": self.tmp + "/nand"}, open(self.tmp + "/cfg.json", "w"))
        r = subprocess.run([sys.executable, fb.__file__, "region-value"], capture_output=True, text=True, env={**os.environ, "ETERNALOS_FIRSTBOOT_CONFIG": self.tmp + "/cfg.json"})
        self.assertEqual(r.stdout.strip(), "2")


class Home(T):
    def test_installed_probe_finds_the_home_menu_of_any_region(self):
        nand = self.tmp + "/nand"
        self.assertIsNone(fb.home_app(nand))
        for tid in ("00008202", "00009802", "00008F02"):
            os.makedirs(nand + "/00000000000000000000000000000000/title/00040030/%s/content" % tid)
        self.assertIsNone(fb.home_app(nand))  # no .app yet
        open(nand + "/00000000000000000000000000000000/title/00040030/00009802/content/0000008a.app", "wb").write(b"x" * 10)
        self.assertTrue(fb.home_app(nand).endswith("/00009802/content/0000008a.app"))

    def test_nonexistent_nand_is_none(self):
        self.assertIsNone(fb.home_app(self.tmp + "/none")); self.assertIsNone(fb.home_app(None))
        os.makedirs(self.tmp + "/n/0/title/00040030/00008F02/content"); open(self.tmp + "/n/0/title/00040030/00008F02/content/a.app", "w").close()
        self.assertIsNotNone(fb.home_app(self.tmp + "/n"))

    def test_only_a_home_menu_title_counts_not_the_other_system_applets(self):
        # 00040030 also holds Settings, the other applets, ...: sorted first they would be launched instead of HOME (seen in the VM)
        base = self.tmp + "/n2/0/title/00040030/"
        for tid in ("00008A02", "00008b02", "00009002"):
            os.makedirs(base + tid + "/content"); open(base + tid + "/content/a.app", "w").close()
        self.assertIsNone(fb.home_app(self.tmp + "/n2"))
        for tid, region in (("00009802", "eur"), ("00008202", "jpn")):
            os.makedirs(base + tid + "/content"); open(base + tid + "/content/home.app", "w").close()
            self.assertTrue(fb.home_app(self.tmp + "/n2").endswith("home.app"), region)
        self.assertIn("00008202", fb.home_app(self.tmp + "/n2"))  # first region wins deterministically


class StorageScript(unittest.TestCase):
    def test_grow_requires_successful_inspection_and_unmount(self):
        script = Path(__file__).resolve().parents[2] / "devices/rgds/card/overlay/etc/eternalos/storage.sh"
        grow = script.read_text().split("\ngrow() {", 1)[1].split("\ngrow\n", 1)[0]
        stub = """
say() { :; }
cat() { echo 7; }
readlink() { echo /fake/card; }
mkdir() { :; }
mount() { :; }
ls() { [ "$FAILED_STEP" != inspect ]; }
find() { [ "$FAILED_STEP" != inspect ]; }
umount() { [ "$FAILED_STEP" != unmount ]; }
sfdisk() { echo "partition editor called"; return 1; }
partx() { :; }
mkfs.exfat() { :; }
exfatlabel() { :; }
"""
        with tempfile.TemporaryDirectory() as tmp:
            for step in ("inspect", "unmount", ""):
                with self.subTest(step=step):
                    run = subprocess.run(["bash", "-uc", stub + "\ngrow() {" + grow + "\ngrow"],
                                         env=dict(os.environ, FAILED_STEP=step, DEV="/fake/card", MARK=tmp + "/mark"),
                                         check=True, capture_output=True, text=True)
                    self.assertEqual("partition editor called" in run.stdout, step == "")

    def test_the_boot_script_makes_the_same_folder_set_as_firstboot(self):
        """devices/rgds/card/overlay/etc/eternalos/storage.sh makes the folders on every boot (it is what a grown or fresh card gets); it must not lag behind firstboot.TREE."""
        import re
        sh = open(os.path.join(os.path.dirname(__file__), "..", "..", "devices", "rgds", "card", "overlay", "etc", "eternalos", "storage.sh")).read()
        m = re.search(r"^for d in ([^;]+); do mkdir -p", sh, re.M)
        self.assertIsNotNone(m)
        self.assertEqual(sorted(m.group(1).split()), sorted(fb.TREE))


    def test_licence_copy_keeps_existing_files_and_adds_missing_notices(self):
        script = Path(__file__).resolve().parents[2] / "devices/rgds/card/overlay/etc/eternalos/storage.sh"
        # Run the production copy block with ordinary temp directories and no mounts.
        copy = script.read_text().split("\nLIC=", 1)[1].split('\nsay "games mounted', 1)[0]
        with tempfile.TemporaryDirectory() as tmp:
            source, card = Path(tmp) / "source", Path(tmp) / "card"
            source.mkdir()
            (card / "licences").mkdir(parents=True)
            (source / "notice.txt").write_text("notice")
            (card / "licences" / "my notes.txt").write_text("keep")
            (source / "updated.txt").write_text("new text")
            (card / "licences" / "updated.txt").write_text("old text")
            subprocess.run(["sh", "-eu", "-c", "say() { :; }\nLIC=" + copy],
                           env=dict(os.environ, LICENCES_SRC=str(source), MNT=str(card)), check=True)
            self.assertEqual((card / "licences" / "my notes.txt").read_text(), "keep")
            self.assertEqual((card / "licences" / "notice.txt").read_text(), "notice")
            self.assertEqual((card / "licences" / "updated.txt").read_text(), "new text")  # an update refreshes a notice


class Storage(T):
    """The card's exFAT volume (/storage/eternalos): its folder tree is the contract with the Connect site (docs/firstboot.md)."""
    def test_ok_needs_an_existing_writable_dir_and_optionally_a_mount(self):
        self.assertTrue(fb.storage_ok(self.tmp, False))
        self.assertFalse(fb.storage_ok(self.tmp + "/nope", False)); self.assertFalse(fb.storage_ok(None, False)); self.assertFalse(fb.storage_ok(__file__, False))
        self.assertFalse(fb.storage_ok(self.tmp, True))  # a plain directory is not the grown games partition

    def test_ensure_tree_creates_the_user_folders_and_is_idempotent(self):
        st = self.tmp + "/st"; os.makedirs(st)
        self.assertTrue(fb.ensure_tree(st, False)); self.assertTrue(fb.ensure_tree(st, False))
        for d in ("system/3ds", "system/ds", "system/dsi", "games/3ds", "games/ds", "games/dsi", "saves", "updates", "screenshots", "reports", "music"):
            self.assertTrue(os.path.isdir(st + "/" + d), d)

    def test_ensure_tree_never_creates_the_storage_dir_itself(self):
        # an unmounted volume would otherwise be filled on the system partition
        self.assertFalse(fb.ensure_tree(self.tmp + "/gone", False)); self.assertFalse(os.path.exists(self.tmp + "/gone"))
        os.makedirs(self.tmp + "/plain"); self.assertFalse(fb.ensure_tree(self.tmp + "/plain", True)); self.assertEqual(os.listdir(self.tmp + "/plain"), [])

    def test_ensure_tree_leaves_the_users_files_alone(self):
        st = self.tmp + "/st"; blob(st + "/system/3ds/keep.bin", 10)
        fb.ensure_tree(st, False); self.assertTrue(os.path.isfile(st + "/system/3ds/keep.bin"))

    def test_status_and_files_report_storage_and_prepare_builds_the_tree(self):
        st = self.tmp + "/st"; os.makedirs(st)
        f = fb.FirstBoot(self.tmp + "/fb.json", None, roots=[st + "/system"], nand=self.tmp + "/nand", storage=st, need_mount=False)
        self.assertTrue(f.status()["storage"]); self.assertTrue(f.files()["storage"])
        f.prepare(); self.assertTrue(os.path.isdir(st + "/system/3ds"))
        put_3ds(st + "/system"); self.assertTrue(f.files()["ready"])
        g = fb.FirstBoot(self.tmp + "/fb2.json", None, roots=[self.tmp + "/gone/system"], nand=self.tmp + "/nand", storage=self.tmp + "/gone", need_mount=True)
        self.assertFalse(g.status()["storage"]); self.assertFalse(g.files()["storage"]); self.assertFalse(g.prepare())

    def test_config_carries_the_storage_path(self):
        json.dump({"storage": {"path": self.tmp, "need_mount": False}}, open(self.tmp + "/c.json", "w"))
        f, _ = fb.default(config=self.tmp + "/c.json")
        self.assertEqual(f.roots, [self.tmp + "/system"]); self.assertTrue(f.status()["storage"])


class State(T):
    def make(self, **kw):
        self.store = Store(self.tmp + "/settings.json")
        return fb.FirstBoot(self.tmp + "/fb.json", self.store, roots=[self.root], nand=self.tmp + "/nand", **kw)

    def test_fresh_state_has_no_wizard_and_complete_persists(self):
        f = self.make()
        self.assertEqual(f.status()["phase"], "missing")
        f.complete(language="English", zone="Europe/Paris")
        self.assertEqual(self.make().status()["phase"], "missing")  # done, but nothing installed or ready
        self.assertEqual(self.store.get("time.zone"), "Europe/Paris")

    def test_corrupt_or_newer_state_file_is_a_fresh_state(self):
        open(self.tmp + "/fb.json", "w").write("{nope")
        self.assertEqual(self.make().status()["phase"], "missing")
        json.dump({"schema": 99, "done": True}, open(self.tmp + "/fb.json", "w"))
        self.assertEqual(self.make().status()["phase"], "missing")

    def test_language_is_handed_to_azahar_once(self):
        f = self.make()
        f.complete(language="Français", zone="UTC")
        self.assertEqual(f.status()["language_pending"], True)
        g = self.make()                     # survives a restart until Azahar takes it
        self.assertEqual(g.take_language(), 2)
        self.assertIsNone(g.take_language())
        self.assertIsNone(self.make().take_language())

    def test_wizard_language_also_sets_the_ds_and_dsi_language(self):
        f = self.make()
        for name, code in (("Français", "fr"), ("English", "en"), ("Deutsch", "de"), ("Español", "es"), ("Italiano", "it"), ("日本語", "ja")):
            f.complete(language=name, zone=None); self.assertEqual(self.store.get("user.language"), code, name)
        f.complete(language="Nederlands", zone=None)           # no DS/DSi language for it: the last value stays
        self.assertEqual(self.store.get("user.language"), "ja")
        f.complete(language=None, zone="UTC"); self.assertEqual(self.store.get("user.language"), "ja")

    def test_a_refused_completion_leaves_user_language_alone(self):
        f = self.make()
        with self.assertRaises(ValueError):
            f.complete(language="Français", zone="Mars/Base")
        self.assertEqual(self.store.get("user.language"), "en")

    def test_every_listed_language_maps_to_a_system_language_id(self):
        ids = [l["id"] for l in fb.LANGUAGES]
        self.assertEqual(sorted(ids), list(range(12)))
        self.assertEqual({l["name"] for l in fb.LANGUAGES} >= {"English", "Français", "Deutsch", "Español", "日本語"}, True)

    def test_bad_language_or_zone_is_refused_and_nothing_is_written(self):
        f = self.make()
        for kw in ({"language": "Klingon", "zone": "UTC"}, {"language": "English", "zone": "Mars/Base"}, {"language": "English", "zone": "../etc/passwd"}):
            with self.assertRaises(ValueError):
                f.complete(**kw)
        self.assertEqual(f.status()["phase"], "missing")
        self.assertEqual(self.store.get("time.zone"), "UTC")

    def test_zone_only_or_language_only_completion(self):
        f = self.make(); f.complete(language="English", zone=None)
        self.assertEqual(self.store.get("time.zone"), "UTC")  # unchanged
        self.assertEqual(f.status()["phase"], "missing")      # but the wizard is done

    def test_status_follows_the_files(self):
        f = self.make(); f.complete(language="English", zone="UTC")
        put_3ds(self.root)
        self.assertEqual(f.status()["phase"], "install")
        os.makedirs(self.tmp + "/nand/0/title/00040030/00008F02/content")
        open(self.tmp + "/nand/0/title/00040030/00008F02/content/a.app", "wb").write(b"x")
        (Path(self.tmp) / fb.INSTALL_MARKER).touch()
        self.assertEqual(f.status()["phase"], "home")
        self.assertTrue(f.status()["installed"])

    def test_reset_returns_to_a_fresh_state(self):
        f = self.make(); f.complete(language="English", zone="UTC"); f.reset()
        self.assertEqual(f.status()["phase"], "missing")


class StartHomeKey(T):
    """The card's `system/setup.json` `{"start_home": "<home id>"}` (docs/firstboot.md, "Card setup file"): which home the first boot starts in.
    Written by Connect's install flow or by hand; read once by `seed_start_home`, which saves it to `session.mode`."""
    def make(self):
        self.store = Store(self.tmp + "/settings.json")
        return fb.FirstBoot(self.tmp + "/fb.json", self.store, roots=[self.root], nand=self.tmp + "/nand", on_zone=lambda z: None)

    def key(self, v, name="setup.json"):
        os.makedirs(self.root, exist_ok=True)
        open(self.root + "/" + name, "w").write(v if isinstance(v, str) else json.dumps(v))

    def test_read_setup_is_forgiving(self):
        self.assertEqual(fb.read_setup([self.root]), {})                                    # no file
        for bad in ("{nope", "[1]", '"ds"', "", "null"):
            self.key(bad); self.assertEqual(fb.read_setup([self.root]), {}, bad)
        self.key({"start_home": "ds"}); self.assertEqual(fb.read_setup([self.root]), {"start_home": "ds"})
        self.assertEqual(fb.read_setup([]), {}); self.assertEqual(fb.read_setup([None, 7, ""]), {})

    def test_read_setup_refuses_a_symlink_or_a_huge_file(self):
        outside = self.tmp + "/outside.json"; open(outside, "w").write('{"start_home": "ds"}')
        self.key({"start_home": "ds"}); self.assertEqual(fb.read_setup([self.root]), {"start_home": "ds"}); os.remove(self.root + "/setup.json")
        os.symlink(outside, self.root + "/setup.json")
        self.assertEqual(fb.read_setup([self.root]), {})
        os.remove(self.root + "/setup.json"); self.key('{"start_home": "ds", "pad": "%s"}' % ("x" * 70000))
        self.assertEqual(fb.read_setup([self.root]), {})

    def test_the_key_must_name_an_enabled_home(self):
        put_3ds(self.root); put_ds(self.root); f = self.make()
        for v, want in (("ds", "ds"), ("3ds", "3ds"), ("dsi", None), ("DS", None), (" ds", None), ("psp", None), ("", None), (None, None), (7, None), (["ds"], None)):
            self.key({"start_home": v}); self.assertEqual(f.card_start_home(), want, v)
        self.key({"other": 1}); self.assertIsNone(f.card_start_home())

    def test_seed_saves_the_choice_to_session_mode_once(self):
        put_3ds(self.root); put_ds(self.root); self.key({"start_home": "ds"})
        f = self.make()
        self.assertEqual(f.seed_start_home(), {"applied": True, "mode": "ds"})
        self.assertEqual(Store(self.tmp + "/settings.json").get("session.mode"), "ds")
        self.store.set("session.mode", "3ds")                                              # the user changes it in Settings
        self.key({"start_home": "ds"})
        self.assertEqual(f.seed_start_home(), {"applied": False, "mode": "3ds"})           # never re-applied
        self.assertEqual(self.make().seed_start_home()["applied"], False)                  # survives a restart

    def test_a_key_naming_a_home_that_is_off_waits_until_it_is_on(self):
        put_ds(self.root); self.key({"start_home": "dsi"}); f = self.make()
        self.assertEqual(f.seed_start_home(), {"applied": False, "mode": "3ds"})           # the default stands (the first enabled home boots)
        put_dsi(self.root)                                                                 # its files arrive later
        self.assertEqual(f.seed_start_home(), {"applied": True, "mode": "dsi"})

    def test_no_key_leaves_session_mode_alone(self):
        put_ds(self.root); f = self.make(); self.store.set("session.mode", "dsi")
        self.assertEqual(f.seed_start_home(), {"applied": False, "mode": "dsi"})

    def test_no_store_is_a_no_op(self):
        put_ds(self.root); self.key({"start_home": "ds"})
        f = fb.FirstBoot(self.tmp + "/fb.json", None, roots=[self.root], nand=self.tmp + "/nand")
        self.assertEqual(f.seed_start_home(), {"applied": False, "mode": None})

    def test_reset_lets_the_key_apply_again(self):
        put_ds(self.root); self.key({"start_home": "ds"}); f = self.make(); f.seed_start_home(); f.reset(); self.store.set("session.mode", "3ds")
        self.assertTrue(f.seed_start_home()["applied"])

    def test_the_socket_command(self):
        put_3ds(self.root); put_ds(self.root); self.key({"start_home": "ds"})
        store = Store(self.tmp + "/st.json")
        f = fb.FirstBoot(self.tmp + "/fb2.json", store, roots=[self.root], nand=self.tmp + "/az/nand", on_zone=lambda z: None)  # never None: the Bridge would wire the real clock
        path = self.tmp + "/s.sock"
        srv = make_server(path, Bridge(FakeWifi({}), store=store, firstboot=f))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        c = Client(path)
        self.assertEqual(c.call(cmd="firstboot.seed_start")["result"], {"applied": True, "mode": "ds"})
        self.assertEqual(store.get("session.mode"), "ds")


class Zone(unittest.TestCase):
    def test_detect_validates_and_never_raises(self):
        self.assertEqual(fb.detect_zone(lambda u: "America/Chicago\n"), "America/Chicago")
        self.assertEqual(fb.detect_zone(lambda u: json.dumps({"timezone": "Europe/Berlin"})), "Europe/Berlin")
        self.assertIsNone(fb.detect_zone(lambda u: "<html>blocked</html>"))
        self.assertIsNone(fb.detect_zone(lambda u: "Mars/Base"))

        def boom(u):
            raise OSError("offline")
        self.assertIsNone(fb.detect_zone(boom))

    def test_second_url_is_tried_when_the_first_fails(self):
        seen = []

        def fetch(u):
            seen.append(u)
            if len(seen) == 1:
                raise OSError("down")
            return "Asia/Tokyo"
        self.assertEqual(fb.detect_zone(fetch), "Asia/Tokyo")
        self.assertEqual(len(seen), 2)


class Install(T):
    def setUp(self):
        super().setUp()
        self.dest = self.tmp + "/azahar"
        self.cmds = []

    def run_ok(self, cmd, **kw):
        self.cmds.append(cmd)
        if "decrypt_cia.py" in " ".join(cmd):                 # decrypt <keys> <in> <out>
            open(cmd[-1], "wb").write(b"d")
        return 0

    def test_refuses_without_the_required_files_and_touches_nothing(self):
        before = os.listdir(self.tmp)
        r = fb.install([self.root], self.dest, run=self.run_ok, tools="/t")
        self.assertEqual(r["state"], "failed"); self.assertEqual(r["error"], "files_missing")
        self.assertEqual(self.cmds, []); self.assertFalse(os.path.exists(self.dest))
        self.assertEqual(os.listdir(self.tmp), before)

    def test_everything_written_is_handed_to_the_azahar_user(self):
        # sysbridge runs as root, Azahar as kiosk: a root-owned nand would be read-only to it
        put_3ds(self.root); got = []
        r = fb.install([self.root], self.dest, run=self.run_ok, tools="/t", owner=(1234, 5678), chown=lambda p, u, g: got.append((p, u, g)))
        self.assertEqual(r["state"], "done")
        paths = {p for p, u, g in got}
        self.assertTrue({self.dest, self.dest + "/sysdata", self.dest + "/sysdata/aes_keys.txt", self.dest + "/nand"} <= paths)
        self.assertTrue(all((u, g) == (1234, 5678) for p, u, g in got)); self.assertTrue(all(p.startswith(self.dest) for p in paths))
        self.assertFalse(any(".firstboot-tmp" in p for p in paths))

    def test_owner_defaults_to_the_owner_of_the_existing_parent(self):
        put_3ds(self.root); got = []
        st = os.stat(self.tmp)
        fb.install([self.root], self.dest, run=self.run_ok, tools="/t", chown=lambda p, u, g: got.append((u, g)))
        self.assertTrue(got and all(x == (st.st_uid, st.st_gid) for x in got))

    def test_copies_trees_decrypts_then_installs_with_progress(self):
        put_3ds(self.root)
        os.makedirs(self.root + "/3ds/nand/data"); open(self.root + "/3ds/nand/data/f", "w").write("n")
        os.makedirs(self.root + "/3ds/sdmc"); open(self.root + "/3ds/sdmc/g", "w").write("s")
        seen = []
        r = fb.install([self.root], self.dest, run=self.run_ok, tools="/t", progress=lambda p, label: seen.append(p))
        self.assertEqual(r["state"], "done")
        self.assertTrue(os.path.exists(self.dest + "/sysdata/aes_keys.txt"))
        self.assertTrue(os.path.exists(self.dest + "/nand/data/f") and os.path.exists(self.dest + "/sdmc/g"))
        kinds = [("decrypt" if "decrypt_cia.py" in " ".join(c) else "install") for c in self.cmds]
        self.assertEqual(kinds, ["decrypt", "decrypt", "install"])
        self.assertEqual(seen, sorted(seen)); self.assertEqual(seen[-1], 100)
        # the user's own source files are never modified or removed
        self.assertTrue(os.path.exists(self.root + "/3ds/firmware/a.cia"))

    def test_full_destination_keeps_the_existing_file_and_cleans_up(self):
        src, dst = Path(self.root), Path(self.dest)
        dst.mkdir()
        name = "User data " + "é" * 120 + ".bin"
        (src / name).write_bytes(b"replacement")
        (dst / name).write_bytes(b"original")

        def fail_after_writing(source, destination):
            Path(destination).write_bytes(b"partial")
            raise OSError(errno.ENOSPC, "disk full")

        with patch.object(fb.shutil, "copyfile", side_effect=fail_after_writing):
            with self.assertRaises(OSError) as failure:
                fb._walk_copy(src, dst)
        self.assertEqual(failure.exception.errno, errno.ENOSPC)
        self.assertEqual((dst / name).read_bytes(), b"original")
        self.assertEqual(list(dst.iterdir()), [dst / name])
        self.assertEqual(fb._walk_copy(src, dst), 1)
        self.assertEqual((dst / name).read_bytes(), b"replacement")

    def test_install_only_cleans_up_its_own_scratch_files(self):
        put_3ds(self.root)
        dest = Path(self.dest)
        old_scratch = dest / ".firstboot-tmp"
        old_scratch.mkdir(parents=True)
        note = old_scratch / "my notes.txt"
        note.write_text("keep")
        for _ in range(2):
            self.assertEqual(fb.install([self.root], self.dest, run=self.run_ok)["state"], "done")
            self.assertEqual(note.read_text(), "keep")
            self.assertEqual(list(dest.glob(".firstboot-tmp*")), [old_scratch])

    def test_a_failing_step_stops_and_reports(self):
        put_3ds(self.root)
        n = []

        def run(cmd, **kw):
            n.append(cmd)
            return 1 if len(n) == 2 else self.run_ok(cmd)
        r = fb.install([self.root], self.dest, run=run, tools="/t")
        self.assertEqual((r["state"], r["error"]), ("failed", "step_failed"))
        self.assertEqual(len(n), 2)

    def test_partial_firmware_install_is_retried_after_restart(self):
        put_3ds(self.root)
        dest = Path(self.dest)
        nand = dest / "nand"
        home = nand / "0/title/00040030/00008F02/content/a.app"
        state = dest / "firstboot.json"

        def boot():
            return fb.FirstBoot(str(state), roots=[self.root], nand=str(nand)).status()

        def interrupted(cmd, **kw):
            if "install_cias.py" in cmd[1]:
                home.parent.mkdir(parents=True)
                home.write_bytes(b"short")
                return 1
            return self.run_ok(cmd, **kw)

        self.assertEqual(fb.install([self.root], self.dest, run=interrupted)["state"], "failed")
        self.assertFalse(boot()["installed"])
        self.assertIsNone(boot()["home_app"])
        self.assertEqual(boot()["phase"], "install")

        def retry(cmd, **kw):
            if "install_cias.py" in cmd[1]:
                self.assertFalse(boot()["installed"])
                home.write_bytes(b"complete")
            return self.run_ok(cmd, **kw)

        self.assertEqual(fb.install([self.root], self.dest, run=retry)["state"], "done")
        self.assertTrue(boot()["installed"])
        self.assertEqual(boot()["phase"], "home")
        self.assertEqual(home.read_bytes(), b"complete")

    def test_retry_only_removes_immediate_scratch_directories(self):
        put_3ds(self.root)
        dest = Path(self.dest)
        (dest / ".firstboot-tmp-stale").mkdir(parents=True)
        (dest / ".firstboot-tmp-stale" / "left.cia").touch()
        (dest / ".firstboot-tmp").mkdir()
        (dest / ".firstboot-tmp" / ".firstboot-tmp-nested").mkdir()
        (dest / ".firstboot-tmp-file").write_text("keep")
        (dest / ".firstboot-tmp-link").symlink_to(dest / ".firstboot-tmp", target_is_directory=True)
        self.assertEqual(fb.install([self.root], self.dest, run=self.run_ok)["state"], "done")
        self.assertFalse((dest / ".firstboot-tmp-stale").exists())
        self.assertTrue((dest / ".firstboot-tmp" / ".firstboot-tmp-nested").is_dir())
        self.assertEqual((dest / ".firstboot-tmp-file").read_text(), "keep")
        self.assertTrue((dest / ".firstboot-tmp-link").is_symlink())

    def test_temp_files_are_removed_but_only_ours(self):
        put_3ds(self.root)
        fb.install([self.root], self.dest, run=self.run_ok, tools="/t")
        self.assertFalse(os.path.exists(self.dest + "/.firstboot-tmp"))
        self.assertTrue(os.path.exists(self.root + "/3ds/firmware"))


class Launcher(T):
    def test_launcher_only_boots_home_when_firstboot_reports_it(self):
        src = Path(__file__).resolve().parents[2] / "stage/overlay/usr/local/bin/eternalos-azahar"
        script = src.read_text()
        for prefix in ("/opt/", "/run/", "/home/", "/etc/", "/var/"):
            script = script.replace(prefix, self.tmp + prefix)
        launch = Path(self.tmp) / "launch"
        launch.write_text(script)
        run = Path(self.tmp) / "run/eternalos"
        run.mkdir(parents=True)
        (run / "splash-done").touch()
        azahar = Path(self.tmp) / "opt/azahar/usr/bin/azahar"
        azahar.parent.mkdir(parents=True)
        azahar.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
        azahar.chmod(0o755)
        python = Path(self.tmp) / "python3"
        python.write_text('#!/bin/sh\nif [ "$2" = home-app ]; then printf "%s\\n" "$HOME_APP"; fi\n')
        python.chmod(0o755)
        for app in ("", "/installed/home.app"):
            with self.subTest(app=app):
                env = {**os.environ, "PATH": self.tmp + ":" + os.environ["PATH"], "HOME_APP": app}
                process = subprocess.run(["bash", str(launch)], env=env, text=True, capture_output=True, check=True)
                self.assertEqual(process.stdout.splitlines(), ["-f"] + ([app] if app else []))


class Health(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="fb-health-")
        self.good = []
        self.t = [0.0]

    def make(self, mark=None, timeout=60):
        return fb.BootHealth([self.tmp + "/home-frame", self.tmp + "/firstboot-frame"], mark or (lambda: self.good.append(1)), timeout=timeout, now=lambda: self.t[0])

    def test_waits_until_a_first_frame_marker_exists_then_marks_once(self):
        h = self.make()
        self.assertEqual(h.step(), "wait"); self.assertEqual(self.good, [])
        open(self.tmp + "/home-frame", "w").close()
        self.assertEqual(h.step(), "marked"); self.assertEqual(self.good, [1])
        self.assertEqual(h.step(), "done"); self.assertEqual(self.good, [1])

    def test_the_wizard_or_missing_screen_counts_as_a_healthy_boot(self):
        h = self.make(); open(self.tmp + "/firstboot-frame", "w").close()
        self.assertEqual(h.step(), "marked")

    def test_never_marks_when_no_frame_arrives_in_time(self):
        h = self.make(timeout=60)
        self.t[0] = 61
        self.assertEqual(h.step(), "timeout"); self.assertEqual(self.good, [])
        open(self.tmp + "/home-frame", "w").close()
        self.assertEqual(h.step(), "timeout"); self.assertEqual(self.good, [])  # a late frame does not rescue a boot that missed its window

    def test_a_failing_mark_good_is_not_fatal_and_is_retried(self):
        calls = []

        def mark():
            calls.append(1)
            if len(calls) == 1:
                raise RuntimeError("ota_unavailable")
        h = self.make(mark=mark); open(self.tmp + "/home-frame", "w").close()
        self.assertEqual(h.step(), "retry"); self.assertEqual(h.step(), "marked"); self.assertEqual(len(calls), 2)


class RunHealth(unittest.TestCase):
    def test_loop_polls_until_marked(self):
        tmp = tempfile.mkdtemp(); good = []; n = [0]
        h = fb.BootHealth([tmp + "/m"], lambda: good.append(1), timeout=60, now=lambda: 0.0)

        def sleep(_):
            n[0] += 1
            if n[0] == 3:
                open(tmp + "/m", "w").close()
        self.assertEqual(fb.run_health(h, sleep=sleep), "done"); self.assertEqual(good, [1]); self.assertEqual(n[0], 3)

    def test_loop_gives_up_at_the_timeout_without_marking(self):
        t = [0.0]; good = []; h = fb.BootHealth(["/nonexistent/x"], lambda: good.append(1), timeout=10, now=lambda: t[0])

        def sleep(s):
            t[0] += s
        self.assertEqual(fb.run_health(h, sleep=sleep), "timeout"); self.assertEqual(good, [])


class Rollback(T):
    """The boot-health rule against the OTA engine's file-backed bootloader: a boot that reached HOME (or the setup screen) is
    confirmed; one that never did is left unmarked and the bootloader's retry counter falls back to the previous slot."""
    def boot_health(self, bc, markers, t):
        return fb.BootHealth(markers, lambda: bc.mark_successful(bc.booted()), timeout=90, now=lambda: t[0])

    def wait(self, h, t):
        def sleep(s):
            t[0] += s
        return fb.run_health(h, sleep=sleep, every=10)

    def test_a_boot_that_reaches_home_is_confirmed(self):
        from ota.bootctl import FakeBootControl
        bc = FakeBootControl(self.tmp + "/bc"); bc.set_active("b"); self.assertEqual(bc.reboot(), "b")
        self.assertFalse(bc.is_successful("b"))
        open(self.tmp + "/home-frame", "w").close(); t = [0.0]
        self.assertEqual(self.wait(self.boot_health(bc, [self.tmp + "/home-frame"], t), t), "done")
        self.assertTrue(bc.is_successful("b"))

    def test_a_boot_that_never_reaches_home_rolls_back(self):
        from ota.bootctl import FakeBootControl, TRIES
        bc = FakeBootControl(self.tmp + "/bc")  # slot a is the known-good one
        bc.set_active("b"); booted = []
        for _ in range(TRIES + 1):
            booted.append(bc.reboot()); t = [0.0]
            self.assertEqual(self.wait(self.boot_health(bc, [self.tmp + "/never"], t), t), "timeout")
            self.assertFalse(bc.is_successful(bc.booted()) and bc.booted() == "b")
        self.assertEqual(booted, ["b"] * TRIES + ["a"])
        self.assertTrue(bc.is_unbootable("b"))

    def test_mark_good_goes_through_the_ota_api_dispatch(self):
        import ota_hook
        calls = []

        class Api:
            def handle(self, cmd, req):
                calls.append(cmd); return {"slot": "b"}
        ota_hook.dispatch(Api(), "ota.mark_good", {}); self.assertEqual(calls, ["ota.mark_good"])
        with self.assertRaises(Exception):
            ota_hook.dispatch(None, "ota.mark_good", {})  # no OTA: BootHealth sees the error and retries/gives up quietly


class Socket(T):
    """The firstboot.* commands the fullscreen client and the settings app use (docs/sysbridge-api.md)."""
    def setUp(self):
        super().setUp()
        self.store = Store(self.tmp + "/st.json")
        self.fb = fb.FirstBoot(self.tmp + "/fb.json", self.store, roots=[self.root], nand=self.tmp + "/az/nand")
        self.zones = []
        self.fb.on_zone = self.zones.append
        path = self.tmp + "/s.sock"
        srv = make_server(path, Bridge(FakeWifi({}), store=self.store, firstboot=self.fb))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.c = Client(path)

    def call(self, cmd, **kw):
        return self.c.call(cmd=cmd, **kw)

    def test_hello_lists_the_capability(self):
        self.assertTrue(self.call("hello")["result"]["firstboot"])

    def test_homes_status_verb_and_a_home_that_is_off_refuses_mode_switch(self):
        r = self.call("homes.status")["result"]
        self.assertEqual(r["ready"], False); self.assertEqual([h["id"] for h in r["homes"]], ["3ds", "ds", "dsi", "hb", "twilight"])
        self.assertEqual(r["homes"][1], {"id": "ds", "label": "DS", "enabled": False, "missing": ["bios9", "bios7", "firmware"]})
        sw = self.call("mode.switch", mode="ds"); self.assertFalse(sw["ok"]); self.assertEqual(sw["error"], "home_off")
        put_ds(self.root)                                   # files arrive (a bridge copy): on at once, no reboot
        r = self.call("homes.status")["result"]
        self.assertTrue(r["ready"]); self.assertEqual([h["enabled"] for h in r["homes"]], [False, True, False, False, False])

    def test_status_files_and_options(self):
        self.assertEqual(self.call("firstboot.status")["result"]["phase"], "missing")
        put_3ds(self.root)
        r = self.call("firstboot.files")["result"]
        self.assertTrue(r["ready"]); self.assertEqual(len(r["items"]), 5)
        o = self.call("firstboot.options")["result"]
        self.assertEqual(len(o["languages"]), 4)  # no HOME installed: the USA default; self.assertIn("America/Chicago", [z["zone"] for z in o["zones"]])

    def test_complete_sets_zone_through_the_store_and_applies_it(self):
        self.assertTrue(self.call("firstboot.complete", language="Deutsch", zone="Europe/Berlin")["ok"])
        self.assertEqual(self.store.get("time.zone"), "Europe/Berlin"); self.assertEqual(self.zones, ["Europe/Berlin"])
        self.assertEqual(self.call("firstboot.language_take")["result"], {"language": 3})
        self.assertEqual(self.call("firstboot.language_take")["result"], {"language": None})

    def test_bad_input_is_bad_value(self):
        r = self.call("firstboot.complete", language="Klingon", zone="UTC")
        self.assertEqual((r["ok"], r["error"]), (False, "bad_value"))
        self.assertEqual(self.call("firstboot.status")["result"]["phase"], "missing")

    def test_install_runs_in_the_background_and_reports(self):
        r = self.call("firstboot.install")
        self.assertEqual((r["ok"], r["error"]), (False, "files_missing"))           # nothing to install: refused at once
        put_3ds(self.root)
        self.fb.start_install = lambda run=None, _o=self.fb.start_install: _o(run=lambda cmd, **kw: 0)
        self.assertTrue(self.call("firstboot.install")["result"]["started"])
        for _ in range(1200):
            st = self.call("firstboot.status")["result"]
            if st["install"]:
                break
            time.sleep(0.05)
        self.assertEqual(st["install"]["state"], "done")

    def test_detect_zone_and_reset(self):
        self.fb.detect = lambda: "Asia/Tokyo"
        self.assertEqual(self.call("firstboot.detect_zone")["result"], {"zone": "Asia/Tokyo"})
        self.call("firstboot.complete", language="English", zone="UTC")
        self.call("firstboot.reset")
        self.assertEqual(self.call("firstboot.status")["result"]["phase"], "missing")

    def test_without_firstboot_configured_the_commands_say_so(self):
        d = tempfile.mkdtemp(); path = d + "/s.sock"
        threading.Thread(target=make_server(path, Bridge(FakeWifi({}))).serve_forever, daemon=True).start()
        r = Client(path).call(cmd="firstboot.status")
        self.assertEqual((r["ok"], r["error"]), (False, "firstboot_unavailable"))


if __name__ == "__main__":
    unittest.main()
