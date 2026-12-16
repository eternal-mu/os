"""Bug reports (sysbridge/report.py): scrubbing, the bundle, the install id, the offline queue and its cleanup, the upload request shape
against a fake server, and the report.* commands."""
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
    def __init__(self, rig):
        self.rig, self.calls, self.uploads, self.status = rig, [], {}, {"prepare": 200, "finish": 200, "put": 200}

    def post_json(self, url, headers, body):
        self.calls.append(("POST", url, dict(headers), body))
        if self.rig.net_down:
            raise OSError("down")
        a = body["action"]
        st = self.status[a]
        if st != 200:
            return st, {"error": "rate_limited" if st == 429 else "bad_request"}
        if a == "prepare":
            return 200, {"code": body["code"], "path": "anon/%s/%s.zip" % (body["install_id"], body["code"]), "token": "tok", "expires_in": 600}
        return 200, {"status": "stored"}

    def put(self, url, headers, data):
        self.calls.append(("PUT", url, dict(headers), data))
        if self.rig.net_down:
            raise OSError("down")
        self.uploads[url] = data
        return self.status["put"]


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
        for n in ("logs/journal-sysbridge.txt", "logs/journal-kiosk.txt", "logs/azahar_log.txt", "device.json", "settings.json", "note.txt",
                  "screenshots/top.jpg", "screenshots/bottom.jpg"):
            self.assertIn(n, names)
        self.assertNotIn("logs/melonds.log", names)  # missing file skipped
        m = json.loads(z.read("manifest.json"))
        self.assertEqual((m["format"], m["category"], m["app"]["name"]), ("kdreport", "bug", "eternalos"))
        self.assertEqual(set(m["consent"]["sections"]), {"logs", "device", "settings", "note", "screenshots"})
        self.assertRegex(meta["code"], CODE)
        d = json.loads(z.read("device.json"))
        self.assertEqual((d["version"], d["channel"], d["model"], d["mode"]), ("1.2.3", "beta", "RG DS", "3ds"))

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
        self.assertNotIn("screenshots", json.loads(z.read("manifest.json"))["consent"]["sections"])
        g = Rig(self, shots=False)
        g.r.begin()
        z = zipfile.ZipFile(io.BytesIO(g.r.build("crash", "", True)[0]))
        self.assertFalse([n for n in z.namelist() if n.endswith(".jpg")])
        self.assertNotIn("note.txt", z.namelist())  # empty note: no file

    def test_size_cap_drops_screenshots_first(self):
        g = Rig(self)
        g.r.max_bytes = 3000
        g.r.grab = lambda o, p: b"\xff\xd8" + os.urandom(5000)
        g.r.begin()
        z = zipfile.ZipFile(io.BytesIO(g.r.build("bug", "n", True)[0]))
        self.assertFalse([n for n in z.namelist() if n.endswith(".jpg")])
        self.assertIn("logs/journal-sysbridge.txt", z.namelist())

    def test_screenshots_taken_at_begin_not_at_send(self):
        g = Rig(self)
        g.r.begin()
        g.r.grab = lambda o, p: b"\xff\xd8NEW"
        z = zipfile.ZipFile(io.BytesIO(g.r.build("bug", "", True)[0]))
        self.assertNotIn(b"NEW", z.read("screenshots/top.jpg"))


class InstallId(unittest.TestCase):
    def test_random_stable_and_regenerated_when_bad(self):
        g = Rig(self)
        a = g.r.install_id()
        self.assertRegex(a, UUID)
        self.assertEqual(g.r.install_id(), a)
        open(os.path.join(g.dir, "install-id"), "w").write("not-a-uuid")
        b = g.r.install_id()
        self.assertRegex(b, UUID)
        self.assertNotEqual(a, b)
        self.assertEqual(oct(os.stat(os.path.join(g.dir, "install-id")).st_mode & 0o777), "0o600")


class Upload(unittest.TestCase):
    def test_request_shape(self):
        g = Rig(self)
        g.r.begin()
        out = g.r.send("crash", "note here", True)
        self.assertEqual(out["state"], "sent")
        self.assertRegex(out["code"], CODE)
        pre, put, fin = g.http.calls
        self.assertEqual(pre[1], "https://x.supabase.co/functions/v1/diag-report")
        self.assertEqual(pre[2]["apikey"], "anon-key")
        b = pre[3]
        self.assertEqual(b["action"], "prepare")
        self.assertRegex(b["install_id"], UUID)
        self.assertEqual((b["category"], b["app_version"], b["device_model"], b["build_type"], b["note"]),
                         ("crash", "eternalos 1.2.3", "RG DS", "beta", "note here"))
        self.assertEqual(sorted(b["sections"]), ["device", "logs", "note", "screenshots", "settings"])
        data = put[3]
        self.assertEqual((b["size"], b["sha256"]), (len(data), hashlib.sha256(data).hexdigest()))
        self.assertEqual(data[:4], b"PK\x03\x04")
        self.assertEqual(put[0], "PUT")
        self.assertEqual(put[1], "https://x.supabase.co/storage/v1/object/upload/sign/diag-reports/anon/%s/%s.zip?token=tok" % (b["install_id"], out["code"]))
        self.assertEqual((put[2]["content-type"], put[2]["x-upsert"]), ("application/zip", "true"))
        self.assertEqual(fin[3], {"action": "finish", "install_id": b["install_id"], "code": out["code"]})
        self.assertFalse(os.path.isdir(os.path.join(g.dir, "queue")) and os.listdir(os.path.join(g.dir, "queue")))  # sent: nothing kept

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
        self.assertEqual([c[3]["action"] for c in g.http.calls if c[0] == "POST" and not g.net_down][-2:], ["prepare", "finish"])

    def test_server_5xx_queues_rate_limit_queues_bad_request_drops(self):
        for st, state, left in ((500, "queued", 1), (429, "queued", 1), (400, "refused", 0)):
            g = Rig(self)
            g.http.status["prepare"] = st
            g.r.begin()
            self.assertEqual(g.r.send("bug", "", False)["state"], state, st)
            self.assertEqual(g.r.status()["queued"], left, st)

    def test_failed_put_or_finish_keeps_it_queued(self):
        for step in ("put", "finish"):
            g = Rig(self)
            g.http.status[step] = 503
            g.r.begin()
            self.assertEqual(g.r.send("bug", "", False)["state"], "queued", step)

    def test_session_state_resets_after_send(self):
        g = Rig(self)
        g.r.begin()
        g.r.send("bug", "", True)
        self.assertFalse(os.path.exists(os.path.join(g.dir, "shots", "top.jpg")))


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
        self.assertNotIn("screenshots", self.g.http.calls[0][3]["sections"])

    def test_queued_message(self):
        self.g.net_down = True
        out = self.call("report.send", note="")
        self.assertEqual(out["state"], "queued")
        self.assertIn("Wi-Fi", out["message"])

    def test_report_page_in_schema(self):
        from schema import PAGES
        cmds = [r.get("cmd") for p in PAGES if p["id"] == "report" for r in p["rows"]]
        self.assertEqual(cmds, ["report.send", "report.category", "report.screenshots", "report.status"])


if __name__ == "__main__":
    unittest.main()
