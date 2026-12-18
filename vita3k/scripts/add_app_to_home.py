#!/usr/bin/env python3
"""Adds an installed title to the home's database, shaped like a title that is already in it.

    python3 vita3k/scripts/add_app_to_home.py DB TEMPLATE_ID NEW_ID TITLE [--page N]

DB is the home's own database file in the data folder, TEMPLATE_ID a title with rows in it. The new
title gets a copy of the template's rows with the ids, paths and titles swapped, so nothing about the
database's layout is written down here. Rows of NEW_ID that are already there are replaced; no other
title's rows are touched. It writes nothing when the template has no rows.
"""
import argparse
import re
import sqlite3
import sys

FRAME_XML = ('<liveitem>\n <text valign="top" width="800">\n'
             '  <str size="22" color="#c0c0c0">%s</str>\n </text>\n</liveitem>\n')


def keep_value(value, template_id):
    """Values that stay as they are: numbers, dates, versions, paths and short codes."""
    if not isinstance(value, str):
        return True
    return bool(value == template_id or ":" in value or "/" in value
                or re.match(r"^\d{4}-\d\d-\d\d", value) or re.match(r"^\d+\.\d+", value) or len(value) <= 4)


def swap(value, template_id, new_id, title):
    if not isinstance(value, str):
        return value
    if keep_value(value, template_id):
        value = value.replace("vs0:app/" + template_id, "ux0:app/" + new_id)
        return value.replace(template_id, new_id)
    return title


def stub_trigger_functions(con):
    """The database's triggers call helper functions only the home registers; give them no-op versions."""
    known = {"cast", "coalesce", "max", "min", "count", "datetime", "date", "time", "abs", "length", "lower", "upper",
             "ifnull", "substr", "replace", "trim", "random", "strftime", "julianday", "typeof", "nullif", "sum"}
    for (sql,) in con.execute("select sql from sqlite_master where type='trigger'").fetchall():
        for name in set(re.findall(r"\b(\w+)\s*\(", sql or "")):
            if name.lower() not in known:
                con.create_function(name, -1, lambda *args: None)


def add_app(db, template_id, new_id, title, page=None):
    """Returns the number of rows written."""
    if not template_id or not new_id or template_id == new_id:
        raise ValueError("need two different title ids")
    con = sqlite3.connect(db)
    try:
        stub_trigger_functions(con)
        icon = con.execute("select * from tbl_appinfo_icon where titleId=?", (template_id,)).fetchone()
        info = con.execute("select key, val from tbl_appinfo where titleId=?", (template_id,)).fetchall()
        live = con.execute("select * from tbl_livearea where titleId=?", (template_id,)).fetchone()
        if not icon or not info or not live:
            raise ValueError("%s has no rows in %s" % (template_id, db))
        icon_cols = [r[1] for r in con.execute("pragma table_info(tbl_appinfo_icon)")]
        live_cols = [r[1] for r in con.execute("pragma table_info(tbl_livearea)")]
        frame_cols = [r[1] for r in con.execute("pragma table_info(tbl_livearea_frame)")]
        frames = con.execute("select * from tbl_livearea_frame where titleId=?", (template_id,)).fetchall()
        for table in ("tbl_appinfo_icon", "tbl_appinfo", "tbl_livearea", "tbl_livearea_frame"):
            con.execute("delete from %s where titleId=?" % table, (new_id,))
        row = dict(zip(icon_cols, icon))
        page = page or row["pageId"]
        pos = (con.execute("select max(pos) from tbl_appinfo_icon where pageId=?", (page,)).fetchone()[0] or 0) + 1
        row.update(pageId=page, pos=pos, titleId=new_id, title=title,
                   iconPath="ux0:app/%s/sce_sys/icon0.png" % new_id, icon0Type=0)
        written = 0
        con.execute("insert into tbl_appinfo_icon (%s) values (%s)" % (",".join(row), ",".join("?" * len(row))), list(row.values()))
        written += 1
        for key, val in info:
            con.execute("insert into tbl_appinfo (titleId, key, val) values (?,?,?)",
                        (new_id, key, swap(val, template_id, new_id, title)))
            written += 1
        row = dict(zip(live_cols, live))
        row = {k: swap(v, template_id, new_id, title) for k, v in row.items()}
        row.update(titleId=new_id, org_path="ux0:app/%s/sce_sys/livearea/contents" % new_id,
                   background_image="bg0.png", gate_startupImage="gate.png")
        con.execute("insert into tbl_livearea (%s) values (%s)" % (",".join(row), ",".join("?" * len(row))), list(row.values()))
        written += 1
        for frame in frames:
            row = dict(zip(frame_cols, frame))
            row.update(titleId=new_id)
            for k in row:
                if k.endswith("_xml") and row[k]:
                    row[k] = FRAME_XML % title
                elif k.endswith(("_bg_path", "_img_path")):
                    row[k] = None
            con.execute("insert into tbl_livearea_frame (%s) values (%s)" % (",".join(row), ",".join("?" * len(row))), list(row.values()))
            written += 1
        con.commit()
        return written
    finally:
        con.close()


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("db")
    ap.add_argument("template_id")
    ap.add_argument("new_id")
    ap.add_argument("title")
    ap.add_argument("--page", type=int)
    args = ap.parse_args(argv)
    try:
        n = add_app(args.db, args.template_id, args.new_id, args.title, args.page)
    except (ValueError, sqlite3.Error) as e:
        print("add_app_to_home: %s" % e, file=sys.stderr)
        return 1
    print("add_app_to_home: wrote %d rows for %s" % (n, args.new_id))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
