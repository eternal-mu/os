"""Automatic crash and error reports (docs/crash-reports.md). The one report pipeline stays report.py: this module only turns what
crashwatch.py wrote into spool events (and the boot-time leftovers: pstore, watchdog reason, last-boot.log) into kdreport bundles,
and decides what happens to them from the user's choice `reports.auto`:

  automatic  upload now (queued in report.py's queue when offline), at most one per signature per 24 h and 10 a day
  ask    keep them in <dir>/crashes/ for the Reports page: Send, Delete, or read the summary
  never  keep only the newest 5 there for the user to look at; nothing is sent unless the user taps Send

A record is `KR-XXXX-XXXX.zip` (the kdreport) + `.json` (meta) + `.txt` (the scrubbed summary) in `<dir>/crashes/`. Everything in a record is
scrubbed with report.scrub before it is written: log lines, the backtrace, the summary. Core files are read for their backtrace and then
deleted (only files named like a core dump of that pid, in the core dump folders); they are never uploaded."""
import io
import json
import os
import re
import subprocess
import threading
import time
import zipfile

import crashwatch
import safeio_path  # noqa: F401  (modes/common on sys.path)
import safeio
import report as R

DAY = 86400
AUTO_PER_DAY = 10
SIG_WINDOW = DAY
KEEP = {"ask": 20, "never": 5, "automatic": 20}     # records kept on the Reports page, newest first
KEEP_AGE = 30 * DAY
LOG_LINES = 300
SETTLE = 6                     # seconds to wait for systemd-coredump to finish writing before the summary is taken without a backtrace
CHOICES = ["automatic", "ask", "never"]
EVENT = re.compile(crashwatch.EVENT_NAME)
EVENT_MAX = 64 * 1024   # an event is one small JSON line
# systemd-coredump: core.<comm>.<uid>.<bootid>.<pid>.<usec>[.zst|.xz|.lz4]; the card's corehook: <t>-<comm>-<pid>-sig<N>.{core.gz,maps,status}
CORE_SD = re.compile(r"^core\.[^./]{1,32}\.\d+\.[0-9a-f]{32}\.(?P<pid>\d+)\.\d+(?:\.(?:zst|xz|lz4|gz))?$")
CORE_HOOK = re.compile(r"^\d+-[^/ ]{1,32}-(?P<pid>\d+)-sig\d+\.(?:core\.gz|maps|status)$")
CORE_DIRS = ("/var/lib/systemd/coredump", "/storage/eternalos/data/crash", "/data/crash")
# processes -> the journal units and log files that tell their story (always with sysbridge's own journal)
UNITS = {"sysbridge": ["sysbridge"], "usbd": ["eternalos-usbd"], "buttons": ["buttons"]}
LOG_PREFIX = {"azahar": "azahar", "melonDS": "melonds"}
# Errors the user did not cause. Anything else (busy, cancelled, offline, a refused file) is an answer, not a failure.
FAIL_CODES = {"step_failed", "io", "io_error", "write_failed", "no_space", "verify", "verify_failed", "hash_mismatch", "blob_mismatch",
              "bad_signature", "unsigned", "bootctl_failed", "slot_unavailable", "empty_image", "damaged", "internal", "copy_failed",
              "install_failed", "extract_failed"}


# ---- backtraces ------------------------------------------------------------------------------------------------------------------------
_FRAME = re.compile(r"^\s*#\d+\s+(?:0x[0-9a-f]+\s+)?(?P<fn>[^\s(]+)(?:\s*\((?P<mod>[^)]*)\))?")


def parse_backtrace(text, limit=40):
    """coredumpctl info's stack lines -> ([frame lines], [function names of the first frames]). Addresses are dropped from the names
    (they change with every run), so the same crash gives the same signature."""
    lines, fns = [], []
    for ln in (text or "").splitlines():
        m = _FRAME.match(ln)
        if not m:
            continue
        lines.append(ln.strip())
        fn = m.group("fn")
        if fn and not fn.startswith("0x") and fn != "n/a":
            fns.append(re.sub(r"\+0x[0-9a-f]+$", "", fn))
        if len(lines) >= limit:
            break
    return lines, fns[:3]


