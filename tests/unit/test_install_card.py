"""End to end, no device: the installer's real plan (installer/site/lib) is written through the device's real file service
(usbbridge/files.py) into a temp dir laid out like the ETERNALOS card, then first boot's real scan and setup reader
(sysbridge/firstboot.py) read it. The contract: a plan path is a path on the ETERNALOS volume (`system/3ds/sysdata/aes_keys.txt`);
the Connect `system` root is the volume's `system/` folder, so the same entry goes there as `3ds/sysdata/aes_keys.txt`
(installer/site/lib/cardpath.mjs). docs/firstboot.md "The card" is the source of the layout."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, REPO)
sys.path.insert(0, os.path.join(REPO, "sysbridge"))
sys.path.insert(0, os.path.join(REPO, "modes", "common"))
from usbbridge.files import FileService  # noqa: E402
from usbbridge.wire import crc32  # noqa: E402
import firstboot  # noqa: E402

NODE = shutil.which("node")


def card_system(card):
    return os.path.join(card, "system")   # what firstboot.DEFAULT_ROOTS is, below the volume


def put(fs, root, path, data):
    h, _ = fs.put_begin(root, path, len(data), crc32(data), overwrite=True)
    fs.put_chunk(h, 0, data)
    fs.put_end(h)


@unittest.skipUnless(NODE, "node is not installed")
class InstallToFirstBoot(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="card-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.card = os.path.join(self.tmp, "ETERNALOS")
        os.makedirs(self.card)
        stage = os.path.join(self.tmp, "stage")
        r = subprocess.run([NODE, os.path.join(HERE, "install_card_plan.mjs"), stage], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(os.path.join(stage, "plan.json")) as f:
            self.plan = json.load(f)
        self.stage = stage

    def body(self, e):
        with open(os.path.join(self.stage, "blobs", e["file"]), "rb") as f:
            return f.read()

    def test_the_plan_lands_where_first_boot_looks(self):
        """Every plan entry is a path on the ETERNALOS volume; written there, first boot finds the homes and reads the setup file."""
        fs = FileService({"volume": {"path": self.card}})
        for e in self.plan:
            put(fs, "volume", e["path"], self.body(e))
        r = firstboot.scan([card_system(self.card)])
        found = {i["id"]: i["found"] for i in r["items"]}
        self.assertTrue(found["3ds.keys"] and found["3ds.home"], found)
        self.assertTrue(found["ds.files"] and found["dsi.files"], found)
        self.assertEqual({h["id"]: h["enabled"] for h in r["homes"]}["3ds"], True)
        self.assertEqual(firstboot.read_setup([card_system(self.card)]), {"start_home": "ds", "time_zone": "Europe/Paris"})

    def test_the_connect_system_root_gets_the_same_files(self):
        """Connect (WebUSB and the device-served page) PUTs each entry into the `system` root with the `system/` folder removed."""
        os.makedirs(card_system(self.card))   # first boot creates the tree before Connect writes (FirstBoot.prepare)
        fs = FileService({"system": {"path": card_system(self.card)}})
        for e in self.plan:
            assert e["path"].startswith("system/"), e["path"]
            put(fs, "system", e["path"][len("system/"):], self.body(e))
        r = firstboot.scan([card_system(self.card)])
        self.assertTrue(r["ready"])
        self.assertEqual(firstboot.read_setup([card_system(self.card)])["start_home"], "ds")

    def test_the_card_root_is_where_firstboot_looks(self):
        """The one place the folder is named: firstboot's DEFAULT_ROOTS is the system folder of the ETERNALOS volume."""
        self.assertEqual(firstboot.DEFAULT_ROOTS, [firstboot.STORAGE + "/system"])


@unittest.skipUnless(NODE, "node is not installed")
class InstallerCopy(unittest.TestCase):
    def test_manual_saves_import_points_to_about(self):
        script = "import {MANUAL_STEPS} from './installer/site/lib/saves-panel.mjs'; console.log(JSON.stringify(MANUAL_STEPS));"
        steps = json.loads(subprocess.check_output([NODE, "--input-type=module", "-e", script], cwd=REPO))
        self.assertIn("Settings > About > Import from card", next(step for step in steps if "saves-import.zip" in step))


if __name__ == "__main__":
    unittest.main()
