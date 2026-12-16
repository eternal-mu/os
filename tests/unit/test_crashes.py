"""Crash and error reports (sysbridge/crashwatch.py, crashes.py): what counts as a crash, the spool, backtraces and signatures, the three consent
choices, the rate limits, scrubbing of everything that leaves, and the destructive parts (core files, the spool, the records folder, pstore):
only well-named files go, anything unexpected stays."""
import io
import json
import struct
import os
import stat
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "sysbridge"))
sys.path.insert(0, os.path.join(HERE, "..", ".."))
sys.path.insert(0, HERE)
import crashes as C  # noqa: E402
import crashwatch as W  # noqa: E402
import report as R  # noqa: E402
from backends import FakeWifi  # noqa: E402
from sysbridge import Bridge  # noqa: E402
from test_report import Rig  # noqa: E402

CORE = "core.azahar.1000.%s.%d.1700000000000000.zst"
BOOT = "0123456789abcdef0123456789abcdef"


class Classify(unittest.TestCase):
    def test_what_is_a_crash(self):
        self.assertEqual(W.classify(-11), ("SIGSEGV", None))
        self.assertEqual(W.classify(139), ("SIGSEGV", None))          # a shell's 128+11
        self.assertEqual(W.classify(-6), ("SIGABRT", None))
        self.assertEqual(W.classify(3), (None, 3))
        self.assertEqual(W.classify(1, ok=(0, 1)), None)             # a unit that expects 1
        for quiet in (0, -15, -2, -1, 143, 130):                       # exit 0, TERM, INT, HUP, shell TERM / INT
            self.assertIsNone(W.classify(quiet))

    def test_a_stop_we_asked_for_is_not_a_crash(self):
        self.assertIsNone(W.classify(-9, stopping=True))
        self.assertIsNone(W.classify(1, stopping=True))
        self.assertEqual(W.classify(-9), ("SIGKILL", None))           # an OOM kill is a fault
        self.assertEqual(W.classify(-11, stopping=True), ("SIGSEGV", None))


