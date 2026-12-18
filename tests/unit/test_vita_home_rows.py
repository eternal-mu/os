"""vita3k/scripts/add_app_to_home.py copies a template title's database rows for a new title (own fake database)."""
import contextlib
import importlib.util
import io
import os
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from tests import tmpsandbox  # noqa: E402

tmpsandbox.install()

_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "vita3k", "scripts", "add_app_to_home.py")
_spec = importlib.util.spec_from_file_location("add_app_to_home", _PATH)
mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mod)

SCHEMA = """
create table tbl_appinfo_icon (pageId int, pos int, iconPath text, title text, type int, command text, titleId text, icon0Type int, primary key (pageId, pos));
create table tbl_appinfo (titleId text, key int, val);
create table tbl_livearea (titleId text, org_path text, background_image text, gate_startupImage text, modifiedDate text);
create table tbl_livearea_frame (titleId text, frameId text, item0_xml text, item0_bg_path text, item0_img_path text);
create table log (n int);
create trigger t_ins after insert on tbl_appinfo_icon begin select note_added(new.titleId); end;
"""


def make_db(path):
    con = sqlite3.connect(path)
    con.create_function("note_added", 1, lambda x: None)
    con.executescript(SCHEMA)
    con.execute("insert into tbl_appinfo_icon values (2, 1, 'vs0:app/TPL000001/sce_sys/icon0.png', 'Template', 0, null, 'TPL000001', 5)")
    con.execute("insert into tbl_appinfo_icon values (2, 2, 'vs0:app/OTHER0001/sce_sys/icon0.png', 'Other', 0, null, 'OTHER0001', 5)")
    for tid, title in (("TPL000001", "Template"), ("OTHER0001", "Other")):
        con.executemany("insert into tbl_appinfo values (?,?,?)", [
            (tid, 1, tid), (tid, 2, title), (tid, 3, "vs0:app/%s/eboot.bin" % tid), (tid, 4, "2026-01-01 10:00:00.000"),
            (tid, 5, "01.00"), (tid, 6, 42), (tid, 7, "gda")])
        con.execute("insert into tbl_livearea values (?,?,?,?,?)", (tid, "vs0:app/%s/sce_sys/livearea/contents" % tid, "bg1.png", "default_gate.png", None))
        con.execute("insert into tbl_livearea_frame values (?,?,?,?,?)", (tid, "frame1", "<liveitem>old text</liveitem>", "x.png", "y.png"))
    con.commit()
    con.close()


class AddAppTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.dir.name, "app.db")
        make_db(self.db)

    def tearDown(self):
        self.dir.cleanup()

    def rows(self, sql, *args):
        con = sqlite3.connect(self.db)
        try:
            return con.execute(sql, args).fetchall()
        finally:
            con.close()

    def test_icon_row_goes_after_the_last_position_of_the_page(self):
        n = mod.add_app(self.db, "TPL000001", "NEW000001", "A new title")
        self.assertGreater(n, 4)
        self.assertEqual(self.rows("select pageId, pos, iconPath, title, icon0Type from tbl_appinfo_icon where titleId='NEW000001'"),
                         [(2, 3, "ux0:app/NEW000001/sce_sys/icon0.png", "A new title", 0)])

    def test_values_are_swapped_or_kept(self):
        mod.add_app(self.db, "TPL000001", "NEW000001", "A new title")
        got = dict(self.rows("select key, val from tbl_appinfo where titleId='NEW000001'"))
        self.assertEqual(got[1], "NEW000001")
        self.assertEqual(got[2], "A new title")
        self.assertEqual(got[3], "ux0:app/NEW000001/eboot.bin")
        self.assertEqual((got[4], got[5], got[6], got[7]), ("2026-01-01 10:00:00.000", "01.00", 42, "gda"))

    def test_live_area_and_frame_rows(self):
        mod.add_app(self.db, "TPL000001", "NEW000001", "A new title")
        self.assertEqual(self.rows("select org_path, background_image, gate_startupImage from tbl_livearea where titleId='NEW000001'"),
                         [("ux0:app/NEW000001/sce_sys/livearea/contents", "bg0.png", "gate.png")])
        frame = self.rows("select frameId, item0_xml, item0_bg_path, item0_img_path from tbl_livearea_frame where titleId='NEW000001'")
        self.assertEqual(frame[0][0], "frame1")
        self.assertIn("A new title", frame[0][1])
        self.assertEqual(frame[0][2:], (None, None))

    def test_other_titles_are_untouched(self):
        before = self.rows("select * from tbl_appinfo where titleId in ('TPL000001','OTHER0001') order by titleId, key")
        mod.add_app(self.db, "TPL000001", "NEW000001", "A new title")
        self.assertEqual(self.rows("select * from tbl_appinfo where titleId in ('TPL000001','OTHER0001') order by titleId, key"), before)
        self.assertEqual(self.rows("select count(*) from tbl_appinfo_icon")[0][0], 3)

    def test_running_twice_replaces_the_rows_of_the_new_title_only(self):
        mod.add_app(self.db, "TPL000001", "NEW000001", "A new title")
        mod.add_app(self.db, "TPL000001", "NEW000001", "Renamed")
        self.assertEqual(self.rows("select count(*) from tbl_appinfo_icon where titleId='NEW000001'")[0][0], 1)
        self.assertEqual(self.rows("select title from tbl_appinfo_icon where titleId='NEW000001'")[0][0], "Renamed")
        self.assertEqual(self.rows("select count(*) from tbl_appinfo where titleId='NEW000001'")[0][0], 7)

    def test_unknown_template_writes_nothing(self):
        with self.assertRaises(ValueError):
            mod.add_app(self.db, "NOPE00000", "NEW000001", "x")
        self.assertEqual(self.rows("select count(*) from tbl_appinfo_icon")[0][0], 2)

    def test_empty_or_equal_ids_are_refused(self):
        for tpl, new in (("", "NEW000001"), ("TPL000001", ""), ("TPL000001", "TPL000001")):
            with self.assertRaises(ValueError):
                mod.add_app(self.db, tpl, new, "x")
        self.assertEqual(self.rows("select count(*) from tbl_appinfo")[0][0], 14)

    def test_cli_reports_a_failure(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(mod.main([self.db, "NOPE00000", "NEW000001", "x"]), 1)
        self.assertIn("NOPE00000", err.getvalue())


if __name__ == "__main__":
    unittest.main()
