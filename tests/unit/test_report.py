"""Bug reports (sysbridge/report.py): scrubbing, the bundle, the install id, the offline queue and its cleanup, the upload request shape
against a fake server, and the report.* commands."""
import base64
import hashlib
import io
import json
import os
import re
import sys
import tempfile
import time
import unittest
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "sysbridge"))
sys.path.insert(0, os.path.join(HERE, "..", ".."))
import report as R  # noqa: E402
from backends import FakeWifi  # noqa: E402
from store import Store  # noqa: E402
from sysbridge import Bridge  # noqa: E402

CODE = re.compile(r"^KR-[2-9A-HJKMNP-Z]{4}-[2-9A-HJKMNP-Z]{4}$")
UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


class Scrub(unittest.TestCase):
    def test_wifi_names_removed(self):
        t = R.scrub("connected to MyHomeNet ok; ssid='Cafe Free WiFi' and Activation: connection 'Neighbour 5G' up",
                    ssids=["MyHomeNet"])
        for s in ("MyHomeNet", "Cafe Free WiFi", "Neighbour 5G"):
            self.assertNotIn(s, t)

    def test_ips_and_macs_removed(self):
        t = R.scrub("lease 192.168.1.23 gw 10.0.0.1 v6 fe80::1c2b:3dff:fe4a:5b6c mac a4:5e:60:12:34:56 ok")
        for s in ("192.168.1.23", "10.0.0.1", "fe80::", "a4:5e:60"):
            self.assertNotIn(s, t)
        self.assertIn("lease", t)

    def test_game_paths_files_and_title_ids_removed(self):
        t = R.scrub("Loading /storage/games/3ds/Super Thing (USA).3ds\n"
                    "open /home/kiosk/.local/share/azahar-emu/sdmc/Nintendo 3DS/x/title/00040000/0011c400/content/a.app\n"
                    "title id 0004000000123400 and Title: Some Game Name\n"
                    "read /var/lib/eternalos/settings.json", games=["Some Game Name"])
        for s in ("/storage/games", "Super Thing", ".3ds", "sdmc", "0004000000123400", "Some Game Name", "azahar-emu/sdmc"):
            self.assertNotIn(s, t)
        self.assertIn("/var/lib/eternalos/settings.json", t)  # our own paths stay: they are what a developer needs

    def test_known_names_case_insensitive_and_short_names_ignored(self):
        t = R.scrub("the game EXAMPLE ran; ab", games=["example", "ab"])
        self.assertNotIn("EXAMPLE", t)
        self.assertIn("ab", t)  # under 3 chars would shred ordinary words

    def test_note(self):
        n = R.scrub_note("mail me@x.org, see /storage/games/a.3ds and C:\\Users\\k\\a.cia token " + "a" * 40 + " " + "x" * 600)
        for s in ("me@x.org", "/storage/games", "C:\\Users", "a.cia", "a" * 40):
            self.assertNotIn(s, n)
        self.assertLessEqual(len(n), 500)

    def test_empty_inputs(self):
        self.assertEqual(R.scrub(""), "")
        self.assertEqual(R.scrub_note("   "), "")


