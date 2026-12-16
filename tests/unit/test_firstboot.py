"""First-boot logic (sysbridge/firstboot.py, docs/firstboot.md): the system-files check, which screen a boot shows, the wizard's
settings writes, the one-shot language hand-off to Azahar, the install steps and the boot-health "mark good" rule."""
import json, os, struct, sys, tempfile, unittest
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
    blob(root + "/dsi/bios7.bin", 65536); blob(root + "/dsi/bios9.bin", 65536); blob(root + "/dsi/firmware.bin", 131072)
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
        self.assertEqual({m: v["ok"] for m, v in r["modes"].items()}, {"3ds": True, "ds": False, "dsi": False})
        self.assertTrue(r["modes"]["3ds"]["required"] and not r["modes"]["ds"]["required"])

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
        self.assertFalse(f["ds.files"]); self.assertFalse(f["dsi.nand"]); self.assertTrue(f["dsi.files"])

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
        self.assertEqual(P(done=False, installed=False, ready=False), "wizard")
        self.assertEqual(P(done=False, installed=True, ready=True), "wizard")
        self.assertEqual(P(done=True, installed=True, ready=False), "home")
        self.assertEqual(P(done=True, installed=True, ready=True), "home")
        self.assertEqual(P(done=True, installed=False, ready=True), "install")
        self.assertEqual(P(done=True, installed=False, ready=False), "missing")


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


class Storage(T):
    """The card's exFAT volume (/storage/eternalos): its folder tree is the contract with the Connect site (docs/firstboot.md)."""
    def test_ok_needs_an_existing_writable_dir_and_optionally_a_mount(self):
        self.assertTrue(fb.storage_ok(self.tmp, False))
        self.assertFalse(fb.storage_ok(self.tmp + "/nope", False)); self.assertFalse(fb.storage_ok(None, False)); self.assertFalse(fb.storage_ok(__file__, False))
        self.assertFalse(fb.storage_ok(self.tmp, True))  # a plain directory is not the grown games partition

    def test_ensure_tree_creates_the_user_folders_and_is_idempotent(self):
        st = self.tmp + "/st"; os.makedirs(st)
        self.assertTrue(fb.ensure_tree(st, False)); self.assertTrue(fb.ensure_tree(st, False))
        for d in ("system/3ds", "system/ds", "system/dsi", "games/3ds", "games/ds", "games/dsi", "saves", "updates", "screenshots", "reports"):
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

    def test_fresh_state_is_wizard_and_complete_persists(self):
        f = self.make()
        self.assertEqual(f.status()["phase"], "wizard")
        f.complete(language="English", zone="Europe/Paris")
        self.assertEqual(self.make().status()["phase"], "missing")  # done, but nothing installed or ready
        self.assertEqual(self.store.get("time.zone"), "Europe/Paris")

    def test_corrupt_or_newer_state_file_means_wizard(self):
        open(self.tmp + "/fb.json", "w").write("{nope")
        self.assertEqual(self.make().status()["phase"], "wizard")
        json.dump({"schema": 99, "done": True}, open(self.tmp + "/fb.json", "w"))
        self.assertEqual(self.make().status()["phase"], "wizard")

    def test_language_is_handed_to_azahar_once(self):
        f = self.make()
        f.complete(language="Français", zone="UTC")
        self.assertEqual(f.status()["language_pending"], True)
        g = self.make()                     # survives a restart until Azahar takes it
        self.assertEqual(g.take_language(), 2)
        self.assertIsNone(g.take_language())
        self.assertIsNone(self.make().take_language())

    def test_every_listed_language_maps_to_a_system_language_id(self):
        ids = [l["id"] for l in fb.LANGUAGES]
        self.assertEqual(sorted(ids), list(range(12)))
        self.assertEqual({l["name"] for l in fb.LANGUAGES} >= {"English", "Français", "Deutsch", "Español", "日本語"}, True)

    def test_bad_language_or_zone_is_refused_and_nothing_is_written(self):
        f = self.make()
        for kw in ({"language": "Klingon", "zone": "UTC"}, {"language": "English", "zone": "Mars/Base"}, {"language": "English", "zone": "../etc/passwd"}):
            with self.assertRaises(ValueError):
                f.complete(**kw)
        self.assertEqual(f.status()["phase"], "wizard")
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
        self.assertEqual(f.status()["phase"], "home")
        self.assertTrue(f.status()["installed"])

    def test_reset_returns_to_the_wizard(self):
        f = self.make(); f.complete(language="English", zone="UTC"); f.reset()
        self.assertEqual(f.status()["phase"], "wizard")


