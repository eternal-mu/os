"""Check the RG DS beta instructions against the shipped paths and settings."""
import json
from pathlib import Path
import re
import tomllib
import unittest

from games import consoles, index
from saves import api

ROOT = Path(__file__).resolve().parents[2]


def read(path):
    return (ROOT / path).read_text(encoding="utf-8")


class UserDocs(unittest.TestCase):
    def setUp(self):
        self.faq = read("docs/user/faq.md")
        self.issues = read("docs/user/known-issues.md")
        self.recovery = read("docs/user/recovery.md")
        self.release = read("docs/release-notes/0.1.0-beta.1.md")

    def test_install_and_card_layout(self):
        install = read("README.md").split("## Install")[1].split("## Build")[0]
        for choice in ("Web install", "Manual", "ETERNALOS"):
            with self.subTest(choice=choice):
                self.assertIn(choice, install)
        modes = json.loads(read("modes/modes.json"))["modes"]
        for rel in {*modes["ds"]["files"].values(), *modes["dsi"]["files"].values()}:
            with self.subTest(system_file=rel):
                self.assertIn(f"`system/{rel}`", self.faq)
        for mode, exts in index.SYSTEMS.items():
            with self.subTest(mode=mode):
                line = next((line for line in self.faq.splitlines() if f"`games/{mode}`" in line), "")
                # A file indexed as DS still has to pass the DS launcher's extension check.
                launchable = modes[mode]["games"] if mode == "ds" else {"." + ext for ext in exts}
                self.assertEqual(set(launchable), set(re.findall(r"`(\.[a-z0-9]+)`", line)))
        self.assertIn("**System files missing**", self.recovery)
        self.assertIn("**Retry**", self.recovery)

    def test_classic_systems_and_bios(self):
        for system in consoles.SHOWN:
            with self.subTest(system=system):
                self.assertIn(consoles.SYSTEMS[system]["name"], self.release)
        for system, spec in consoles.BIOS.items():
            if system in consoles.HIDDEN: continue   # a hidden system is not offered, so the FAQ does not tell how to give it a BIOS
            with self.subTest(system=system):
                self.assertIn(f"`system/bios/{spec['dir']}/`", self.faq)
        self.assertIn("N64 is hidden", self.issues)
        self.assertIn("`.pbp`", self.issues)

    def test_controls_and_screen_choices(self):
        buttons = tomllib.loads(read("devices/rgds/buttons.toml"))
        self.assertEqual(buttons["home"]["with"]["BTN_TR"], "screenshot")
        self.assertIn("**HOME + R**", self.faq)
        self.assertIn(f"HOME for {buttons['home']['hold_ms'] / 1000:g} second", self.faq)
        self.assertIn("Fit, Fill and Matched", self.release)
        self.assertIn("Integer scale", self.release)

    def test_updates_and_recovery(self):
        channel = json.loads(read("devices/rgds/ota.json"))["channel_default"]
        self.assertIn(f"{channel.capitalize()} is the default", self.faq)
        self.assertIn("Settings → Updates", self.faq)
        for doc in (self.faq, self.issues):
            self.assertIn("DS menu, DSi Menu or 3DS HOME Menu", doc)
            self.assertIn("**Check for updates**", doc)
            self.assertIn("**Install update**", doc)
            self.assertNotIn("Switch to 3DS to install", doc)
        self.assertIn("Settings → Updates → Roll back", self.recovery)
        self.assertIn("Restart to finish", self.recovery)
        self.assertIn("boot attempts", self.recovery)
        self.assertNotIn("Settings says the update failed", self.recovery)

    def test_report_paths(self):
        self.assertIn("**Send Report**", self.faq)
        self.assertIn("**Collect logs**", self.faq)
        self.assertIn("**Where is my report?**", self.faq)

    def test_save_export_and_import(self):
        self.assertIn("Settings → About", self.recovery)
        self.assertIn("**Export to Card**", self.recovery)
        self.assertIn("**Import from Card**", self.recovery)
        for archive in (api.EXPORT_NAME, api.IMPORT_NAME):
            self.assertIn(f"`transfer/{archive}`", self.recovery)

    def test_current_achievements_and_dsi_menu(self):
        self.assertIn("RetroAchievements are available for DS, DSi and classic console games", self.faq)
        self.assertIn("PSP games track achievements too, with the same RetroAchievements login", self.faq)   # inside the home:psp block, so it drops with the switch
        self.assertNotIn("In progress for DS and DSi", self.issues)
        self.assertIn("DSi Menu", self.faq)
        self.assertNotIn("DSi has no Menu icon", self.issues)
