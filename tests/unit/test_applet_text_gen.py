"""The 3DS applet's labels and descriptions come from sysbridge/schema.py (tools/gen-pages.py -> settings-app/shared/applet_text_gen.h), not from a table kept by hand in applet.c."""
import importlib.util
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(REPO, "sysbridge"))
sys.path.insert(0, os.path.join(REPO, "tools"))
import schema  # noqa: E402

spec = importlib.util.spec_from_file_location("gen_pages", os.path.join(REPO, "tools", "gen-pages.py"))
gen = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gen)
APPLET_C = os.path.join(REPO, "settings-app", "shared", "applet.c")
GEN_H = os.path.join(REPO, "settings-app", "shared", "applet_text_gen.h")
ITEM = re.compile(r'\{(NULL|"(?:[^"\\]|\\.)*")\s*,\s*("(?:[^"\\]|\\.)*")\s*,\s*-?\d+\}')


class AppletTextFromSchema(unittest.TestCase):
    def test_applet_c_keeps_no_label_or_description_table(self):
        src = open(APPLET_C).read()
        self.assertEqual(ITEM.findall(src), [])
        self.assertIn('#include "applet_text_gen.h"', src)

    def test_the_committed_header_is_what_the_schema_generates(self):
        self.assertEqual(open(GEN_H).read(), gen.render_applet_text())

    def test_every_entry_reads_its_row_in_the_schema(self):
        """Each menu entry's label is its row's label in Title Case (or the name its `menu` item gives); its description is the row's help or the key's help."""
        for p in schema.PAGES:
            entries = gen.applet_menus().get(p["id"], [])
            self.assertEqual(len(entries), len(p.get("menu", [])), p["id"])
            for item, (label, help_, row) in zip(p.get("menu", []), entries):
                r = p["rows"][row]
                src = r.get("help") or (schema.META[r["key"]].get("help") if r["kind"] == "setting" else None)
                self.assertEqual(help_, src, "%s row %d" % (p["id"], row))
                want = item[1] if isinstance(item, list) else gen.title_case(r.get("label") or schema.META[r["key"]]["label"])
                self.assertEqual(label, want, "%s row %d" % (p["id"], row))

    def test_every_row_a_menu_shows_has_a_description(self):
        by_id = {p["id"]: p for p in schema.PAGES}
        for p in schema.PAGES:
            for i in p.get("menu", []):
                i = i if isinstance(i, int) else i[0]
                r = by_id[p["id"]]["rows"][i]
                self.assertTrue(r.get("help") or (r["kind"] == "setting" and schema.META[r["key"]].get("help")), "%s row %d has no help" % (p["id"], i))

    def test_the_achievements_wording_lives_once(self):
        """The drift that started this: the applet said PSP, the schema did not."""
        entries = {e[0]: e[1] for e in gen.applet_menus()["overlay"]}
        self.assertEqual(entries["Achievements"], schema.META["ra.enabled"]["help"])
        self.assertEqual(entries["Hardcore"], schema.META["ra.hardcore"]["help"])
        self.assertIn("PSP", entries["Achievements"])

    def test_title_case_keeps_names_and_small_words(self):
        t = gen.title_case
        self.assertEqual(t("Sleep on lid close"), "Sleep on Lid Close")
        self.assertEqual(t("Connect over Wi-Fi"), "Connect over Wi-Fi")
        self.assertEqual(t("Handheld LCD look"), "Handheld LCD Look")
        self.assertEqual(t("Hardcore (classic)"), "Hardcore (classic)")
        self.assertEqual(t("Needs BIOS"), "Needs BIOS")
        self.assertEqual(t("USB debugging (adb)"), "USB Debugging (adb)")
        self.assertEqual(t("Open-source licenses"), "Open-Source Licenses")


if __name__ == "__main__":
    unittest.main()