class Region(unittest.TestCase):
    """The image pins region_value=1 (USA), which only offers English, French, Spanish and Portuguese: the other languages need
    the region that carries them (cfg.cpp's region_languages table), handed over with the language."""
    JPN, USA, EUR, CHN, KOR, TWN = 0, 1, 2, 4, 5, 6

    def test_every_language_has_a_region_that_carries_it(self):
        # id -> language name per Azahar's SystemLanguage
        want = {0: self.JPN, 1: None, 2: None, 3: self.EUR, 4: self.EUR, 5: None, 6: self.CHN, 7: self.KOR, 8: self.EUR, 9: None,
                10: self.EUR, 11: self.TWN}
        self.assertEqual({l["id"] for l in fb.LANGUAGES}, set(want))
        for lid, region in want.items():
            self.assertEqual(fb.region_for(lid), region, "language id %d" % lid)

    def test_no_language_or_unknown_id_keeps_the_pinned_region(self):
        self.assertIsNone(fb.region_for(None)); self.assertIsNone(fb.region_for(99)); self.assertIsNone(fb.region_for(-1))

    def test_region_config_rewrites_only_the_region_line(self):
        d = tempfile.mkdtemp(); p = d + "/qt-config.ini"
        open(p, "w").write("[System]\nregion_value\\default=false\nregion_value=1\nis_new_3ds=true\n")
        self.assertTrue(fb.set_region_config(p, self.EUR))
        self.assertEqual(open(p).read(), "[System]\nregion_value\\default=false\nregion_value=2\nis_new_3ds=true\n")

    def test_region_config_leaves_an_automatic_or_missing_region_alone(self):
        d = tempfile.mkdtemp(); p = d + "/qt-config.ini"
        auto = "[System]\nregion_value\\default=true\nregion_value=-1\n"
        open(p, "w").write(auto)
        self.assertFalse(fb.set_region_config(p, self.EUR)); self.assertEqual(open(p).read(), auto)
        self.assertFalse(fb.set_region_config(d + "/nope.ini", self.EUR)); self.assertFalse(os.path.exists(d + "/nope.ini"))
        self.assertFalse(fb.set_region_config(p, None)); self.assertEqual(open(p).read(), auto)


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

    def test_a_failing_step_stops_and_reports(self):
        put_3ds(self.root)
        n = []

        def run(cmd, **kw):
            n.append(cmd)
            return 1 if len(n) == 2 else self.run_ok(cmd)
        r = fb.install([self.root], self.dest, run=run, tools="/t")
        self.assertEqual((r["state"], r["error"]), ("failed", "step_failed"))
        self.assertEqual(len(n), 2)

    def test_temp_files_are_removed_but_only_ours(self):
        put_3ds(self.root)
        fb.install([self.root], self.dest, run=self.run_ok, tools="/t")
        self.assertFalse(os.path.exists(self.dest + "/.firstboot-tmp"))
        self.assertTrue(os.path.exists(self.root + "/3ds/firmware"))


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
        self.fb.qt_config = self.tmp + "/qt-config.ini"  # never the real one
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

    def test_status_files_and_options(self):
        self.assertEqual(self.call("firstboot.status")["result"]["phase"], "wizard")
        put_3ds(self.root)
        r = self.call("firstboot.files")["result"]
        self.assertTrue(r["ready"]); self.assertEqual(len(r["items"]), 5)
        o = self.call("firstboot.options")["result"]
        self.assertEqual(len(o["languages"]), 12); self.assertIn("America/Chicago", [z["zone"] for z in o["zones"]])

    def test_complete_sets_zone_through_the_store_and_applies_it(self):
        self.assertTrue(self.call("firstboot.complete", language="Deutsch", zone="Europe/Berlin")["ok"])
        self.assertEqual(self.store.get("time.zone"), "Europe/Berlin"); self.assertEqual(self.zones, ["Europe/Berlin"])
        self.assertEqual(self.call("firstboot.language_take")["result"], {"language": 3, "region": 2})
        self.assertEqual(self.call("firstboot.language_take")["result"], {"language": None, "region": None})

    def test_bad_input_is_bad_value(self):
        r = self.call("firstboot.complete", language="Klingon", zone="UTC")
        self.assertEqual((r["ok"], r["error"]), (False, "bad_value"))
        self.assertEqual(self.call("firstboot.status")["result"]["phase"], "wizard")

    def test_install_runs_in_the_background_and_reports(self):
        r = self.call("firstboot.install")
        self.assertEqual((r["ok"], r["error"]), (False, "files_missing"))           # nothing to install: refused at once
        put_3ds(self.root)
        self.fb.start_install = lambda run=None, _o=self.fb.start_install: _o(run=lambda cmd, **kw: 0)
        self.assertTrue(self.call("firstboot.install")["result"]["started"])
        for _ in range(100):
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
        self.assertEqual(self.call("firstboot.status")["result"]["phase"], "wizard")

    def test_without_firstboot_configured_the_commands_say_so(self):
        d = tempfile.mkdtemp(); path = d + "/s.sock"
        threading.Thread(target=make_server(path, Bridge(FakeWifi({}))).serve_forever, daemon=True).start()
        r = Client(path).call(cmd="firstboot.status")
        self.assertEqual((r["ok"], r["error"]), (False, "firstboot_unavailable"))


if __name__ == "__main__":
    unittest.main()