class Spool(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.sp = os.path.join(self.t.name, "spool")

    def events(self):
        return [json.load(open(os.path.join(self.sp, n))) for n in sorted(os.listdir(self.sp))]

    def test_run_records_a_signal_and_passes_the_code_on(self):
        rc = W.run("azahar", [sys.executable, "-c", "import os,signal;os.kill(os.getpid(),signal.SIGSEGV)"], spool=self.sp)
        self.assertEqual(rc, 139)
        ev, = self.events()
        self.assertEqual((ev["kind"], ev["process"], ev["signal"], ev["code"]), ("crash", "azahar", "SIGSEGV", None))
        self.assertIn(ev["mode"], ("3ds", "ds", "dsi"))
        self.assertIsInstance(ev["uptime_s"], int)
        self.assertIsInstance(ev["pid"], int)

    def test_run_exit_code_and_clean_exit(self):
        self.assertEqual(W.run("firstboot", [sys.executable, "-c", "raise SystemExit(3)"], spool=self.sp), 3)
        self.assertEqual(W.run("firstboot", [sys.executable, "-c", "pass"], spool=self.sp), 0)
        self.assertEqual(W.run("firstboot", [sys.executable, "-c", "raise SystemExit(1)"], ok=(0, 1), spool=self.sp), 1)
        evs = self.events()
        self.assertEqual([(e["process"], e["code"]) for e in evs], [("firstboot", 3)])

    def test_missing_binary_is_an_error_event(self):
        self.assertEqual(W.run("melonDS", ["/nonexistent/melonDS"], spool=self.sp), 127)
        ev, = self.events()
        self.assertEqual((ev["kind"], ev["error"]), ("error", "exec_failed"))

    def test_systemd_hook(self):
        self.assertIsNone(W.unit_end("sysbridge", {"SERVICE_RESULT": "success"}, self.sp))
        self.assertIsNone(W.unit_end("sysbridge", {"SERVICE_RESULT": "signal", "EXIT_CODE": "killed", "EXIT_STATUS": "TERM"}, self.sp))
        W.unit_end("sysbridge", {"SERVICE_RESULT": "core-dump", "EXIT_CODE": "dumped", "EXIT_STATUS": "SEGV", "MAINPID": "4242"}, self.sp)
        W.unit_end("eternalos-usbd", {"SERVICE_RESULT": "exit-code", "EXIT_CODE": "exited", "EXIT_STATUS": "2"}, self.sp)
        by = {e["process"]: e for e in self.events()}
        a, b = by["sysbridge"], by["usbd"]
        self.assertEqual((a["process"], a["signal"], a["pid"]), ("sysbridge", "SIGSEGV", 4242))
        self.assertEqual((b["process"], b["code"]), ("usbd", 2))

    def test_session_end_after_its_emulator_is_not_a_second_event(self):
        W.run("azahar", [sys.executable, "-c", "raise SystemExit(7)"], spool=self.sp)
        self.assertIsNone(W.unit_end("kiosk", {"SERVICE_RESULT": "exit-code", "EXIT_CODE": "exited", "EXIT_STATUS": "7"}, self.sp))
        self.assertEqual(len(self.events()), 1)

    def test_spool_is_bounded(self):
        for i in range(W.SPOOL_MAX + 10):
            W.record_error("sysbridge", "step", "io", spool=self.sp)
        self.assertEqual(len(os.listdir(self.sp)), W.SPOOL_MAX)

    def test_unreadable_spool_still_takes_events(self):
        """The spool is write-only for the kiosk user (drwx-wx-wt): listing it fails, the event must still land."""
        real = os.listdir
        def deny(path="."):
            if os.fspath(path) == self.sp:
                raise PermissionError(13, "denied")
            return real(path)
        os.listdir = deny
        try:
            p = W.write_event({"process": "azahar", "signal": "SIGABRT"}, spool=self.sp)
        finally:
            os.listdir = real
        self.assertIsNotNone(p)
        self.assertEqual(len(self.events()), 1)

    def test_recent_event_works_when_the_spool_can_not_be_listed(self):
        """kiosk.service's ExecStopPost runs as the kiosk user: the emulator's crash event must still suppress the session-end one without a listing."""
        real = os.listdir
        def deny(path="."):
            if os.fspath(path) == self.sp:
                raise PermissionError(13, "denied")
            return real(path)
        W.write_event({"process": "azahar", "signal": "SIGABRT"}, spool=self.sp)
        os.listdir = deny
        try:
            self.assertTrue(W.recent_event(spool=self.sp))
            self.assertFalse(W.recent_event(spool=self.sp, now=time.time() + 60))
        finally:
            os.listdir = real

    def test_a_stop_signal_that_arrives_just_after_the_child_died_is_still_a_stop(self):
        """systemctl stop kiosk signals the whole cgroup at once: the emulator can exit 255 (its display went) a moment before our own SIGTERM is handled."""
        import signal, threading
        old = signal.getsignal(signal.SIGTERM)
        t = threading.Timer(0.25, lambda: os.kill(os.getpid(), signal.SIGTERM))
        t.start()
        try:
            rc = W.run("azahar", [sys.executable, "-c", "import time; time.sleep(0.1); raise SystemExit(255)"], spool=self.sp)
        finally:
            t.cancel()
            signal.signal(signal.SIGTERM, old)
        self.assertEqual(rc, 255)
        self.assertEqual(os.listdir(self.sp) if os.path.isdir(self.sp) else [], [])

    def test_the_emulator_ending_while_the_kiosk_unit_stops_is_not_a_crash(self):
        """Azahar runs in the login session scope, so systemctl stop kiosk never signals crashwatch: the unit's own state says it is a stop."""
        old = W._unit_state
        try:
            W._unit_state = lambda unit: "deactivating"
            rc = W.run("azahar", [sys.executable, "-c", "raise SystemExit(255)"], spool=self.sp)
            self.assertEqual(rc, 255)
            self.assertEqual(os.listdir(self.sp) if os.path.isdir(self.sp) else [], [])
            W._unit_state = lambda unit: "active"
            W.run("azahar", [sys.executable, "-c", "raise SystemExit(255)"], spool=self.sp)
            self.assertEqual(len(self.events()), 1)
        finally:
            W._unit_state = old

    def test_error_fields_are_trimmed(self):
        W.record_error("x" * 100, "s" * 100, "c" * 100, "d" * 500, spool=self.sp)
        ev, = self.events()
        self.assertTrue(len(ev["process"]) <= 40 and len(ev["step"]) <= 60 and len(ev["error"]) <= 60 and len(ev["detail"]) <= 200)

    def test_watcher_never_raises(self):
        self.assertIsNone(W.write_event({"kind": "crash"}, "/proc/nope/spool"))
        self.assertEqual(W.main(["error"]), 0)
        self.assertEqual(W.main(["unit"]), 0)


BT = """           PID: 4242 (azahar)
       Message: Process 4242 (azahar) of user 1000 dumped core.
                Stack trace of thread 4242:
                #0  0x00007f1c2d1e4a10 GetPixel (libazahar.so + 0x2a10)
                #1  0x00007f1c2d1e5b20 Draw+0x44 (libazahar.so + 0x3b20)
                #2  0x000055a1d00c1111 main (azahar + 0x1111)
                #3  0x00007f1c2e000000 __libc_start_main (libc.so.6 + 0x2a000)
"""
KLOG = """Dec 16 10:00:01 duo kernel: azahar[4242]: unhandled exception: DABT (current EL), ESR 0x96000005 in libmali.so[7f1c20000000+1000]
Dec 16 10:00:01 duo kernel: other[1]: unrelated
"""


class Backtrace(unittest.TestCase):
    def test_parse_and_signature_are_stable_across_addresses(self):
        lines, fns = C.parse_backtrace(BT)
        self.assertEqual(len(lines), 4)
        self.assertEqual(fns, ["GetPixel", "Draw", "main"])
        other = BT.replace("0x00007f1c2d1e4a10", "0x00007fffffff0010").replace("4242", "5151")
        self.assertEqual(C.parse_backtrace(other)[1], fns)
        ev = {"kind": "crash", "process": "azahar", "signal": "SIGSEGV"}
        self.assertEqual(C.signature(ev, fns), "azahar:SIGSEGV:GetPixel>Draw>main")
        self.assertEqual(C.signature(ev), "azahar:SIGSEGV")
        self.assertEqual(C.signature({"kind": "error", "process": "firstboot", "step": "install", "error": "step_failed"}), "firstboot:install:step_failed")
        self.assertEqual(C.signature({"kind": "crash", "process": "usbd", "code": 2}), "usbd:exit2")

    def test_kernel_fault_line_is_the_fallback(self):
        lines, mods = C.kernel_fault(KLOG, "azahar", 4242)
        self.assertEqual(len(lines), 1)
        self.assertEqual(mods, ["libmali.so"])


def run_ok(out="", rc=0):
    return lambda argv, **kw: subprocess.CompletedProcess(argv, rc, out, "")


class Rig2(Rig):
    """The report rig plus a Crashes manager with its own spool, core folder and fake coredumpctl / kernel log."""
    def __init__(self, test, mode="ask", bt=BT, **kw):
        super().__init__(test, **kw)
        self.spool = os.path.join(self.tmp.name, "spool")
        self.cores = os.path.join(self.tmp.name, "cores")
        os.makedirs(self.cores)
        self.store.set("reports.auto", mode)
        self.r.release = {"version": "1.2.3", "build": 7}
        self.c = C.Crashes(self.r, self.store, spool=self.spool, core_dirs=(self.cores,), run=run_ok(bt, 0 if bt else 1), now=lambda: self.clock[0],
                           journal=lambda u, n: "journal %s secret-ssid 192.0.2.3 /storage/games/Hidden Game.3ds\n" % u, kernel_log=lambda: KLOG,
                           pstore=os.path.join(self.tmp.name, "pstore"), watchdog=os.path.join(self.tmp.name, "wdt"),
                           boot_log=os.path.join(self.tmp.name, "last-boot.log"))
        self.clock[0] = time.time()

    def crash(self, process="azahar", signal="SIGSEGV", pid=4242, age=60, **kw):
        ev = dict({"kind": "crash", "process": process, "signal": signal, "code": None, "pid": pid, "time": int(self.clock[0] - age),
                   "uptime_s": 99, "mode": "3ds"}, **kw)
        os.makedirs(self.spool, exist_ok=True)
        p = os.path.join(self.spool, "ev-%010d-%08x.json" % (self.clock[0] - age, abs(hash(json.dumps(ev, sort_keys=True))) % 2**32))
        json.dump(ev, open(p, "w"))
        return p

    def error(self, process="firstboot", step="install", error="step_failed"):
        W.record_error(process, step, error, spool=self.spool)


def zip_texts(data):
    z = zipfile.ZipFile(io.BytesIO(data))
    return {n: z.read(n).decode("utf-8", "replace") for n in z.namelist()}


class Policy(unittest.TestCase):
    def test_ask_keeps_the_record_and_it_is_complete(self):
        g = Rig2(self, "ask")
        g.crash()
        made = g.c.ingest()
        self.assertEqual(len(made), 1)
        self.assertEqual(g.http.calls, [])                                    # nothing sent
        w, = g.c.waiting()
        self.assertEqual((w["kind"], w["signature"]), ("crash", "azahar:SIGSEGV:GetPixel>Draw>main"))
        z = zip_texts(open(os.path.join(g.c.dir, w["code"] + ".zip"), "rb").read())
        man = json.loads(z["manifest.json"])
        self.assertEqual((man["category"], man["crash"]["kind"], man["crash"]["signature"], man["crash"]["count"]), ("crash", "crash", w["signature"], 1))
        self.assertEqual((man["format"], man["version"], man["frontend"]["id"]), ("kdreport", 2, "eternalos"))
        self.assertIn("crash/summary.txt", z)
        self.assertIn("GetPixel", z["crash/backtrace.txt"])
        self.assertIn("EternalOS 1.2.3 (build 7)", z["crash/summary.txt"])
        self.assertIn("Up for: 99 s", z["crash/summary.txt"])
        self.assertIn("Mode: 3ds", z["crash/summary.txt"])
        self.assertNotIn("screenshots/top.jpg", z)
        self.assertEqual(os.listdir(g.spool), [])                             # the event is consumed

    def test_log_lines_are_limited_and_scrubbed(self):
        g = Rig2(self, "ask", names=["Hidden Game"])
        open(os.path.join(g.logdir, "azahar.log"), "w").write("".join("l%d 192.168.1.%d\n" % (i, i % 250) for i in range(500)) + "Loading /storage/games/Hidden Game.3ds\n")
        g.r.files = [(os.path.join(g.logdir, "azahar.log"), "azahar_log.txt")]
        g.crash()
        g.c.ingest()
        w, = g.c.waiting()
        z = zip_texts(open(os.path.join(g.c.dir, w["code"] + ".zip"), "rb").read())
        self.assertEqual(len(z["logs/azahar_log.txt"].splitlines()), 300)
        blob = "\n".join(z.values())
        for secret in ("Hidden Game", "secret-ssid", "192.0.2.3", "192.168.1.", "/storage/games"):
            self.assertNotIn(secret, blob)

    def test_nothing_private_leaves_in_any_part_of_the_report(self):
        g = Rig2(self, "ask", names=["Hidden Game"], ssids=["Cafe Net"])
        g.c.run = run_ok(BT + "                #4 0x1 Load /storage/roms/Hidden Game.3ds aa:bb:cc:dd:ee:ff user@example.com Cafe Net\n")
        g.crash(detail="x")
        g.error("sysbridge", "games.install", "io")
        g.c.ingest()
        for w in g.c.waiting():
            blob = open(os.path.join(g.c.dir, w["code"] + ".zip"), "rb").read()
            blob += open(os.path.join(g.c.dir, w["code"] + ".txt"), "rb").read()
            texts = "\n".join(zip_texts(open(os.path.join(g.c.dir, w["code"] + ".zip"), "rb").read()).values()) + blob.decode("latin-1")
            for secret in ("Hidden Game", "Cafe Net", "aa:bb:cc:dd:ee:ff", "user@example.com", "192.0.2.3", "secret-ssid", "/storage/roms"):
                self.assertNotIn(secret, texts, secret)

    def test_ask_dedupes_by_signature_with_a_count(self):
        g = Rig2(self, "ask")
        for _ in range(3):
            g.crash(pid=4242 + _)
            g.c.ingest()
            g.clock[0] += 5
        w, = g.c.waiting()
        self.assertEqual(w["count"], 3)

    def test_never_keeps_only_the_newest_five(self):
        g = Rig2(self, "never")
        for i in range(8):
            g.crash(process="proc%d" % i)
            g.c.ingest()
            g.clock[0] += 5
        self.assertEqual(len(g.c.list()), 5)
        self.assertEqual(len([n for n in os.listdir(g.c.dir) if n.endswith(".zip")]), 5)
        self.assertEqual(g.http.calls, [])
        self.assertEqual([m["process"] if "process" in m else m["title"] for m in g.c.list()][0].split()[0], "proc7")

    def test_automatic_uploads_with_the_new_fields(self):
        g = Rig2(self, "automatic")
        g.crash()
        made = g.c.ingest()
        self.assertEqual(made[0]["state"], "sent")
        prep = [c for c in g.http.calls if c[0] == "POST" and c[3]["action"] == "begin"][0][3]
        self.assertEqual((prep["category"], prep["note"]), ("crash", "auto:crash"))
        self.assertEqual(prep["consent"], {"textVersion": R.CONSENT_TEXT_VERSION_AUTO})
        self.assertEqual(prep["app"]["frontend"], "eternalos")
        man = json.loads(zip_texts(g.http.whole(prep["code"]))["manifest.json"])
        self.assertEqual((man["crash"]["kind"], man["crash"]["signature"], man["crash"]["count"]), ("crash", "azahar:SIGSEGV:GetPixel>Draw>main", 1))
        self.assertEqual(g.c.waiting(), [])
        self.assertEqual(g.c.list()[0]["state"], "sent")                      # the summary stays readable

    def test_user_reports_say_user(self):
        g = Rig2(self)
        g.r.send("bug", "hi", shots=False)
        prep = [c for c in g.http.calls if c[0] == "POST" and c[3]["action"] == "begin"][0][3]
        self.assertNotIn("note", prep)                                       # a user report carries no auto tag
        self.assertNotIn("crash", json.loads(zip_texts(g.http.whole(prep["code"]))["manifest.json"]))

    def test_one_upload_per_signature_per_day_then_counted(self):
        g = Rig2(self, "automatic")
        for _ in range(3):
            g.crash(pid=100 + _)
            g.c.ingest()
            g.clock[0] += 60
        self.assertEqual(len([c for c in g.http.calls if c[0] == "POST" and c[3]["action"] == "begin"]), 1)
        g.clock[0] += 86400
        g.crash(pid=999)
        g.c.ingest()
        preps = [c[3] for c in g.http.calls if c[0] == "POST" and c[3]["action"] == "begin"]
        self.assertEqual(len(preps), 2)
        self.assertEqual(json.loads(zip_texts(g.http.whole(preps[1]["code"]))["manifest.json"])["crash"]["count"], 3)   # the two suppressed ones plus this one

    def test_at_most_ten_a_day(self):
        g = Rig2(self, "automatic")
        for i in range(14):
            g.crash(process="p%d" % i, pid=500 + i)
            g.c.ingest()
            g.clock[0] += 60
        self.assertEqual(len([c for c in g.http.calls if c[0] == "POST" and c[3]["action"] == "begin"]), 10)
        g.clock[0] += 86400
        g.crash(process="p13", pid=777)
        g.c.ingest()
        self.assertEqual(len([c for c in g.http.calls if c[0] == "POST" and c[3]["action"] == "begin"]), 11)

    def test_offline_automatic_goes_to_the_report_queue(self):
        g = Rig2(self, "automatic")
        g.net_down = True
        g.crash()
        self.assertEqual(g.c.ingest()[0]["state"], "queued")
        self.assertEqual(g.r.status()["queued"], 1)
        meta = json.load(open(os.path.join(g.r.queue_dir(), [n for n in os.listdir(g.r.queue_dir()) if n.endswith(".json")][0])))
        self.assertTrue(meta["auto"] and meta["kind"] == "crash")
        g.net_down = False
        self.assertEqual(g.r.flush(), 1)
        self.assertTrue([c for c in g.http.calls if c[0] == "POST" and c[3].get("note") == "auto:crash"])

    def test_error_event_is_an_error_report(self):
        g = Rig2(self, "ask")
        g.error("firstboot", "install", "step_failed")
        g.c.ingest()
        w, = g.c.waiting()
        self.assertEqual((w["kind"], w["signature"]), ("error", "firstboot:install:step_failed"))
        z = zip_texts(open(os.path.join(g.c.dir, w["code"] + ".zip"), "rb").read())
        self.assertEqual(json.loads(z["manifest.json"])["category"], "other")        # the function has no `error` category
        self.assertIn("Step: install", z["crash/summary.txt"])

    def test_no_backtrace_still_makes_a_report(self):
        g = Rig2(self, "ask", bt="")
        g.c.kernel_log = lambda: ""
        g.crash()
        g.c.ingest()
        w, = g.c.waiting()
        self.assertEqual(w["signature"], "azahar:SIGSEGV")

    def test_kernel_fault_line_stands_in_for_a_core(self):
        g = Rig2(self, "ask", bt="")
        g.crash()
        g.c.ingest()
        self.assertEqual(g.c.waiting()[0]["signature"], "azahar:SIGSEGV:libmali.so")

    def test_a_fresh_crash_waits_for_the_core_to_be_written(self):
        g = Rig2(self, "ask")
        g.c.run = run_ok("", 1)                      # coredumpctl does not list it yet
        g.crash(age=1)
        self.assertEqual(g.c.ingest(), [])
        self.assertEqual(len(os.listdir(g.spool)), 1)
        g.clock[0] += 10                              # past the settle time: take the summary without it
        self.assertEqual(len(g.c.ingest()), 1)

    def test_garbage_in_the_spool(self):
        g = Rig2(self, "ask")
        os.makedirs(g.spool)
        open(os.path.join(g.spool, "ev-0000000001-deadbeef.json"), "w").write("{not json")
        open(os.path.join(g.spool, "ev-0000000002-deadbeef.json"), "w").write(json.dumps({"kind": "other", "process": "x"}))
        open(os.path.join(g.spool, "notes.txt"), "w").write("mine")
        self.assertEqual(g.c.ingest(), [])
        self.assertEqual(os.listdir(g.spool), ["notes.txt"])                   # bad events go, a stray file stays


class Cores(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.d = self.t.name

    def touch(self, name, data=b"core"):
        p = os.path.join(self.d, name)
        open(p, "wb").write(data)
        return p

    def test_only_this_pids_core_goes(self):
        mine = self.touch(CORE % (BOOT, 4242))
        other = self.touch(CORE % (BOOT, 4243))
        hook = [self.touch("1700000000-azahar-4242-sig11." + e) for e in ("core.gz", "maps", "status")]
        stray = [self.touch("notes.txt"), self.touch("core.txt"), self.touch("core.azahar.1000.zz.4242.1.zst"), self.touch("4242")]
        gone = C.delete_cores(4242, (self.d,))
        self.assertEqual(sorted(gone), sorted([mine] + hook))
        for p in [other] + stray:
            self.assertTrue(os.path.exists(p), p)

    def test_symlinks_dirs_and_unsafe_pids_are_left_alone(self):
        target = self.touch("precious.txt")
        os.symlink(target, os.path.join(self.d, CORE % (BOOT, 4242)))
        os.mkdir(os.path.join(self.d, CORE % (BOOT, 4244)))
        self.assertEqual(C.delete_cores(4242, (self.d,)), [])
        self.assertEqual(C.delete_cores(4244, (self.d,)), [])
        for bad in (0, 1, -5, "4242", None):
            self.assertEqual(C.delete_cores(bad, (self.d,)), [])
        self.assertTrue(os.path.exists(target))

    def test_empty_missing_and_kept_folders(self):
        self.assertEqual(C.delete_cores(4242, (self.d, "/nonexistent/cores")), [])
        p = self.touch(CORE % (BOOT, 4242))
        self.touch("KEEP")                                                       # a developer's folder
        self.assertEqual(C.delete_cores(4242, (self.d,)), [])
        self.assertEqual(C.sweep_cores((self.d,), now=time.time() + 10 ** 6), [])
        self.assertTrue(os.path.exists(p))

    def test_sweep_takes_only_old_cores(self):
        old, new = self.touch(CORE % (BOOT, 1111)), self.touch(CORE % (BOOT, 2222))
        keep = self.touch("README")
        os.utime(old, (time.time() - 7200,) * 2)
        os.utime(keep, (time.time() - 7200,) * 2)
        self.assertEqual(C.sweep_cores((self.d,)), [old])
        self.assertTrue(os.path.exists(new) and os.path.exists(keep))

    def test_cores_are_deleted_once_the_summary_is_taken_and_never_uploaded(self):
        g = Rig2(self, "automatic")
        core = os.path.join(g.cores, CORE % (BOOT, 4242))
        open(core, "wb").write(b"SECRETMEMORY" * 1000)
        g.crash()
        g.c.ingest()
        self.assertFalse(os.path.exists(core))
        for c in g.http.calls:
            if c[0] == "PUT":
                self.assertNotIn(b"SECRETMEMORY", c[3])

    def test_cores_go_even_when_the_report_is_suppressed(self):
        g = Rig2(self, "automatic")
        g.crash(pid=1)
        g.crash(pid=4242)
        g.c.ingest()
        core = os.path.join(g.cores, CORE % (BOOT, 4243))
        open(core, "wb").write(b"x")
        g.crash(pid=4243)
        g.c.ingest()                                                             # same signature within 24 h: counted, not sent
        self.assertFalse(os.path.exists(core))


class Records(unittest.TestCase):
    def test_prune_leaves_unexpected_files_and_dirs_alone(self):
        g = Rig2(self, "ask")
        g.crash()
        g.c.ingest()
        for name in ("notes.txt", "KR-NOPE.zip", "KR-2222-2222.zip.old", "state.json"):
            open(os.path.join(g.c.dir, name), "w").write("keep")
        os.mkdir(os.path.join(g.c.dir, "KR-3333-3333.zip"))
        old = g.c.waiting()[0]
        g.clock[0] += C.KEEP_AGE + 10
        g.c._prune()
        self.assertEqual(g.c.list(), [])
        self.assertFalse(os.path.exists(os.path.join(g.c.dir, old["code"] + ".zip")))
        self.assertFalse(os.path.exists(os.path.join(g.c.dir, old["code"] + ".txt")))
        self.assertEqual(sorted(os.listdir(g.c.dir)), sorted(["notes.txt", "KR-NOPE.zip", "KR-2222-2222.zip.old", "state.json", "KR-3333-3333.zip"]))

    def test_empty_and_missing_folders(self):
        g = Rig2(self, "ask")
        self.assertEqual(g.c._prune(), [])
        self.assertEqual(g.c.list(), [])
        os.makedirs(g.c.dir)
        self.assertEqual(g.c._prune(), [])
        self.assertEqual(g.c.status()["waiting_text"], "None")
        self.assertEqual(C.clean_spool("/nonexistent"), [])

    def test_orphans_of_a_record_go(self):
        g = Rig2(self, "ask")
        os.makedirs(g.c.dir)
        for n in ("KR-2222-2222.txt", "KR-3333-3333.json", "KR-4444-4444.zip.part"):
            open(os.path.join(g.c.dir, n), "w").write("x")
        os.utime(os.path.join(g.c.dir, "KR-2222-2222.txt"), (1, 1))
        g.c._prune()
        self.assertEqual(os.listdir(g.c.dir), [])

    def test_clean_spool_only_takes_events(self):
        t = tempfile.mkdtemp()
        self.addCleanup(lambda: [os.unlink(os.path.join(t, n)) for n in os.listdir(t)] and os.rmdir(t))
        for n in ("ev-1700000000-abcdef01.json", "ev-1700000000-abcdef01.json.part", "other.json", "ev-short.json"):
            open(os.path.join(t, n), "w").write("{}")
        self.assertEqual([os.path.basename(p) for p in C.clean_spool(t)], ["ev-1700000000-abcdef01.json"])
        self.assertEqual(len(os.listdir(t)), 3)


class Page(unittest.TestCase):
    def setUp(self):
        self.g = Rig2(self, "ask")
        self.b = Bridge(FakeWifi({}), store=self.g.store, reports=self.g.r, crash=self.g.c)
        self.g.crash(process="azahar")
        self.g.crash(process="melonDS", signal="SIGABRT")
        self.g.c.ingest()

    def call(self, cmd, **kw):
        return self.b.handle(dict(cmd=cmd, **kw))

    def test_status_show_send_delete(self):
        s = self.call("crashes.status")
        self.assertEqual((s["choice"], s["waiting"], s["waiting_text"]), ("ask", 2, "2"))
        self.assertIn("stopped", s["next"])
        text = self.call("crashes.show")["text"]
        self.assertIn("Signature:", text)
        out = self.call("crashes.send")
        self.assertEqual(out["state"], "sent")
        self.assertEqual(self.call("crashes.status")["waiting"], 1)
        self.assertEqual(self.call("crashes.delete")["deleted"], 1)
        self.assertEqual(self.call("crashes.status")["waiting_text"], "None")
        self.assertEqual(self.call("crashes.send")["state"], "none")
        self.assertEqual(self.call("crashes.show")["text"], "No crash reports.")

    def test_send_all_and_delete_all(self):
        self.assertEqual(self.call("crashes.send_all")["sent"], 2)
        self.assertEqual(len([c for c in self.g.http.calls if c[0] == "POST" and c[3]["action"] == "begin"]), 2)
        self.g.crash(process="third")
        self.g.c.ingest()
        self.assertEqual(self.call("crashes.delete_all")["deleted"], 1)
        self.assertEqual(self.call("crashes.status")["waiting"], 0)

    def test_by_code_and_bad_codes(self):
        code = self.g.c.waiting()[1]["code"]
        self.call("crashes.delete", code=code)
        self.assertEqual([m["code"] for m in self.g.c.waiting()].count(code), 0)
        for bad in ("../../etc/passwd", "KR-xx", 5):
            with self.assertRaises(ValueError):
                self.call("crashes.delete", code=bad)

    def test_send_offline_queues_and_drops_the_page_copy(self):
        self.g.net_down = True
        self.assertEqual(self.call("crashes.send")["state"], "queued")
        self.assertEqual(self.g.r.status()["queued"], 1)
        self.assertEqual(self.call("crashes.status")["waiting"], 1)

    def test_page_in_both_schemas_and_the_choice_is_a_setting(self):
        from schema import DS_PAGES, KEYS, META, PAGES
        for pages in (PAGES, DS_PAGES):
            p, = [x for x in pages if x["id"] == "crashes"]
            self.assertEqual(p["rows"][0], {"kind": "setting", "key": "reports.auto"})
            self.assertEqual([r["cmd"] for r in p["rows"][1:] if r["kind"] == "action"], ["crashes.show", "crashes.send", "crashes.delete", "crashes.send_all", "crashes.delete_all"])
        self.assertEqual(KEYS["reports.auto"][3], "ask")                       # Ask each time is the default
        self.assertEqual(META["reports.auto"]["choices"], ["automatic", "ask", "never"])
        with self.assertRaises(ValueError):
            self.g.store.set("reports.auto", "sometimes")

    def test_bridge_summaries_and_log_bundle_carry_no_private_data(self):
        recs = self.call("crashes.list")["records"]
        self.assertEqual(len(recs), 2)
        self.assertEqual(set(recs[0]), {"code", "title", "kind", "signature", "created", "count", "state", "auto"})
        b = self.call("logs.bundle", max_bytes=5000)
        blob = json.dumps(b)
        self.assertLessEqual(len(blob), 12000)
        self.assertIn("journal-sysbridge.txt", b["files"])
        for secret in ("secret-ssid", "192.0.2.3", "Hidden Game", "/storage/games"):
            self.assertNotIn(secret, blob)
        self.assertEqual(b["release"]["version"], "1.2.3")

    def test_unavailable_without_a_manager(self):
        b = Bridge(FakeWifi({}), store=self.g.store)
        with self.assertRaises(Exception):
            b.handle({"cmd": "crashes.status"})


class Boot(unittest.TestCase):
    def test_pstore_watchdog_and_boot_log_become_a_boot_record(self):
        g = Rig2(self, "ask")
        ps = os.path.join(g.tmp.name, "pstore")
        os.makedirs(ps)
        open(os.path.join(ps, "dmesg-ramoops-0"), "w").write("Kernel panic - not syncing: oops\n" + "x" * 100)
        open(os.path.join(ps, "README"), "w").write("keep")
        open(os.path.join(g.tmp.name, "wdt"), "w").write("32\n")
        open(os.path.join(g.tmp.name, "last-boot.log"), "w").write("ok\nFATAL: missing system image\n")
        ev = g.c.ingest_boot()
        self.assertEqual(ev["found"], ["pstore dmesg", "watchdog reset", "boot log failure"])
        self.assertEqual(os.listdir(ps), ["README"])                              # read once, removed; unknown files stay
        g.c.ingest()
        w, = g.c.waiting()
        self.assertEqual((w["kind"], w["signature"]), ("boot", "boot:pstore dmesg,watchdog reset,boot log failure"))
        z = zip_texts(open(os.path.join(g.c.dir, w["code"] + ".zip"), "rb").read())
        self.assertIn("Kernel panic", z["crash/backtrace.txt"])
        self.assertEqual(json.loads(z["manifest.json"])["category"], "crash")

    def test_a_clean_boot_makes_nothing(self):
        g = Rig2(self, "ask")
        open(os.path.join(g.tmp.name, "wdt"), "w").write("0\n")
        open(os.path.join(g.tmp.name, "last-boot.log"), "w").write("boot ok\n")
        self.assertIsNone(g.c.ingest_boot())
        self.assertEqual(g.c.ingest(), [])


class Failures(unittest.TestCase):
    def test_only_failures_the_user_did_not_cause(self):
        sp = tempfile.mkdtemp()
        self.addCleanup(lambda: [os.unlink(os.path.join(sp, n)) for n in os.listdir(sp)] and os.rmdir(sp))
        for code in ("busy", "cancelled", "network", "files_missing", "unsupported", "not_found", "bad_request", "exists"):
            self.assertIsNone(C.note_failure("ota", "apply", code, spool=sp), code)
        for code in ("hash_mismatch", "bad_signature", "bootctl_failed", "step_failed", "io", "damaged", "internal"):
            self.assertTrue(C.note_failure("ota", "apply", code, spool=sp), code)
        self.assertEqual(len(os.listdir(sp)), 7)

    def test_ota_background_failure_calls_the_hook(self):
        from ota.api import OtaApi
        from ota.errors import OtaError
        seen = []

        class Eng:
            st = {}
            guard = None

            def apply(self):
                raise OtaError("hash_mismatch", "x")
        a = OtaApi(Eng())
        a.on_failure = lambda s, c: seen.append((s, c))
        a.handle("ota.apply", {})
        a.worker.join(5)
        self.assertEqual(seen, [("apply", "hash_mismatch")])

    def test_firstboot_install_failure_is_an_error_event(self):
        import firstboot
        sp = tempfile.mkdtemp()
        self.addCleanup(lambda: [os.unlink(os.path.join(sp, n)) for n in os.listdir(sp)] and os.rmdir(sp))
        old, W.SPOOL = W.SPOOL, sp
        self.addCleanup(setattr, W, "SPOOL", old)
        fb = firstboot.FirstBoot.__new__(firstboot.FirstBoot)
        import threading
        fb._lock, fb.progress, fb.result, fb.roots, fb.nand = threading.Lock(), None, None, [], "/nonexistent/nand"
        orig = firstboot.install
        firstboot.install = lambda *a, **k: {"state": "failed", "error": "step_failed"}
        self.addCleanup(setattr, firstboot, "install", orig)
        fb.start_install()
        for _ in range(100):
            if fb.result:
                break
            time.sleep(0.05)
        ev, = [json.load(open(os.path.join(sp, n))) for n in os.listdir(sp)]
        self.assertEqual((ev["kind"], ev["process"], ev["step"], ev["error"]), ("error", "firstboot", "install", "step_failed"))
        firstboot.install = lambda *a, **k: {"state": "failed", "error": "files_missing"}
        for n in os.listdir(sp):
            os.unlink(os.path.join(sp, n))
        fb.progress = None
        fb.start_install()
        for _ in range(100):
            if fb.result and fb.result["error"] == "files_missing":
                break
            time.sleep(0.05)
        self.assertEqual(os.listdir(sp), [])                                       # the user's missing files are not a fault of ours


class SendOne(unittest.TestCase):
    """crashes.send_one{code, include_logs} (USB verb 0x1E): the applet's Send for one named record."""
    def setUp(self):
        self.g = Rig2(self, "never")   # "never" still allows an explicit send
        self.b = Bridge(FakeWifi({}), store=self.g.store, reports=self.g.r, crash=self.g.c)
        self.g.crash(process="azahar")
        self.g.c.ingest()
        self.code = self.g.c.waiting()[0]["code"]

    def call(self, **kw):
        return self.b.handle(dict(cmd="crashes.send_one", **kw))

    def test_sends_with_logs(self):
        r = self.call(code=self.code, include_logs=True)
        self.assertEqual(r["state"], "sent")
        self.assertTrue(r["code"])
        self.assertEqual(self.g.c.waiting(), [])

    def test_without_logs_strips_them(self):
        uploaded = []
        orig = self.g.r.deliver
        self.g.r.deliver = lambda data, meta: (uploaded.append(zip_texts(data)), orig(data, meta))[1]
        self.assertEqual(self.call(code=self.code, include_logs=False)["state"], "sent")
        names = list(uploaded[0])
        self.assertFalse([n for n in names if n.startswith("logs/")])
        self.assertIn("crash/summary.txt", names)
        m = json.loads(uploaded[0]["manifest.json"])
        self.assertNotIn("logs", [x["name"] for x in m["sections"]])
        self.assertNotIn("logs", m["consent"]["sections"])
        self.assertIn({"name": "logs", "reason": "user_off"}, m["omitted"])
        self.assertNotIn("logs", self.g.http.posts("begin")[-1]["sections"])

    def test_with_logs_keeps_them(self):
        uploaded = []
        orig = self.g.r.deliver
        self.g.r.deliver = lambda data, meta: (uploaded.append(zip_texts(data)), orig(data, meta))[1]
        self.call(code=self.code, include_logs=True)
        self.assertTrue([n for n in uploaded[0] if n.startswith("logs/")])

    def test_bad_requests(self):
        for kw in ({"code": "../../etc/passwd", "include_logs": True}, {"code": "KR-xx", "include_logs": True}, {"code": 5, "include_logs": True},
                   {"include_logs": True}, {"code": self.code, "include_logs": "yes"}, {"code": self.code}):
            with self.assertRaises(ValueError, msg=repr(kw)):
                self.call(**kw)
        with self.assertRaisesRegex(ValueError, "not_found"):
            self.call(code="KR-2222-2222", include_logs=True)
        self.assertEqual(len(self.g.c.waiting()), 1)   # nothing was dropped

    def test_already_sent_returns_its_state(self):
        g = Rig2(self, "automatic")
        b = Bridge(FakeWifi({}), store=g.store, reports=g.r, crash=g.c)
        g.crash(process="azahar")
        g.c.ingest()
        rec = g.c.list()[0]
        self.assertEqual(rec["state"], "sent")
        n = len(g.http.calls)
        r = b.handle({"cmd": "crashes.send_one", "code": rec["code"], "include_logs": True})
        self.assertEqual((r["state"], r["code"]), ("sent", rec["code"]))
        self.assertEqual(len(g.http.calls), n)   # nothing uploaded again

    def test_offline_queues(self):
        self.g.net_down = True
        r = self.call(code=self.code, include_logs=True)
        self.assertEqual((r["state"], r["code"]), ("queued", self.code))
        self.assertEqual(self.g.r.status()["queued"], 1)


class UsbBridge(unittest.TestCase):
    def test_verbs_and_ids(self):
        from usbbridge.files import FileService
        from usbbridge.service import Bridge as UB
        from usbbridge.wire import CMD, ERR, decode, encode
        self.assertEqual((CMD["CRASHES"], CMD["LOGS"]), (0x1C, 0x1D))
        self.assertEqual(len(set(CMD.values())), len(CMD))
        t = tempfile.mkdtemp()
        self.addCleanup(lambda: os.rmdir(t))
        b = UB(FileService({}), lambda: {})
        r = b.process(encode(CMD["CRASHES"], 1, b""))
        self.assertEqual(decode(r)[0], 0xFF)                                       # not offered without sysbridge
        b = UB(FileService({}), lambda: {}, crash_fn=lambda cmd: {"records": [], "cmd": cmd})
        for verb, name in ((CMD["CRASHES"], "crashes.list"), (CMD["LOGS"], "logs.bundle")):
            cmd, seq, payload = decode(b.process(encode(verb, 7, b"{}")))
            self.assertEqual((cmd, seq, json.loads(payload)["cmd"]), (verb | 0x80, 7, name))
        b = UB(FileService({}), lambda: {}, crash_fn=lambda cmd: (_ for _ in ()).throw(OSError("down")))
        self.assertEqual(decode(b.process(encode(CMD["LOGS"], 1, b"")))[0], 0xFF)

    def test_crash_send_verb(self):
        from usbbridge.files import FileService
        from usbbridge.service import Bridge as UB
        from usbbridge.wire import CMD, ERR, decode, encode
        self.assertEqual(CMD["CRASH_SEND"], 0x1E)
        self.assertEqual(len(set(CMD.values())), len(CMD))
        seen = []
        b = UB(FileService({}), lambda: {}, crash_fn=lambda cmd, args=None: seen.append((cmd, args)) or {"state": "sent", "code": "KR-2222-2222"})
        req = json.dumps({"id": "KR-2222-2222", "include_logs": False}).encode()
        cmd, seq, payload = decode(b.process(encode(CMD["CRASH_SEND"], 9, req)))
        self.assertEqual((cmd, seq, json.loads(payload)), (0x1E | 0x80, 9, {"state": "sent", "code": "KR-2222-2222"}))
        self.assertEqual(seen, [("crashes.send_one", {"code": "KR-2222-2222", "include_logs": False})])
        seen.clear()
        for bad in (b"", b"{}", b"[]", b"not json", json.dumps({"id": "../x", "include_logs": True}).encode(), json.dumps({"id": 5, "include_logs": True}).encode(),
                    json.dumps({"id": "KR-2222-2222", "include_logs": "yes"}).encode(), json.dumps({"id": "KR-2222-2222"}).encode()):
            r = decode(b.process(encode(CMD["CRASH_SEND"], 1, bad)))
            self.assertEqual((r[0], struct.unpack_from("<I", r[2])[0]), (0xFF, ERR["BAD_REQUEST"]), bad)
        self.assertEqual(seen, [])   # refused before sysbridge is asked
        b = UB(FileService({}), lambda: {})
        self.assertEqual(struct.unpack_from("<I", decode(b.process(encode(CMD["CRASH_SEND"], 1, req)))[2])[0], ERR["UNSUPPORTED"])   # without sysbridge
        for err, name in (("not_found", "NOT_FOUND"), ("bad_value", "BAD_REQUEST"), ("other", "IO")):
            b = UB(FileService({}), lambda: {}, crash_fn=lambda cmd, args=None, e=err: (_ for _ in ()).throw(ValueError(e)))
            r = decode(b.process(encode(CMD["CRASH_SEND"], 1, req)))
            self.assertEqual((r[0], struct.unpack_from("<I", r[2])[0]), (0xFF, ERR[name]))

    def test_io_and_verify_failures_are_noted_but_refusals_are_not(self):
        from usbbridge import service
        from usbbridge.files import FileService
        from usbbridge.wire import CMD, ERR, ProtocolError, encode
        sp = tempfile.mkdtemp()
        self.addCleanup(lambda: [os.unlink(os.path.join(sp, n)) for n in os.listdir(sp)] and os.rmdir(sp))
        old, W.SPOOL = W.SPOOL, sp
        self.addCleanup(setattr, W, "SPOOL", old)
        b = service.Bridge(FileService({}), lambda: {})
        for code in ("BAD_PATH", "GAME_REFUSED", "UNSUPPORTED", "NO_SPACE", "EXISTS", "NOT_FOUND"):
            b.handle = lambda cmd, p, c=code: (_ for _ in ()).throw(ProtocolError(ERR[c], "x"))
            b.process(encode(CMD["INFO"], 1, b""))
        self.assertEqual(os.listdir(sp), [])
        for code in ("IO", "VERIFY"):
            b.handle = lambda cmd, p, c=code: (_ for _ in ()).throw(ProtocolError(ERR[c], "x"))
            b.process(encode(CMD["INFO"], 1, b""))
        b.handle = lambda cmd, p: (_ for _ in ()).throw(OSError(5, "i/o"))
        b.process(encode(CMD["INFO"], 1, b""))
        self.assertEqual(sorted(json.load(open(os.path.join(sp, n)))["error"] for n in os.listdir(sp)), ["io", "io", "verify"])


class Wiring(unittest.TestCase):
    def test_units_and_scripts_use_the_watcher(self):
        root = os.path.join(HERE, "..", "..")
        ov = os.path.join(root, "stage", "overlay")
        for unit in ("sysbridge", "kiosk", "eternalos-usbd", "buttons"):
            t = open(os.path.join(ov, "etc/systemd/system", unit + ".service")).read()
            self.assertIn("crashwatch.py unit " + unit, t, unit)
            self.assertIn("ExecStopPost=-", t)
        t = open(os.path.join(ov, "usr/local/bin/eternalos-azahar")).read()
        self.assertIn('"$CW" run --name azahar', t)
        self.assertIn('"$CW" run --name firstboot', t)
        self.assertTrue(stat.S_IMODE(os.stat(os.path.join(ov, "usr/local/bin/eternalos-azahar")).st_mode) & 0o111)


if __name__ == "__main__":
    unittest.main()