_KFAULT = re.compile(r"(?: in |at )(?P<mod>[\w.+\-]+?)\[[0-9a-f]+[+,]")


def kernel_fault(text, comm, pid):
    """The kernel's own line for a fault of `comm[pid]` (arm64 prints the module the pc was in): ([lines], [module names])."""
    tag = "%s[%d]" % (comm, pid)
    lines = [ln.strip() for ln in (text or "").splitlines() if tag in ln][:10]
    mods = []
    for ln in lines:
        for m in _KFAULT.finditer(ln):
            if m.group("mod") not in mods:
                mods.append(m.group("mod"))
    return lines, mods[:3]


def signature(ev, frames=()):
    """Stable across runs: process + signal + the top frames, or process + step + error code. No paths, no numbers that change."""
    if ev.get("kind") == "error":
        return ":".join(x for x in (ev.get("process"), ev.get("step"), ev.get("error")) if x)[:160]
    if ev.get("kind") == "boot":
        return "boot:" + ",".join(ev.get("found") or ["unknown"])
    what = ev.get("signal") or ("exit%s" % ev.get("code") if ev.get("code") is not None else ev.get("result") or "unknown")
    return ":".join([str(ev.get("process")), str(what)] + ([">".join(frames)] if frames else []))[:160]


def title(ev):
    p = {"azahar": "Azahar", "melonDS": "melonDS", "sysbridge": "System service", "kiosk": "Session", "session": "Session", "usbd": "USB bridge",
         "firstboot": "Setup", "transition": "Mode switch", "buttons": "Buttons"}.get(ev.get("process"), str(ev.get("process")))
    if ev.get("kind") == "boot":
        return "Last start did not finish"
    if ev.get("kind") == "error":
        return "%s: %s failed" % (p, ev.get("step") or "a step")
    return "%s stopped (%s)" % (p, ev.get("signal") or ("exit %s" % ev.get("code") if ev.get("code") is not None else ev.get("result") or "unknown"))


# ---- destructive helpers (tests/unit/test_crashes.py) -------------------------------------------------------------------------------
def delete_cores(pid, dirs=CORE_DIRS, keep_flag="KEEP"):
    """Removes the core files of process `pid` (and the card's .maps/.status next to them) from the core folders; returns the removed paths.
    Only regular files whose name is exactly a core dump name of that pid. A folder holding a file named KEEP is a developer's: untouched."""
    gone = []
    if not isinstance(pid, int) or pid <= 1:
        return gone
    for d in dirs:
        if not os.path.isdir(d) or os.path.exists(os.path.join(d, keep_flag)):
            continue
        for n in os.listdir(d):
            m = CORE_SD.match(n) or CORE_HOOK.match(n)
            p = os.path.join(d, n)
            if m and int(m.group("pid")) == pid and os.path.isfile(p) and not os.path.islink(p):
                try:
                    os.unlink(p)
                    gone.append(p)
                except OSError:
                    pass
    return gone


def sweep_cores(dirs=CORE_DIRS, now=None, max_age=3600, keep_flag="KEEP"):
    """Cores nobody took a summary of (a process we do not watch): gone after `max_age`. Same name rules as delete_cores."""
    now = now if now is not None else time.time()
    gone = []
    for d in dirs:
        if not os.path.isdir(d) or os.path.exists(os.path.join(d, keep_flag)):
            continue
        for n in os.listdir(d):
            p = os.path.join(d, n)
            if (CORE_SD.match(n) or CORE_HOOK.match(n)) and os.path.isfile(p) and not os.path.islink(p) and now - os.path.getmtime(p) > max_age:
                try:
                    os.unlink(p)
                    gone.append(p)
                except OSError:
                    pass
    return gone


def clean_spool(spool, keep=()):
    """Removes processed events. Only regular files named like an event; anything else in the folder stays."""
    if not spool or not os.path.isdir(spool):
        return []
    gone = []
    for n in os.listdir(spool):
        p = os.path.join(spool, n)
        if EVENT.match(n) and p not in keep and os.path.isfile(p) and not os.path.islink(p):
            try:
                os.unlink(p)
                gone.append(p)
            except OSError:
                pass
    return gone


