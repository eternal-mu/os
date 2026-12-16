"""Our own CIAs on the card: tools/release check (ota/publish.check_artifact) accepts a .cia or an installed-title path only by provenance
(a build manifest written by settings-app/3ds/build.sh: title id, sha256, source commit; title id inside our unique-id range), never by name."""
import contextlib, importlib.machinery, importlib.util, io, json, os, shutil, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "tools"))  # install_cias
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
from ciahelp import make_cia, tar_of, sha  # noqa: E402
from ota import applets, publish  # noqa: E402

REPO = os.path.realpath(os.path.join(os.path.dirname(__file__), "..", ".."))
_l = importlib.machinery.SourceFileLoader("release_tool", os.path.join(REPO, "tools", "release"))
tool = importlib.util.module_from_spec(importlib.util.spec_from_loader("release_tool", _l)); _l.exec_module(tool)

OURS = "0004000000D5B100"      # settings-app/3ds/app.rsf UniqueId 0x0D5B1
NINTENDO = "0004001000020000"  # a system title: not ours
OTHER_APP = "0004000000055D00" # an application unique id outside our range
HOME = "home/kiosk/.local/share/azahar-emu"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="applets-test-"); self.addCleanup(shutil.rmtree, self.tmp, True)
        self.cia = make_cia(OURS)
        self.cia_path = os.path.join(self.tmp, "eternalos-settings.cia"); open(self.cia_path, "wb").write(self.cia)
        self.manifest = applets.build_manifest(self.cia_path, commit="abc1234")
        self.mpath = os.path.join(self.tmp, "eternalos-settings.manifest.json"); applets.write_manifest(self.manifest, self.mpath)

    def image(self, files, name="system.tar"):
        return tar_of(os.path.join(self.tmp, name), files)

    def check(self, files, manifest="default"):
        return publish.check_artifact(self.image(files), manifest=self.mpath if manifest == "default" else manifest)


class RangeTest(unittest.TestCase):
    def test_the_range_lives_in_one_file_next_to_the_settings_app_and_covers_the_app(self):
        self.assertTrue(os.path.isfile(os.path.join(REPO, "settings-app", "titles.conf")))
        self.assertTrue(applets.in_range(OURS))
        rsf = open(os.path.join(REPO, "settings-app", "3ds", "app.rsf")).read()
        uid = int(rsf.split("UniqueId:")[1].split()[0], 16)
        self.assertTrue(applets.in_range(f"00040000{uid:06X}00"), "app.rsf UniqueId must be inside the range in titles.conf")

    def test_nintendo_and_other_ids_are_outside(self):
        for t in (NINTENDO, OTHER_APP, "0004000000D5AF00", "0004000000D5C000", "0004800000D5B100", "00040000"):
            self.assertFalse(applets.in_range(t), t)


class ManifestTest(Base):
    def test_manifest_holds_title_id_hash_and_commit(self):
        t, = self.manifest["titles"]
        self.assertEqual((t["title_id"], t["sha256"], t["commit"], t["file"]), (OURS, sha(self.cia), "abc1234", "eternalos-settings.cia"))
        self.assertTrue(any(k.endswith("/00000000.app") for k in t["installed"]))

    def test_a_nintendo_range_cia_gets_no_manifest(self):
        p = os.path.join(self.tmp, "n.cia"); open(p, "wb").write(make_cia(NINTENDO))
        with self.assertRaises(ValueError): applets.build_manifest(p, commit="x")
        p2 = os.path.join(self.tmp, "o.cia"); open(p2, "wb").write(make_cia(OTHER_APP))
        with self.assertRaises(ValueError): applets.build_manifest(p2, commit="x")


class CheckTest(Base):
    def test_our_built_cia_is_accepted(self):
        self.assertEqual(self.check({"usr/share/eternalos/applets/3ds/eternalos-settings.cia": self.cia, "etc/os-release": b"x"}), [])

    def test_our_installed_title_is_accepted(self):
        self.assertEqual(self.check(self.installed_tree()), [])

    def installed_tree(self, tid=None):
        """what first boot writes: sdmc/Nintendo 3DS/<id0>/<id1>/title/<hi>/<lo>/content/*, nand/dbs/ticket.db/*.tik"""
        import install_cias, tempfile
        d = tempfile.mkdtemp(dir=self.tmp); install_cias.install(d, self.cia_path)
        z = "0" * 32; out = {}
        for root, _, fs in os.walk(d):
            for f in fs:
                rel = os.path.relpath(os.path.join(root, f), d)
                if rel.startswith(z):
                    out[f"{HOME}/sdmc/Nintendo 3DS/{z}/{z}/{rel[len(z) + 1:]}"] = open(os.path.join(root, f), "rb").read()
                else:
                    out[f"{HOME}/nand/{rel}"] = open(os.path.join(root, f), "rb").read()
        return out

    def test_a_cia_without_a_manifest_is_refused(self):
        p = self.check({"usr/share/x.cia": self.cia}, manifest=None)
        self.assertTrue(any("cia" in x.lower() for x in p))

    def test_a_nintendo_range_title_id_is_refused_even_when_a_manifest_vouches_for_it(self):
        nin = make_cia(NINTENDO)
        forged = {"schema": 1, "titles": [{"title_id": NINTENDO, "file": "eternalos-settings.cia", "sha256": sha(nin), "commit": "abc", "installed": {}}]}
        p = self.check({"usr/share/eternalos-settings.cia": nin}, manifest=forged)
        self.assertTrue(p, "a forged manifest entry must not widen the range"); self.assertTrue(any("range" in x for x in p))

    def test_a_cia_whose_hash_is_not_in_the_manifest_is_refused(self):
        other = make_cia(OURS, payload=b"rebuilt elsewhere")
        p = self.check({"usr/share/eternalos-settings.cia": other})
        self.assertTrue(p and any("manifest" in x for x in p))

    def test_a_renamed_cia_is_refused(self):
        # our own bytes under another name; and a Nintendo CIA renamed so the name check would not see it
        self.assertTrue(self.check({"usr/share/eternalos/applets/renamed.cia": self.cia}))
        self.assertTrue(self.check({"usr/share/eternalos/applets/data.bin": make_cia(NINTENDO)}))
        self.assertTrue(self.check({"usr/share/eternalos/applets/data.bin": self.cia}), "our CIA is accepted only under the manifest's name")

    def test_an_installed_title_path_with_other_content_is_refused(self):
        files = self.installed_tree()
        k = next(k for k in files if k.endswith("00000000.app")); files[k] = b"tampered"
        self.assertTrue(self.check(files))
        n = {f"{HOME}/sdmc/Nintendo 3DS/{'0' * 32}/{'0' * 32}/title/00040000/00055d00/content/00000000.app": b"other"}
        self.assertTrue(self.check(n))
        self.assertTrue(self.check({f"{HOME}/nand/sysdata/x": b"y"}))

    def test_other_forbidden_names_stay_forbidden_beside_our_cia(self):
        p = self.check({"usr/share/eternalos-settings.cia": self.cia, "usr/share/game.3ds": b"x", "etc/aes_keys.txt": b"k"})
        self.assertEqual(len(p), 2)

    def test_cli_check_manifest_flag(self):
        img = self.image({"usr/share/eternalos-settings.cia": self.cia})
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(tool.main(["check", "--manifest", self.mpath, img]), 0)
            self.assertEqual(tool.main(["check", img]), 1)


if __name__ == "__main__":
    unittest.main()