class NameLists(unittest.TestCase):
    """The lists of names a report removes from every log line: the library's titles and the Wi-Fi networks."""

    @staticmethod
    def nmcli(connections, scan):
        """A fake `nmcli -t`: the saved connections for `connection show`, the scan for `device wifi list`."""
        def run(argv, **kw):
            out = connections if "connection" in argv else scan
            return type("P", (), {"stdout": out})()
        return run

    def test_wifi_names_come_from_saved_and_visible_networks(self):
        names = R.wifi_names(self.nmcli("Home:802-11-wireless\nWired connection 1:802-3-ethernet\n", "Cafe\nHome\n\n"))
        self.assertEqual(names, ["Cafe", "Home", "Wired connection 1"])

    def test_wifi_name_with_a_colon_or_a_backslash_is_unescaped_so_the_scrubber_finds_it(self):
        """nmcli -t writes `:` and `\\` escaped; the report must scrub the real name, not the escaped one."""
        run = self.nmcli("Net\\:Two:802-11-wireless\nBack\\\\slash:802-11-wireless\n", "Net\\:Two\nBack\\\\slash\n")
        names = R.wifi_names(run)
        self.assertEqual(names, ["Back\\slash", "Net:Two"])
        t = R.scrub("joined Net:Two then Back\\slash", ssids=names)
        self.assertNotIn("Net:Two", t)
        self.assertNotIn("Back\\slash", t)

    def test_no_nmcli_means_no_names(self):
        def run(argv, **kw):
            raise FileNotFoundError("nmcli")
        self.assertEqual(R.wifi_names(run), [])

    def test_games_names_walk_files_and_folders_without_extensions(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "ds", "Some Folder"))
            for f in ("ds/First Game.nds", "ds/Some Folder/Second Game.nds", "Third.3ds"):
                open(os.path.join(d, f), "w").close()
            names = R.games_names([d, os.path.join(d, "missing")])
        self.assertEqual(names, ["First Game", "Second Game", "Some Folder", "Third", "ds"])

    def test_games_names_stop_after_the_limit(self):
        with tempfile.TemporaryDirectory() as d:
            for i in range(50):
                open(os.path.join(d, "game%02d.nds" % i), "w").close()
            names = R.games_names([d], limit=10)
        self.assertTrue(10 < len(names) <= 50)

    def test_screens_come_from_the_device_file_and_are_empty_when_it_is_missing(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(R.load_screens(d, {"device": "RG DS"}), [])
            with open(os.path.join(d, "rg-ds.screens.toml"), "w") as f:
                f.write('[top]\noutput = "DSI-1"\n[bottom]\noutput = "DSI-2"\n')
            self.assertEqual(R.load_screens(d, {"device": "RG DS"}), [("top", "DSI-1"), ("bottom", "DSI-2")])
            with open(os.path.join(d, "rg-ds.screens.toml"), "w") as f:
                f.write("[top]\n")
            self.assertEqual(R.load_screens(d, {"device": "RG DS"}), [])
            with open(os.path.join(d, "rg-ds.screens.toml"), "w") as f:
                f.write("not = [toml")
            self.assertEqual(R.load_screens(d, {"device": "RG DS"}), [])


class ScrubRetroAchievements(unittest.TestCase):
    """docs/retroachievements.md: the RetroAchievements token and password never reach a bug report."""
    TOKEN = "ApiTokenXYZ123"

    def test_json_and_key_value_fields(self):
        t = R.scrub('{"user":"Tester","token":"%s"} password=hunter2hunter passwd: "abcd1234"' % self.TOKEN)
        for x in (self.TOKEN, "hunter2hunter", "abcd1234"):
            self.assertNotIn(x, t)
        self.assertIn("[secret]", t)

    def test_request_lines(self):
        t = R.scrub("POST https://retroachievements.org/dorequest.php r=awardachievement&u=Tester&t=%s&a=5501&h=1&m=3181caaa" % self.TOKEN)
        self.assertNotIn(self.TOKEN, t)
        self.assertNotIn("u=Tester", t)
        self.assertIn("a=5501", t)  # the achievement id is not a secret
        self.assertNotIn("Tester", R.scrub("r=login2&u=Tester&p=Pa%24%24w0rd"))
        self.assertNotIn("w0rd", R.scrub("r=login2&u=Tester&p=Pa%24%24w0rd"))
        self.assertEqual(R.scrub("x=1&t=abc other line"), "x=1&t=abc other line")  # only RetroAchievements request lines

    def test_exact_token_anywhere(self):
        t = R.scrub("opaque %s in the middle" % self.TOKEN, deny=[self.TOKEN])
        self.assertNotIn(self.TOKEN, t)
        self.assertIn("opaque", R.scrub_note("opaque", deny=[self.TOKEN]))
        self.assertNotIn(self.TOKEN, R.scrub_note("my token is %s ok" % self.TOKEN, deny=[self.TOKEN]))
        self.assertEqual(R.scrub("abc ab", deny=["ab"]), "abc ab")  # a short deny entry would match everywhere: ignored

    def test_secrets_come_from_the_token_file(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(R.ra_secrets(d), [])  # no file
            open(os.path.join(d, "token.json"), "w").write('{"user":"Tester","token":"%s"}\n' % self.TOKEN)
            self.assertEqual(R.ra_secrets(d), [self.TOKEN])
            open(os.path.join(d, "token.json"), "w").write("not json")
            self.assertEqual(R.ra_secrets(d), [])  # a broken file is "none", never an exception

    def test_bundle_has_no_token_even_when_a_log_has_it(self):
        with tempfile.TemporaryDirectory() as d:
            open(os.path.join(d, "token.json"), "w").write('{"user":"Tester","token":"%s"}\n' % self.TOKEN)
            g = Rig(self)
            g.r.deny = lambda: R.ra_secrets(d)
            g.r.journal = lambda u, n: "ra login ok, session %s for Tester\nr=awardachievement&u=Tester&t=zzzzzzzz&a=1\n" % self.TOKEN
            g.r.begin()
            z, _ = g.r.build("bug", "token %s" % self.TOKEN, True)
            zf = zipfile.ZipFile(io.BytesIO(z))
            for n in zf.namelist():
                self.assertNotIn(self.TOKEN.encode(), zf.read(n), n)
                self.assertNotIn(b"zzzzzzzz", zf.read(n), n)


def jpeg(n=100):
    return b"\xff\xd8" + b"x" * n


class Rig:
    def __init__(self, test, post=None, put=None, shots=True, names=(), ssids=()):
        self.tmp = tempfile.TemporaryDirectory()
        test.addCleanup(self.tmp.cleanup)
        self.dir = os.path.join(self.tmp.name, "reports")
        self.store = Store(os.path.join(self.tmp.name, "s.json"))
        self.sent = []
        self.net_down = False
        self.http = FakeHttp(self)
        self.clock = [time.time()]
        self.logdir = self.tmp.name
        open(os.path.join(self.tmp.name, "azahar.log"), "w").write(
            "line1\nLoading /storage/games/Hidden Game.3ds\nip 192.168.9.9\n" + "\n".join("l%d" % i for i in range(30)) + "\n")
        self.r = R.Reports(
            self.store, {"name": "RG DS", "device": "rgds"}, {"version": "1.2.3", "build": 7}, self.dir,
            units=["sysbridge", "kiosk"], files=[(os.path.join(self.tmp.name, "azahar.log"), "azahar_log.txt"),
                                                (os.path.join(self.tmp.name, "missing.log"), "melonds.log")],
            journal=lambda u, n: "journal %s secret-ssid 192.0.2.3\n" % u, grab=(lambda o, p: jpeg() if shots and not self.fail_grab else None),
            outputs=[("top", "DSI-2"), ("bottom", "DSI-1")], http=self.http, now=lambda: self.clock[0],
            names=lambda: list(names), ssids=lambda: list(ssids) + ["secret-ssid"], channel=lambda: "beta", mode=lambda: "3ds",
            url="https://x.supabase.co", key="anon-key", tail=20)
        self.fail_grab = False


class FakeHttp:
    """The hosted `diag-report` as the client sees it (REP9): begin -> signed part URLs, PUT per part, finish checks size and sha256 of every part.
    `calls` is [(method, url, headers, body-or-bytes)]; `status[step]` forces an answer for begin/status/finish/delete/put; `error` names it."""
    def __init__(self, rig):
        self.rig, self.calls, self.parts, self.status = rig, [], {}, {k: 200 for k in ("begin", "status", "finish", "delete", "put")}
        self.begun, self.open_code, self.finish_bad = {}, None, []

    def post_json(self, url, headers, body):
        self.calls.append(("POST", url, dict(headers), body))
        if self.rig.net_down:
            raise OSError("down")
        a = body["action"]
        st = self.status[a]
        if st != 200:
            return st, {"error": {429: "burst", 413: "quota_exceeded", 503: "busy_try_later", 400: "bad_request"}.get(st, "boom")}
        if a == "begin":
            if self.open_code and self.open_code != body["code"]:
                return 409, {"error": "pending_exists", "code": self.open_code}
            self.begun[body["code"]] = body
            self.open_code = body["code"]
            return 200, {"code": body["code"], "status": "pending", "expires_in": 7200,
                         "parts": [{"n": p["n"], "path": "pending/a/h/%s/part-%d" % (body["code"], p["n"]), "token": "tok%d" % p["n"]} for p in body["parts"]]}
        code = body.get("code")
        if a == "delete":
            self.begun.pop(code, None)
            self.open_code = None
            return 200, {"deleted": 1}
        b = self.begun[code]
        if a == "status":
            return 200, {"status": "pending", "parts": [{"n": p["n"], "bytes": p["bytes"], "present": ("pending/a/h/%s/part-%d" % (code, p["n"])) in self.parts} for p in b["parts"]],
                         "upload": [{"n": p["n"], "path": "pending/a/h/%s/part-%d" % (code, p["n"]), "token": "fresh%d" % p["n"]} for p in b["parts"]
                                    if ("pending/a/h/%s/part-%d" % (code, p["n"])) not in self.parts]}
        bad = []
        for p in b["parts"]:
            d = self.parts.get("pending/a/h/%s/part-%d" % (code, p["n"]))
            if d is None or len(d) != p["bytes"] or hashlib.sha256(d).hexdigest() != p["sha256"]:
                bad.append(p["n"])
        if self.finish_bad:
            n = self.finish_bad.pop(0)
            self.parts.pop("pending/a/h/%s/part-%d" % (code, n), None)
            bad.append(n)
        if bad:
            return 422, {"error": "parts_incomplete", "parts": bad}
        self.open_code = None
        return 200, {"status": "stored"}

    def put(self, url, headers, data):
        self.calls.append(("PUT", url, dict(headers), data))
        if self.rig.net_down:
            raise OSError("down")
        if self.status["put"] == 200:
            self.parts[url.split("/diag-reports/")[1].split("?")[0]] = data
        return self.status["put"]

    def posts(self, action):
        return [c[3] for c in self.calls if c[0] == "POST" and c[3]["action"] == action]

    def whole(self, code):
        """The stored file as the reviewer gets it: every part joined."""
        n = len(self.begun[code]["parts"])
        return b"".join(self.parts["pending/a/h/%s/part-%d" % (code, i)] for i in range(1, n + 1))


class Bundle(unittest.TestCase):
    def build(self, **kw):
        g = Rig(self)
        g.r.begin()
        z, meta = g.r.build("bug", "it broke at /storage/games/x.3ds", kw.get("shots", True))
        return g, zipfile.ZipFile(io.BytesIO(z)), meta

    def test_contents_and_manifest(self):
        g, z, meta = self.build()
        names = z.namelist()
        self.assertEqual(names[0], "manifest.json")
        for n in ("logs/journal-sysbridge.txt", "logs/journal-kiosk.txt", "logs/azahar_log.txt", "system/system.json", "settings/settings.json", "note.txt",
                  "moment/top.jpg", "moment/bottom.jpg"):
            self.assertIn(n, names)
        for n in ("device.json", "settings.json", "screenshots/top.jpg"):
            self.assertNotIn(n, names)                       # the v1 names are gone
        self.assertNotIn("logs/melonds.log", names)  # missing file skipped
        m = json.loads(z.read("manifest.json"))
        self.assertEqual((m["format"], m["version"], m["category"], m["app"]["name"]), ("kdreport", 2, "bug", "eternalos"))
        self.assertEqual(m["frontend"], {"id": "eternalos", "version": "1.2.3"})
        self.assertEqual([s["name"] for s in m["sections"]], ["logs", "system", "settings", "note", "moment"])   # the format's entry order
        self.assertEqual(set(m["consent"]["sections"]), {"logs", "system", "settings", "note", "moment"})
        self.assertEqual((m["consent"]["textVersion"], m["consent"]["upload"]), (R.CONSENT_TEXT_VERSION, True))
        self.assertRegex(meta["code"], CODE)
        d = json.loads(z.read("system/system.json"))
        self.assertEqual(d["schema"], "system.v1")
        self.assertEqual((d["eternalos"]["version"], d["eternalos"]["channel"], d["eternalos"]["model"], d["eternalos"]["mode"]), ("1.2.3", "beta", "RG DS", "3ds"))

    def test_manifest_matches_the_report_v2_shape(self):
        """The report-v2 manifest: same top-level key order, same row shape, same reason words."""
        g, z, _ = self.build()
        raw = z.read("manifest.json").decode()
        m = json.loads(raw)
        order = ["format", "version", "code", "created", "category", "app", "frontend", "device", "core", "game", "sections", "omitted", "repro", "crash", "redaction", "consent"]
        keys = list(m)
        self.assertEqual(keys, [k for k in order if k in m])              # a subsequence of the format's order, nothing else
        self.assertEqual(list(m["app"]), ["name", "version", "build", "flavour", "debug"])
        self.assertEqual(list(m["frontend"]), ["id", "version"])
        self.assertEqual(list(m["consent"]), ["sections", "textVersion", "upload"])
        self.assertEqual(list(m["redaction"]), ["salted", "rules"])
        self.assertEqual(list(m["repro"]), ["ready", "mode", "reasons", "firstFrame", "markFrame"])
        self.assertFalse(m["repro"]["ready"])
        self.assertIs(m["app"]["debug"], False)
        self.assertEqual((m["app"]["version"], m["app"]["build"], m["app"]["flavour"]), ("1.2.3", "7", "beta"))
        self.assertNotIn("game", m)                                       # no game section in EternalOS
        for s in m["sections"]:
            self.assertEqual(list(s), ["name", "entries", "bytes", "stored", "sha256", "codec", "on"])
            self.assertEqual((s["codec"], s["on"], s["bytes"], s["stored"]), ("none", True, s["bytes"], s["bytes"]))
            sha = hashlib.sha256()
            for n in s["entries"]:                                        # the builder's hash: each entry's name, then its bytes
                sha.update(n.encode())
                sha.update(z.read(n))
            self.assertEqual(s["sha256"], sha.hexdigest(), s["name"])
            self.assertEqual(s["bytes"], sum(len(z.read(n)) for n in s["entries"]))
        self.assertNotIn("\n", raw)                                       # one line of JSON

    def test_every_entry_is_stored_with_its_crc_in_the_local_header(self):
        g, z, _ = self.build()
        for i in z.infolist():
            self.assertEqual(i.compress_type, zipfile.ZIP_STORED, i.filename)
            self.assertEqual(i.flag_bits & 0x08, 0, i.filename)           # sizes and CRC written before the data, so a part is a plain byte range
            self.assertEqual(i.compress_size, i.file_size)

    def test_omitted_says_why(self):
        g, z, _ = self.build(shots=False)
        m = json.loads(z.read("manifest.json"))
        self.assertIn({"name": "moment", "reason": "user_off"}, m["omitted"])
        self.assertNotIn("moment", [s["name"] for s in m["sections"]])
        g = Rig(self, shots=False)
        g.r.begin()
        m = json.loads(zipfile.ZipFile(io.BytesIO(g.r.build("bug", "", True)[0])).read("manifest.json"))
        self.assertIn({"name": "moment", "reason": "unsupported"}, m["omitted"])     # asked for, no screen could be grabbed
        self.assertNotIn("note", [o["name"] for o in m["omitted"]])      # nothing written is not a section that was left out

    def test_nothing_private_leaks_into_any_file(self):
        g, z, _ = self.build()
        blob = b"".join(z.read(n) for n in z.namelist() if not n.endswith(".jpg")).decode()
        for s in ("Hidden Game", "/storage/games", "192.168.9.9", "192.0.2.3", "secret-ssid", ".3ds"):
            self.assertNotIn(s, blob)

    def test_log_tail_limit(self):
        g, z, _ = self.build()
        lines = z.read("logs/azahar_log.txt").decode().splitlines()
        self.assertEqual(len(lines), 20)
        self.assertEqual(lines[-1], "l29")

    def test_screenshots_off_or_failed(self):
        g, z, meta = self.build(shots=False)
        self.assertFalse([n for n in z.namelist() if n.endswith(".jpg")])
        self.assertNotIn("moment", json.loads(z.read("manifest.json"))["consent"]["sections"])
        g = Rig(self, shots=False)
        g.r.begin()
        z = zipfile.ZipFile(io.BytesIO(g.r.build("crash", "", True)[0]))
        self.assertFalse([n for n in z.namelist() if n.endswith(".jpg")])
        self.assertNotIn("note.txt", z.namelist())  # empty note: no file

    def test_size_cap_drops_pictures_first_then_trims_logs(self):
        g = Rig(self)
        g.r.begin()
        g.r.grab = lambda o, p: b"\xff\xd8" + os.urandom(5000)
        g.r.begin()
        g.r.max_bytes = 6000
        z = zipfile.ZipFile(io.BytesIO(g.r.build("bug", "n", True)[0]))
        self.assertFalse([n for n in z.namelist() if n.endswith(".jpg")])
        self.assertIn("logs/journal-sysbridge.txt", z.namelist())
        m = json.loads(z.read("manifest.json"))
        self.assertIn({"name": "moment", "reason": "too_big"}, m["omitted"])
        g.r.journal = lambda u, n: "x" * 3000 + "\n"
        g.r.max_bytes = 4000                                                # now the logs themselves are over: they are cut to their newest end
        data = g.r.build("bug", "n", True)[0]
        self.assertLessEqual(len(data), 4000)
        with self.assertRaises(ValueError):
            g.r.max_bytes = 100
            g.r.build("bug", "n", True)                                   # nothing left to drop: too_big, never a half report

    def test_section_caps(self):
        g = Rig(self)
        self.assertEqual(g.r.caps, {"logs": 8 << 20, "crash": 2 << 20, "moment": 2 << 20, "system": 256 << 10, "settings": 256 << 10, "note": 64 << 10})
        self.assertEqual(R.MAX_BYTES, 64 << 20)
        g.r.caps = dict(g.r.caps, logs=500, moment=150)
        g.r.begin()
        z = zipfile.ZipFile(io.BytesIO(g.r.build("bug", "n", True)[0]))
        self.assertLessEqual(sum(len(z.read(n)) for n in z.namelist() if n.startswith("logs/")), 500)
        self.assertEqual(z.read("logs/azahar_log.txt").decode().splitlines()[-1], "l29")      # the cut keeps the newest end
        self.assertFalse([n for n in z.namelist() if n.startswith("moment/")])                 # pictures over their cap go whole
        self.assertIn({"name": "moment", "reason": "too_big"}, json.loads(z.read("manifest.json"))["omitted"])
        g.r.caps = dict(g.r.caps, system=10)
        with self.assertRaises(ValueError):
            g.r.build("bug", "n", False)                                  # system, settings and the rest never drop

    def test_screenshots_taken_at_begin_not_at_send(self):
        g = Rig(self)
        g.r.begin()
        g.r.grab = lambda o, p: b"\xff\xd8NEW"
        z = zipfile.ZipFile(io.BytesIO(g.r.build("bug", "", True)[0]))
        self.assertNotIn(b"NEW", z.read("moment/top.jpg"))


class Guard(unittest.TestCase):
    """`system` and `settings` pass the guard: a string of a denylist shape is written as <removed> (the format's ReportGuard)."""
    SHAPES = ["/home/kiosk/x", "/storage/games/a.3ds", "C:\\Users\\k\\a", "me@x.org", "content://acc/doc", "https://x.example/p", "a4:5e:60:12:34:56",
              "192.168.1.5", "0123456789abcdef0123456789abcdef01234567", "x" * 40, "123e4567-e89b-12d3-a456-426614174000"]

    def test_denylist_shapes_become_removed(self):
        for s in self.SHAPES:
            self.assertEqual(R.guard_value(s), "<removed>", s)

    def test_plain_values_stay(self):
        for s in ("RG DS", "1.2.3", "beta", "3ds", "dsi", "12", "Wi-Fi", ""):
            self.assertEqual(R.guard_value(s), s)

    def test_walks_nested_json_and_keys_that_name_secrets(self):
        out = R.guard({"a": ["ok", "/etc/passwd"], "b": {"serial": "ABC123", "model": "RG DS", "ssid": "Home", "n": 3, "f": True}})
        self.assertEqual(out, {"a": ["ok", "<removed>"], "b": {"serial": "<removed>", "model": "RG DS", "ssid": "<removed>", "n": 3, "f": True}})
        self.assertEqual(R.guard_findings(out), [])
        self.assertEqual(R.guard_findings({"x": "/etc/passwd", "y": ["me@x.org"]}), ["x", "y[0]"])

    def test_planted_values_never_reach_system_or_settings(self):
        g = Rig(self)
        g.r.profile = {"name": "Kyle's RG DS /storage/x", "device": "rgds"}
        g.r.release = {"version": "1.2.3", "build": 7}
        g.r.channel = lambda: "me@x.org"
        g.store.values["user.nickname"] = "Kyle"
        g.store.values["user.birthday"] = 19900101
        z = zipfile.ZipFile(io.BytesIO(g.r.build("bug", "", False)[0]))
        blob = (z.read("system/system.json") + z.read("settings/settings.json")).decode()
        for s in ("/storage/x", "me@x.org", "user.nickname", "user.birthday", "19900101"):
            self.assertNotIn(s, blob)
        self.assertEqual(R.guard_findings(json.loads(z.read("system/system.json"))), [])
        s = json.loads(z.read("settings/settings.json"))
        self.assertEqual(s["schema"], "settings.v1")
        self.assertIn("audio.volume", s["eternalos"])
        self.assertNotIn("reports.auto", s["eternalos"])                   # a string setting: name only, no value
        self.assertIn("reports.auto", s["keys"])


class InstallId(unittest.TestCase):
    B64 = re.compile(r"^[A-Za-z0-9+/]{22}==$")

    def test_random_stable_and_regenerated_when_bad(self):
        g = Rig(self)
        a = g.r.install_id()
        self.assertRegex(a, self.B64)                                       # 16 random bytes, standard padded base64: what the function accepts
        self.assertEqual(len(base64.b64decode(a)), 16)
        self.assertEqual(g.r.install_id(), a)
        open(os.path.join(g.dir, "install-id"), "w").write("not-an-id")
        b = g.r.install_id()
        self.assertRegex(b, self.B64)
        self.assertNotEqual(a, b)
        self.assertEqual(oct(os.stat(os.path.join(g.dir, "install-id")).st_mode & 0o777), "0o600")

    def test_an_existing_uuid_id_keeps_its_bytes(self):
        g = Rig(self)
        os.makedirs(g.dir)
        u = "123e4567-e89b-42d3-a456-426614174000"
        open(os.path.join(g.dir, "install-id"), "w").write(u)
        a = g.r.install_id()
        self.assertRegex(a, self.B64)
        self.assertEqual(base64.b64decode(a), bytes.fromhex(u.replace("-", "")))   # the same install, in the function's format
        self.assertEqual(open(os.path.join(g.dir, "install-id")).read().strip(), a)
        self.assertEqual(g.r.install_id(), a)


class Upload(unittest.TestCase):
    def test_request_sequence_and_shape(self):
        g = Rig(self)
        g.r.begin()
        out = g.r.send("crash", "note here", True)
        self.assertEqual(out["state"], "sent")
        self.assertRegex(out["code"], CODE)
        beg, put, fin = g.http.calls
        self.assertEqual(beg[1], "https://x.supabase.co/functions/v1/diag-report")
        for c in (beg, fin):
            self.assertEqual(c[2]["apikey"], "anon-key")
            self.assertEqual(c[2]["authorization"], "Bearer anon-key")
            self.assertEqual(c[2]["x-install-id"], g.r.install_id())
            self.assertEqual(c[2]["user-agent"], "eternalos-reporter/1.2.3")      # generic: product and version only
        b = beg[3]
        self.assertEqual(list(b)[0], "action")
        self.assertEqual(b["action"], "begin")
        self.assertEqual((b["code"], b["category"]), (out["code"], "crash"))
        self.assertEqual(b["app"], {"version": "1.2.3", "build_type": "beta", "frontend": "eternalos", "core": "", "device_model": "RG DS", "state_core": "", "repro_ready": False})
        self.assertEqual(b["consent"], {"textVersion": R.CONSENT_TEXT_VERSION})
        self.assertEqual(sorted(b["sections"]), ["logs", "moment", "note", "settings", "system"])
        self.assertNotIn("note", b)                                           # the user's note travels inside the file only
        self.assertNotIn("install_id", b)                                     # the id is a header, never the body
        data = g.http.whole(out["code"])
        self.assertEqual((b["bytes"], b["sha256"]), (len(data), hashlib.sha256(data).hexdigest()))
        self.assertEqual(data[:4], b"PK\x03\x04")
        self.assertEqual([p["n"] for p in b["parts"]], [1])
        self.assertEqual((b["parts"][0]["bytes"], b["parts"][0]["sha256"], b["parts"][0]["trim"]), (len(data), hashlib.sha256(data).hexdigest(), False))
        self.assertEqual(put[0], "PUT")
        self.assertEqual(put[1], "https://x.supabase.co/storage/v1/object/upload/sign/diag-reports/pending/a/h/%s/part-1?token=tok1" % out["code"])
        self.assertEqual(put[2]["content-type"], "application/octet-stream")
        self.assertEqual(put[2]["apikey"], "anon-key")
        self.assertNotIn("x-install-id", put[2])                              # the signed URL is the credential
        self.assertNotIn("authorization", put[2])
        self.assertEqual(fin[3], {"action": "finish", "code": out["code"]})
        self.assertFalse(os.path.isdir(os.path.join(g.dir, "queue")) and os.listdir(os.path.join(g.dir, "queue")))  # sent: nothing kept

    def test_big_report_goes_in_parts_of_at_most_8_mib(self):
        g = Rig(self)
        data = b"PK\x03\x04" + os.urandom(20 * 1024 * 1024 + 5)
        meta = {"code": "KR-AAAA-BBBB", "category": "bug", "sections": ["logs"], "app_version": "eternalos 1.2.3", "device_model": "RG DS", "build_type": "beta"}
        self.assertEqual(g.r.upload(data, meta), "KR-AAAA-BBBB")
        b = g.http.posts("begin")[0]
        self.assertEqual([p["bytes"] for p in b["parts"]], [8 << 20, 8 << 20, len(data) - (16 << 20)])
        self.assertEqual([p["n"] for p in b["parts"]], [1, 2, 3])
        self.assertEqual(g.http.whole("KR-AAAA-BBBB"), data)
        self.assertEqual(len([c for c in g.http.calls if c[0] == "PUT"]), 3)

    def test_part_plan_limits(self):
        self.assertEqual(R.PART_BYTES, 8 << 20)
        self.assertEqual((R.MAX_PARTS, R.MAX_BYTES), (64, 64 << 20))
        self.assertEqual([p["bytes"] for p in R.plan_parts(b"x" * 10, part=4)], [4, 4, 2])
        with self.assertRaises(ValueError):
            R.plan_parts(b"x" * 10, part=4, max_parts=2)

    def test_a_part_the_function_says_is_bad_is_sent_again(self):
        g = Rig(self)
        g.http.finish_bad = [1]                                               # the hash did not match: the function removed the part and says so
        g.r.begin()
        out = g.r.send("bug", "", False)
        self.assertEqual(out["state"], "sent")
        self.assertEqual(len([c for c in g.http.calls if c[0] == "PUT"]), 2)
        self.assertEqual(len(g.http.posts("finish")), 2)
        self.assertTrue(g.http.calls[-3][3]["action"] == "status")           # fresh URLs for what is missing
        self.assertIn("token=fresh1", [c[1] for c in g.http.calls if c[0] == "PUT"][-1])

    def test_an_open_upload_of_ours_is_deleted_then_begin_repeats(self):
        g = Rig(self)
        g.http.open_code = "KR-ZZZZ-ZZZZ"
        g.r.begin()
        out = g.r.send("bug", "", False)
        self.assertEqual(out["state"], "sent")
        self.assertEqual([b["action"] for b in (c[3] for c in g.http.calls if c[0] == "POST")][:3], ["begin", "delete", "begin"])
        self.assertEqual(g.http.posts("delete")[0]["code"], "KR-ZZZZ-ZZZZ")

    def test_only_https_or_a_loopback_http(self):
        for bad in ("http://example.com", "ftp://x", "x.example", "", "http://127.0.0.1.evil.com"):
            g = Rig(self)
            g.r.url = bad
            g.r.begin()
            self.assertEqual(g.r.send("bug", "", False)["state"], "refused", bad)
            self.assertEqual(g.http.calls, [], bad)                           # nothing leaves
        g = Rig(self)
        g.r.url = "http://127.0.0.1:54321"
        g.r.begin()
        self.assertEqual(g.r.send("bug", "", False)["state"], "sent")

    def test_plain_http_to_another_host_only_when_the_test_image_says_so(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "report.json")
            open(p, "w").write('{"url": "http://10.0.2.2:18099", "key": ""}')
            self.assertFalse(R.read_config(p)["allow_http"])
            open(p, "w").write('{"url": "http://10.0.2.2:18099", "key": "", "allow_http": true}')
            self.assertTrue(R.read_config(p)["allow_http"])
            self.assertFalse(R.read_config(os.path.join(d, "none.json"))["allow_http"])
        g = Rig(self)
        g.r.url, g.r.allow_http = "http://10.0.2.2:18099", True
        g.r.begin()
        self.assertEqual(g.r.send("bug", "", False)["state"], "sent")

    def test_missing_endpoint_config_refuses_and_nothing_leaves(self):
        for url, key in (("", "anon-key"), ("https://x.supabase.co", "")):
            g = Rig(self)
            g.r.url, g.r.key = url, key
            g.r.begin()
            self.assertEqual(g.r.send("bug", "", False)["state"], "refused", (url, key))
            self.assertEqual(g.http.calls, [])
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(R.read_config(os.path.join(d, "none.json"))["url"], "")
            self.assertEqual(R.read_config(os.path.join(d, "none.json"))["key"], "")

    def test_offline_queues_then_flush_sends(self):
        g = Rig(self)
        g.net_down = True
        g.r.begin()
        out = g.r.send("bug", "n", False)
        self.assertEqual(out["state"], "queued")
        self.assertEqual(g.r.status()["queued"], 1)
        self.assertEqual(g.r.flush(), 0)  # still down: stays
        self.assertEqual(g.r.status()["queued"], 1)
        g.net_down = False
        self.assertEqual(g.r.flush(), 1)
        self.assertEqual(g.r.status()["queued"], 0)
        self.assertEqual([c[3]["action"] for c in g.http.calls if c[0] == "POST"][-2:], ["begin", "finish"])

    def test_replies_map_to_the_applets_texts(self):
        """Over today's limit, a burst, a busy service, any 5xx: kept, "Saved. It will be sent when Wi-Fi is on."; a refusal: "The report was not accepted (...)"."""
        for st, state, left in ((500, "queued", 1), (429, "queued", 1), (413, "queued", 1), (503, "queued", 1), (400, "refused", 0), (404, "refused", 0)):
            g = Rig(self)
            g.http.status["begin"] = st
            g.r.begin()
            out = g.r.send("bug", "", False)
            self.assertEqual(out["state"], state, st)
            self.assertEqual(g.r.status()["queued"], left, st)
            if state == "queued":
                self.assertIn("It will be sent when Wi-Fi is on", out["message"])
            else:
                self.assertEqual(out["message"], "The report was not accepted (bad_request).") if st == 400 else self.assertIn("not accepted", out["message"])

    def test_a_consent_that_is_missing_is_refused_not_queued(self):
        g = Rig(self)
        orig = g.http.post_json
        g.http.post_json = lambda u, h, b: (400, {"error": "consent_required"}) if b["action"] == "begin" else orig(u, h, b)
        g.r.begin()
        out = g.r.send("bug", "", False)
        self.assertEqual((out["state"], out["message"]), ("refused", "The report was not accepted (consent_required)."))

    def test_failed_put_or_finish_keeps_it_queued(self):
        for step in ("put", "finish"):
            g = Rig(self)
            g.http.status[step] = 503
            g.r.begin()
            self.assertEqual(g.r.send("bug", "", False)["state"], "queued", step)

    def test_a_queued_report_resumes_with_the_same_code(self):
        g = Rig(self)
        g.http.status["put"] = 503
        g.r.begin()
        out = g.r.send("bug", "", False)
        self.assertEqual(out["state"], "queued")
        g.http.status["put"] = 200
        self.assertEqual(g.r.flush(), 1)
        self.assertEqual([b["code"] for b in g.http.posts("begin")], [out["code"]] * 2)     # the function hands the missing parts' URLs back for a repeated code

    def test_session_state_resets_after_send(self):
        g = Rig(self)
        g.r.begin()
        g.r.send("bug", "", True)
        self.assertFalse(os.path.exists(os.path.join(g.dir, "shots", "top.jpg")))

    def test_automatic_reports_tag_the_begin_and_map_categories(self):
        g = Rig(self)
        auto = {"kind": "error", "signature": "firstboot:install:step_failed", "count": 2, "summary": "s", "backtrace": "", "logs": {"journal-kiosk.txt": "x\n"},
                "record": {"kind": "error", "process": "firstboot", "step": "install"}}
        data, meta = g.r.build("error", "", False, "3ds", auto=auto)
        self.assertEqual(meta["category"], "other")                         # the function's category list has no `error`
        self.assertEqual(meta["kind"], "error")
        self.assertEqual(g.r.deliver(data, meta)["state"], "sent")
        b = g.http.posts("begin")[0]
        self.assertEqual((b["category"], b["note"]), ("other", "auto:error"))
        self.assertIn("crash", b["sections"])
        self.assertEqual(b["consent"], {"textVersion": R.CONSENT_TEXT_VERSION_AUTO})
        m = json.loads(zipfile.ZipFile(io.BytesIO(data)).read("manifest.json"))
        self.assertEqual(m["crash"], {"kind": "error", "process": "firstboot", "signal": "", "signature": "firstboot:install:step_failed", "count": 2})
        self.assertEqual(m["category"], "other")


class StubServer(unittest.TestCase):
    """The whole sequence over real HTTP against a local stub of `diag-report` (stdlib http.server): headers, bodies, signed PUTs, reply codes."""
    @classmethod
    def setUpClass(cls):
        import http.server
        import threading
        cls.log, cls.parts, cls.mode = [], {}, {"begin": (200, None)}
        outer = cls

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def reply(self, st, obj):
                raw = json.dumps(obj).encode()
                self.send_response(st)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["content-length"])))
                outer.log.append(("POST", self.path, {k.lower(): v for k, v in self.headers.items()}, body))
                st, err = outer.mode.get(body["action"], (200, None))
                if st != 200:
                    return self.reply(st, {"error": err})
                if body["action"] == "begin":
                    outer.begun = body
                    return self.reply(200, {"code": body["code"], "status": "pending", "parts": [
                        {"n": p["n"], "path": "pending/a/h/%s/part-%d" % (body["code"], p["n"]), "token": "t k+%d" % p["n"]} for p in body["parts"]]})
                return self.reply(200, {"status": "stored"})

            def do_PUT(self):
                data = self.rfile.read(int(self.headers["content-length"]))
                outer.log.append(("PUT", self.path, {k.lower(): v for k, v in self.headers.items()}, len(data)))
                outer.parts[self.path] = data
                self.reply(200, {})

        cls.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.url = "http://127.0.0.1:%d" % cls.srv.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def setUp(self):
        type(self).log.clear()
        type(self).parts.clear()
        type(self).mode = {}

    def rig(self):
        g = Rig(self)
        g.r.http = R.UrlHttp(timeout=5)
        g.r.url = self.url
        return g

    def test_the_real_transport_speaks_the_protocol(self):
        g = self.rig()
        g.r.begin()
        out = g.r.send("bug", "hello", True)
        self.assertEqual(out["state"], "sent", out)
        beg, put, fin = self.log
        self.assertEqual(beg[1], "/functions/v1/diag-report")
        self.assertEqual(beg[2]["x-install-id"], g.r.install_id())
        self.assertEqual(beg[2]["apikey"], "anon-key")
        self.assertEqual(beg[2]["user-agent"], "eternalos-reporter/1.2.3")
        self.assertEqual(beg[2]["content-type"], "application/json")
        self.assertEqual(put[1], "/storage/v1/object/upload/sign/diag-reports/pending/a/h/%s/part-1?token=t%%20k%%2B1" % out["code"])   # the token is form-encoded
        self.assertEqual(put[2]["user-agent"], "eternalos-reporter/1.2.3")
        self.assertNotIn("x-install-id", put[2])
        self.assertEqual(fin[3]["action"], "finish")
        data = next(iter(self.parts.values()))
        self.assertEqual(hashlib.sha256(data).hexdigest(), beg[3]["sha256"])
        self.assertEqual(zipfile.ZipFile(io.BytesIO(data)).namelist()[0], "manifest.json")

    def test_reply_codes_over_the_wire(self):
        for st, err, state in ((429, "burst", "queued"), (413, "quota_exceeded", "queued"), (503, "busy_try_later", "queued"), (400, "bad_file", "refused")):
            type(self).mode = {"begin": (st, err)}
            g = self.rig()
            g.r.begin()
            self.assertEqual(g.r.send("bug", "", False)["state"], state, st)

    def test_a_redirect_is_not_followed(self):
        type(self).mode = {"begin": (302, "moved")}
        g = self.rig()
        g.r.begin()
        self.assertEqual(g.r.send("bug", "", False)["state"], "refused")
        self.assertEqual(len(self.log), 1)

    def test_a_dead_port_is_offline(self):
        g = self.rig()
        g.r.url = "http://127.0.0.1:1"
        g.r.begin()
        self.assertEqual(g.r.send("bug", "", False)["state"], "queued")