def strip_logs(data):
    """The report zip without its logs/ entries and without the `logs` section in the manifest (the user said no logs); the manifest says
    so in `omitted` (reason user_off). Entries stay stored, as in every report."""
    src = zipfile.ZipFile(io.BytesIO(data))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z:
        for i in src.infolist():
            if i.filename.startswith("logs/"):
                continue
            b = src.read(i.filename)
            if i.filename == "manifest.json":
                m = json.loads(b)
                m["sections"] = [s for s in m.get("sections", []) if s.get("name") != "logs"]
                m["omitted"] = [o for o in m.get("omitted", []) if o.get("name") != "logs"] + [{"name": "logs", "reason": "user_off"}]
                if isinstance(m.get("consent"), dict):
                    m["consent"]["sections"] = [s for s in m["consent"].get("sections", []) if s != "logs"]
                b = json.dumps(m, separators=(",", ":")).encode()
            z.writestr(zipfile.ZipInfo(i.filename, i.date_time), b, zipfile.ZIP_STORED)
    return out.getvalue()


# ---- the manager -------------------------------------------------------------------------------------------------------------------
class Crashes:
    def __init__(self, reports, store, spool=None, core_dirs=CORE_DIRS, run=subprocess.run, now=time.time, journal=None, kernel_log=None,
                 pstore="/sys/fs/pstore", watchdog="/sys/class/watchdog/watchdog0/bootstatus", boot_log="/flash/eternalos/last-boot.log"):
        self.reports, self.store, self.now = reports, store, now
        self.spool = spool or crashwatch.SPOOL
        self.core_dirs, self.run = core_dirs, run
        self.journal = journal or (lambda u, n: "")
        self.kernel_log = kernel_log or self._kernel_log
        self.pstore, self.watchdog, self.boot_log = pstore, watchdog, boot_log
        self.lock = threading.Lock()

    # -- paths and state
    @property
    def dir(self):
        return os.path.join(self.reports.dir, "crashes")

    def _state_path(self):
        return os.path.join(self.reports.dir, "crash-state.json")

    def _state(self):
        try:
            s = json.load(open(self._state_path()))
            return s if isinstance(s, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save_state(self, s):
        os.makedirs(self.reports.dir, exist_ok=True)
        tmp = self._state_path() + ".tmp"
        json.dump(s, open(tmp, "w"))
        os.replace(tmp, self._state_path())

    def choice(self):
        v = self.store.get("reports.auto")
        return v if v in CHOICES else "ask"

    # -- one event -> bundle
    def _kernel_log(self):
        try:
            return self.run(["journalctl", "-k", "-b", "-n", "400", "--no-pager"], capture_output=True, text=True, timeout=10).stdout
        except (OSError, subprocess.SubprocessError):
            return ""

    def backtrace(self, ev):
        """(text, top function names). systemd-coredump when the image has it, else the kernel's fault line; '' when neither."""
        pid = ev.get("pid")
        if ev.get("kind") == "boot":
            return ev.get("boot_text") or "", []
        if not isinstance(pid, int) or ev.get("kind") != "crash" or not ev.get("signal"):
            return "", []
        try:
            out = self.run(["coredumpctl", "info", "--no-pager", "--", str(pid)], capture_output=True, text=True, timeout=15)
            if out.returncode == 0:
                lines, fns = parse_backtrace(out.stdout)
                if lines:
                    return "\n".join(lines) + "\n", fns
        except (OSError, subprocess.SubprocessError):
            pass
        lines, mods = kernel_fault(self.kernel_log(), str(ev.get("process")), pid)
        return ("\n".join(lines) + "\n" if lines else ""), mods

    def logs(self, ev):
        """{name: raw text}: the last LOG_LINES lines of the process's own log and journal, and sysbridge's journal."""
        out = {}
        proc = str(ev.get("process"))
        units = UNITS.get(proc, ["kiosk"])
        for u in dict.fromkeys(units + ["sysbridge"]):
            t = R.tail_lines(self.journal(u, LOG_LINES), LOG_LINES)
            if t:
                out["journal-%s.txt" % u] = t
        pre = LOG_PREFIX.get(proc)
        if pre:
            for src, arc in self.reports.files:
                if arc.startswith(pre):
                    t = self.reports._read_tail(src, LOG_LINES)
                    if t:
                        out[arc] = t
        return out

    def summary(self, ev, bt, sig):
        r = self.reports.release
        rows = [title(ev), "", "Process: %s" % ev.get("process")]
        if ev.get("kind") == "error":
            rows += ["Step: %s" % ev.get("step"), "Error: %s" % ev.get("error")] + (["Detail: %s" % ev["detail"]] if ev.get("detail") else [])
        elif ev.get("kind") == "boot":
            rows += ["Found: %s" % ", ".join(ev.get("found") or [])]
        else:
            rows += ["Signal: %s" % ev.get("signal")] if ev.get("signal") else (["Exit code: %s" % ev.get("code")] if ev.get("code") is not None else [])
            if ev.get("result"):
                rows.append("Unit result: %s" % ev["result"])
        rows += ["Mode: %s" % ev.get("mode", "3ds"), "EternalOS %s (build %s)" % (r.get("version", "dev"), r.get("build", 0)), "Up for: %d s" % ev.get("uptime_s", 0),
                 "Signature: %s" % sig]
        if bt:
            rows += ["", "Backtrace:", bt.rstrip()]
        return "\n".join(rows) + "\n"

    def prepare(self, ev):
        """(backtrace text, signature). The core files of the pid go as soon as the backtrace is out of them."""
        bt, frames = self.backtrace(ev)
        if isinstance(ev.get("pid"), int):
            delete_cores(ev["pid"], self.core_dirs)
        return bt, signature(ev, frames)

    def build(self, ev, bt, sig, count=1):
        """(data, meta, summary text) for one event."""
        sc = self.reports.scrubber()
        text = sc(self.summary(ev, sc(bt), sig))
        raw = {k: ev.get(k) for k in ("kind", "process", "signal", "code", "step", "error", "result", "time", "uptime_s", "mode", "unit", "found")}
        raw["detail"] = sc(str(ev["detail"]))[:200] if ev.get("detail") else None
        auto = {"kind": ev["kind"], "signature": sig, "count": count, "summary": text, "backtrace": bt, "logs": self.logs(ev),
                "record": {k: v for k, v in raw.items() if v is not None}}
        data, meta = self.reports.build("error" if ev["kind"] == "error" else "crash", "", False, ev.get("mode"), auto=auto)
        meta["title"] = title(ev)
        meta["created"] = int(self.now())
        return data, meta, text

    # -- the policy
    def ingest(self):
        """Handles every event in the spool once. Returns the metas of the records made (also run by the loop every few seconds)."""
        made = []
        with self.lock:
            if not os.path.isdir(self.spool):
                return made
            for n in sorted(os.listdir(self.spool)):
                p = os.path.join(self.spool, n)
                if not (EVENT.match(n) and os.path.isfile(p) and not os.path.islink(p)):
                    continue
                try:
                    ev = json.loads(safeio.read_bounded(p, EVENT_MAX))   # the spool takes files from the session user: no link, no pipe, no huge file (SR-19)
                    if not isinstance(ev, dict) or ev.get("kind") not in ("crash", "error", "boot") or not isinstance(ev.get("process"), str):
                        raise ValueError("bad event")
                except (OSError, ValueError):
                    try:
                        os.unlink(p)    # an unreadable event is no use to anyone
                    except OSError:
                        pass
                    continue
                if ev["kind"] == "crash" and ev.get("signal") and isinstance(ev.get("pid"), int) and self.now() - ev.get("time", 0) < SETTLE:
                    if not self._core_present(ev["pid"]):
                        continue  # systemd-coredump may still be writing: look again on the next pass
                m = self._policy(ev)
                if m:
                    made.append(m)
                try:
                    os.unlink(p)
                except OSError:
                    pass
            self._prune()
        return made

    def _oom(self, ev):
        if ev.get("result") == "oom-kill":
            return True
        pid = ev.get("pid")
        return isinstance(pid, int) and re.search(r"Killed process %d\b" % pid, self.kernel_log() or "") is not None

    def _core_present(self, pid):
        try:
            return self.run(["coredumpctl", "list", "--no-pager", "--", str(pid)], capture_output=True, text=True, timeout=10).returncode == 0
        except (OSError, subprocess.SubprocessError):
            return True  # no coredumpctl on this image: nothing to wait for

    def _policy(self, ev):
        st = self._state()
        now = self.now()
        sigs = st.setdefault("sigs", {})
        bt, sig = self.prepare(ev)
        if ev.get("signal") == "SIGKILL" and not self._oom(ev):
            return None   # something we or the user stopped (a hung session restart, pkill after a stop); only the kernel's OOM killer is a fault
        mode = self.choice()
        count = 1
        if mode == "automatic":
            rec = sigs.get(sig, {})
            recent = [t for t in st.get("uploads", []) if now - t < DAY]
            if now - rec.get("t", 0) < SIG_WINDOW or len(recent) >= AUTO_PER_DAY:
                sigs[sig] = dict(rec, n=rec.get("n", 0) + 1)   # counted, not sent again
                self._save_state(st)
                return None
            count = 1 + rec.get("n", 0)
        data, meta, text = self.build(ev, bt, sig, count)
        if mode == "automatic":
            with self.reports.lock:
                res = self.reports.deliver(data, meta)
            st["uploads"] = [t for t in st.get("uploads", []) if now - t < DAY] + [now]
            sigs[sig] = {"t": now, "n": 0}
            sigs = {k: v for k, v in sigs.items() if now - v.get("t", now) < 7 * DAY or v.get("n")}
            st["sigs"] = sigs
            self._save_state(st)
            if res["state"] != "refused":
                self._keep_text(dict(meta, state=res["state"]), text)   # the summary stays on the page for the user to read
            return dict(meta, state=res["state"])
        # ask / never: one record per signature, the repeat count goes up
        for old in self.list():
            if old.get("signature") == meta["signature"] and not old.get("state"):
                self._write_meta(dict(old, count=old.get("count", 1) + 1, created=meta["created"]))
                return old
        self._store(meta, data, text)
        return meta

    # -- the kept records
    def _store(self, meta, data, text):
        os.makedirs(self.dir, exist_ok=True)
        base = os.path.join(self.dir, meta["code"])
        with open(base + ".zip.part", "wb") as f:
            f.write(data)
        open(base + ".txt", "w").write(text)
        open(base + ".json", "w").write(json.dumps(meta))
        os.replace(base + ".zip.part", base + ".zip")

    def _keep_text(self, meta, text):
        """auto + sent: only the summary stays (no zip), so the list can show 'sent' ones; the newest few."""
        os.makedirs(self.dir, exist_ok=True)
        base = os.path.join(self.dir, meta["code"])
        open(base + ".txt", "w").write(text)
        open(base + ".json", "w").write(json.dumps(meta))

    def _write_meta(self, meta):
        open(os.path.join(self.dir, meta["code"] + ".json"), "w").write(json.dumps(meta))

    def _prune(self):
        """Newest KEEP[choice] records; older than 30 days go. Only report-named files directly in the records folder."""
        if not os.path.isdir(self.dir):
            return []
        removed = []
        metas = self.list()
        keep = KEEP[self.choice()]
        for i, m in enumerate(metas):
            if i >= keep or self.now() - m.get("created", 0) > KEEP_AGE:
                removed += self._drop(m["code"])
        have = {}
        for n in os.listdir(self.dir):
            m = R._QUEUE_FILE.match(n)
            if m:
                have.setdefault(m.group(1), set()).add(m.group(2))
        for code, exts in have.items():   # a zip or summary whose record is gone, and dead .part files
            if "json" not in exts or not exts & {"zip", "txt"}:
                removed += self._drop(code)
            elif "zip.part" in exts:
                removed += self._drop_part(code)
        return removed

    def _drop_part(self, code):
        p = os.path.join(self.dir, code + ".zip.part")
        try:
            os.unlink(p)
            return [p]
        except OSError:
            return []

    def _drop(self, code):
        gone = []
        for ext in (".zip", ".json", ".txt", ".zip.part"):
            p = os.path.join(self.dir, code + ext)
            if os.path.isfile(p) and not os.path.islink(p):
                try:
                    os.unlink(p)
                    gone.append(p)
                except OSError:
                    pass
        return gone

    def list(self):
        """Metas, newest first. A record is a .json whose code is report-shaped."""
        out = []
        if not os.path.isdir(self.dir):
            return out
        for n in os.listdir(self.dir):
            m = R._QUEUE_FILE.match(n)
            if m and m.group(2) == "json":
                try:
                    meta = json.load(open(os.path.join(self.dir, n)))
                    if isinstance(meta, dict) and meta.get("code") == m.group(1):
                        out.append(meta)
                except (OSError, ValueError):
                    pass
        return sorted(out, key=lambda m: m.get("created", 0), reverse=True)

    def waiting(self):
        """Records that can still be sent (they have their zip and were not sent)."""
        return [m for m in self.list() if os.path.isfile(os.path.join(self.dir, m["code"] + ".zip"))]

    def current(self, code=None):
        w = self.waiting()
        if code:
            return next((m for m in w if m["code"] == code), None)
        return w[0] if w else None

    # -- the Reports page (settings schema `crashes.*`)
    def status(self):
        w = self.waiting()
        cur = w[0] if w else None
        return {"choice": self.choice(), "waiting": len(w), "waiting_text": str(len(w)) if w else "None",
                "next": cur["title"] if cur else "Nothing waiting", "next_code": cur["code"] if cur else ""}

    def show(self, code=None):
        m = self.current(code) or (self.list()[0] if self.list() and not code else None)
        if not m:
            return {"text": "No crash reports."}
        try:
            return {"text": open(os.path.join(self.dir, m["code"] + ".txt")).read()}
        except OSError:
            return {"text": m.get("title", "")}

    def send(self, code=None):
        """Sends the record (the newest waiting one without a code). {"state": sent|queued|refused|none, "message"}"""
        with self.lock:
            m = self.current(code)
            if not m:
                return {"state": "none", "message": "Nothing to send."}
            try:
                data = open(os.path.join(self.dir, m["code"] + ".zip"), "rb").read()
            except OSError:
                self._drop(m["code"])
                return {"state": "none", "message": "Nothing to send."}
            with self.reports.lock:
                res = self.reports.deliver(data, m)
            self._drop(m["code"])   # sent, refused for good, or handed to report.py's queue: this copy is done
            return res

    def send_one(self, code, include_logs=True):
        """Send for one named record, from Connect over the USB bridge (same path as the applet's Send; the `never` choice does not matter, the user asked).
        include_logs=False sends it without the logs/ entries. A record that is already sent (auto) answers with its state and uploads nothing.
        {"state": sent|queued|refused|none, "code", "message"}; ValueError("not_found") for a code we do not have."""
        with self.lock:
            m = next((x for x in self.list() if x["code"] == code), None)
            if m is None:
                raise ValueError("not_found")
            zp = os.path.join(self.dir, code + ".zip")
            if not os.path.isfile(zp):
                return {"state": m.get("state") or "none", "code": code, "message": "Already handled."}
            try:
                data = open(zp, "rb").read()
                if not include_logs:
                    data = strip_logs(data)
                    m = dict(m, sections=[s for s in m.get("sections", []) if s != "logs"])    # the upload says what is in the file
            except (OSError, zipfile.BadZipFile):
                self._drop(code)
                return {"state": "none", "code": code, "message": "Nothing to send."}
            with self.reports.lock:
                res = self.reports.deliver(data, m)
            self._drop(code)
            return dict(res, code=res.get("code") or code)

    def send_all(self):
        n = 0
        while self.current():
            r = self.send()
            n += 1 if r["state"] in ("sent", "queued") else 0
            if r["state"] == "none":
                break
        return {"sent": n, "message": "Sent %d." % n if n else "Nothing to send."}

    def delete(self, code=None):
        with self.lock:
            m = self.current(code)
            if not m:
                return {"deleted": 0}
            self._drop(m["code"])
            return {"deleted": 1}

    def delete_all(self):
        with self.lock:
            n = 0
            for m in self.list():
                n += 1 if self._drop(m["code"]) else 0
            return {"deleted": n}

    def summaries(self, limit=20):
        """The read-only list the USB bridge gives Connect: title, kind, signature, time, count, whether it was sent. No logs, no zips."""
        return [{k: m.get(k) for k in ("code", "title", "kind", "signature", "created", "count", "state", "auto")} for m in self.list()[:limit]]

    def log_bundle(self, max_bytes=200_000):
        """The scrubbed logs Connect may attach (only when the user asks it to): {name: text}, within max_bytes in total."""
        max_bytes = max(1000, min(int(max_bytes), 220_000))   # one bridge reply: the USB request fits in a single transfer
        sc = self.reports.scrubber()
        out, left = {}, max_bytes
        for u in self.reports.units:
            t = sc(R.tail_lines(self.journal(u, LOG_LINES), LOG_LINES))
            if t.strip():
                out["journal-%s.txt" % u] = t[-left:] if left > 0 else ""
                left -= len(out["journal-%s.txt" % u])
        for src, arc in self.reports.files:
            t = self.reports._read_tail(src, LOG_LINES)
            if t:
                out[arc] = sc(t)[-max(left, 0):]
                left -= len(out[arc])
        return {"files": {k: v for k, v in out.items() if v}, "release": {"version": str(self.reports.release.get("version", "dev")),
                                                                              "build": self.reports.release.get("build", 0)}}

    # -- boot leftovers (kind boot)
    def boot_event(self):
        """One event for the last start's leftovers, or None: pstore files (a kernel panic or oops), a watchdog reset reason, FATAL lines in last-boot.log.
        pstore files are removed once read (they are the kernel's own scratch area)."""
        found, text = [], []
        try:
            for n in sorted(os.listdir(self.pstore)):
                p = os.path.join(self.pstore, n)
                if re.match(r"^(dmesg|console|pmsg|ftrace)-[A-Za-z0-9_\-]+-\d+$", n) and os.path.isfile(p):
                    found.append("pstore " + n.split("-")[0])
                    if n.startswith("dmesg"):
                        text.append(R.tail_lines(open(p, errors="replace").read(), 60))
                    try:
                        os.unlink(p)
                    except OSError:
                        pass
        except OSError:
            pass
        try:
            if int(open(self.watchdog).read().strip() or 0) & 0x20:
                found.append("watchdog reset")
        except (OSError, ValueError):
            pass
        try:
            bad = [ln for ln in open(self.boot_log, errors="replace").read().splitlines() if re.search(r"\b(FATAL|FAILED|panic)\b", ln)][:10]
            if bad:
                found.append("boot log failure")
                text.append("\n".join(bad))
        except OSError:
            pass
        if not found:
            return None
        return {"kind": "boot", "process": "boot", "found": found, "boot_text": "\n".join(text)[-6000:], "time": int(self.now())}

    def ingest_boot(self):
        ev = self.boot_event()
        if ev:
            crashwatch.write_event(ev, self.spool, self.now())
        return ev

    def loop(self, every=5):
        self.ingest_boot()
        while True:
            try:
                self.ingest()
                sweep_cores(self.core_dirs, self.now())
            except Exception:  # noqa: BLE001
                pass
            time.sleep(every)


def note_failure(process, step, code, detail=None, spool=None):
    """For code inside sysbridge and its helpers: a failure the user did not cause becomes an event. Codes outside FAIL_CODES are answers, not failures."""
    if str(code) in FAIL_CODES:
        return crashwatch.record_error(process, step, code, detail, spool)
    return None