class QueueCleanup(unittest.TestCase):
    """Destructive: written before the code. Only well-formed report files in the queue dir may ever go."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.q = os.path.join(self.tmp.name, "queue")
        os.makedirs(self.q)

    def put(self, name, age_days=0, size=10, now=1_800_000_000):
        p = os.path.join(self.q, name)
        open(p, "wb").write(b"x" * size)
        os.utime(p, (now - age_days * 86400, now - age_days * 86400))
        return p

    def test_empty_missing_or_blank_dir_is_a_noop(self):
        self.assertEqual(R.prune_queue(self.q, 1_800_000_000), [])
        self.assertEqual(R.prune_queue(os.path.join(self.tmp.name, "nope"), 1_800_000_000), [])
        self.assertEqual(R.prune_queue("", 1_800_000_000), [])
        self.assertEqual(R.prune_queue(None, 1_800_000_000), [])

    def test_old_reports_go_new_stay(self):
        self.put("KR-AAAA-BBBB.zip", 40)
        self.put("KR-AAAA-BBBB.json", 40)
        self.put("KR-CCCC-DDDD.zip", 1)
        gone = R.prune_queue(self.q, 1_800_000_000)
        self.assertEqual(sorted(os.path.basename(g) for g in gone), ["KR-AAAA-BBBB.json", "KR-AAAA-BBBB.zip"])
        self.assertEqual(os.listdir(self.q), ["KR-CCCC-DDDD.zip"])

    def test_never_touches_other_files_or_dirs_or_symlinks(self):
        keep = ["notes.txt", "KR-aaaa-bbbb.zip", "KR-AAAA-BBBB.zip.bak", "..zip", "KR-AAAA-BBBB.zip.x"]
        for k in keep:
            self.put(k, 400)
        os.makedirs(os.path.join(self.q, "KR-EEEE-FFFF.zip"))  # a directory with a report name
        target = os.path.join(self.tmp.name, "precious")
        open(target, "w").write("keep me")
        os.symlink(target, os.path.join(self.q, "KR-GGGG-HHHH.zip"))
        os.utime(target, (0, 0))
        R.prune_queue(self.q, 1_800_000_000)
        self.assertEqual(sorted(os.listdir(self.q)), sorted(keep + ["KR-EEEE-FFFF.zip", "KR-GGGG-HHHH.zip"]))
        self.assertEqual(open(target).read(), "keep me")

    def test_count_cap_keeps_newest(self):
        for i, c in enumerate("ABCDEFG"):
            self.put("KR-%s%s%s%s-%s%s%s%s.zip" % ((c,) * 8), age_days=7 - i)
        R.prune_queue(self.q, 1_800_000_000, max_items=3)
        self.assertEqual(sorted(os.listdir(self.q)), ["KR-EEEE-EEEE.zip", "KR-FFFF-FFFF.zip", "KR-GGGG-GGGG.zip"])

    def test_byte_cap(self):
        self.put("KR-AAAA-AAAA.zip", 3, size=600)
        self.put("KR-BBBB-BBBB.zip", 2, size=600)
        self.put("KR-CCCC-CCCC.zip", 1, size=600)
        R.prune_queue(self.q, 1_800_000_000, max_bytes=1300)
        self.assertEqual(sorted(os.listdir(self.q)), ["KR-BBBB-BBBB.zip", "KR-CCCC-CCCC.zip"])

    def test_part_files_of_a_dead_write_go(self):
        self.put("KR-AAAA-BBBB.zip.part", 2)
        self.assertEqual(len(R.prune_queue(self.q, 1_800_000_000)), 1)

    def test_orphan_json_removed(self):
        self.put("KR-AAAA-BBBB.json", 0)
        self.assertEqual(len(R.prune_queue(self.q, 1_800_000_000)), 1)


class Commands(unittest.TestCase):
    def setUp(self):
        self.g = Rig(self)
        self.b = Bridge(FakeWifi({}), store=self.g.store, reports=self.g.r)

    def call(self, cmd, **kw):
        r = self.b.handle(dict(cmd=cmd, **kw))
        return r

    def test_flow(self):
        self.assertEqual(self.call("report.status")["category"], "bug")
        self.assertEqual(self.call("report.category", category="crash")["category"], "crash")
        with self.assertRaises(Exception):
            self.call("report.category", category="nonsense")
        self.assertFalse(self.call("report.screenshots", enabled=False)["screenshots"])
        self.assertEqual(self.call("report.status")["screenshots"], False)
        self.assertEqual(self.call("report.begin")["shots"], 2)
        out = self.call("report.send", note="hi")
        self.assertEqual(out["state"], "sent")
        self.assertIn("KR-", out["message"])
        self.assertEqual(self.g.http.calls[0][3]["category"], "crash")
        self.assertNotIn("moment", self.g.http.calls[0][3]["sections"])

    def test_queued_message(self):
        self.g.net_down = True
        out = self.call("report.send", note="")
        self.assertEqual(out["state"], "queued")
        self.assertIn("Wi-Fi", out["message"])

    def test_flush_sends_what_waited_for_the_network_and_then_nothing(self):
        self.g.net_down = True
        self.assertEqual(self.call("report.send", note="")["state"], "queued")
        self.assertEqual(self.call("report.flush"), {"sent": 0})   # still offline: it stays queued
        self.g.net_down = False
        self.assertEqual(self.call("report.flush"), {"sent": 1})
        self.assertEqual(self.call("report.flush"), {"sent": 0})

    def test_without_the_reporter_every_report_command_says_so(self):
        b = Bridge(FakeWifi({}))
        for cmd in ("report.begin", "report.status", "report.category", "report.screenshots", "report.send", "report.flush"):
            with self.assertRaises(ValueError, msg=cmd) as e:
                b.handle({"cmd": cmd, "category": "bug", "enabled": True})
            self.assertEqual(str(e.exception), "report_unavailable")

    def test_report_page_in_schema(self):
        from schema import PAGES
        cmds = [r.get("cmd") for p in PAGES if p["id"] == "report" for r in p["rows"]]
        self.assertEqual(cmds, ["report.send", "report.category", "report.screenshots", "report.status"])


if __name__ == "__main__":
    unittest.main()
