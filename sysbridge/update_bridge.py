"""update.* commands: the glue between the two update menus (Nintendo's System Settings > System Update through the NIM HLE in
Azahar, and our own settings app) and the OTA engine (../ota, `ota.*`). docs/system-update.md.

Rules:
  * One update at a time, whichever menu starts it. `update.start` while one runs does not start a second; it answers
    `{started:false, running:true, owner}` and the caller just shows `update.status` (the second menu sees the first one's progress).
  * The state combines the engine's download progress with the shared worker's checks and save backup.
  * Every failure leaves `status.error` = {ota, code, result, text}: the engine's error code, the short code the 3DS error screen
    shows, the 32-bit result the NIM HLE returns, and a plain-English line. ERRORS below is the one table (also in the doc).
"""
import os
import threading
import time

from backends import WifiError

try:
    from ota.errors import OtaError
except ImportError:  # sysbridge is also run from its own directory
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
    from ota.errors import OtaError

NIM_MODULE = 52  # Azahar's ErrorModule::NIM
LEVEL_PERMANENT, SUMMARY_INVALID_STATE, SUMMARY_NOT_FOUND, SUMMARY_OUT_OF_RESOURCE, SUMMARY_INTERNAL, SUMMARY_CANCELED = 27, 5, 4, 3, 11, 9

# ota error -> (description, summary, text). The 3DS error screen shows "<module>-<description>" built from the result's
# fields (module 52 = NIM), so the code a user reads out is `052-<description>`.
ERRORS = {
    "network":             (901, SUMMARY_NOT_FOUND, "Could not reach the update server."),
    "no_connection":       (902, SUMMARY_NOT_FOUND, "No Internet connection."),
    "check_failed":        (905, SUMMARY_NOT_FOUND, "Couldn't check for updates. Check Wi-Fi and try again."),   # a manual check found no connection (ota check: unreachable)
    "empty_manifest":      (903, SUMMARY_NOT_FOUND, "The update server has no release yet."),
    "clock":               (904, SUMMARY_INVALID_STATE, "Set the date and time, then check for updates again."),
    "bad_signature":       (910, SUMMARY_INVALID_STATE, "The update is not signed by a trusted key."),
    "unsigned":            (911, SUMMARY_INVALID_STATE, "The update has no signature."),
    "bad_manifest":        (912, SUMMARY_INVALID_STATE, "The update description is damaged."),
    "unsupported_format":  (913, SUMMARY_INVALID_STATE, "This update needs a newer system."),
    "wrong_channel":       (914, SUMMARY_INVALID_STATE, "The update is for a different channel."),
    "expired":             (917, SUMMARY_INVALID_STATE, "The update information is out of date. Check again later."),
    "bad_host":            (915, SUMMARY_INVALID_STATE, "The update is hosted on a server this system does not trust."),
    "insecure_url":        (916, SUMMARY_INVALID_STATE, "The update is offered over an insecure connection."),
    "hash_mismatch":       (920, SUMMARY_INVALID_STATE, "The downloaded update is damaged."),
    "bad_blob":            (921, SUMMARY_INVALID_STATE, "The downloaded update is damaged."),
    "empty_image":         (922, SUMMARY_INVALID_STATE, "The downloaded update is empty."),
    "low_battery":         (930, SUMMARY_OUT_OF_RESOURCE, "Battery too low to update. Plug in the charger."),
    "no_space":            (940, SUMMARY_OUT_OF_RESOURCE, "Not enough free space for the update."),
    "saves_no_space":      (942, SUMMARY_OUT_OF_RESOURCE, "Free up %s MB so saves can be backed up first."),    # detail = MB to free (docs/saves.md)
    "saves_backup_failed": (943, SUMMARY_INTERNAL, "Saves could not be backed up, so the update was not started."),
    "too_big":             (941, SUMMARY_OUT_OF_RESOURCE, "The update does not fit this system."),
    "no_boot_for_device":  (950, SUMMARY_NOT_FOUND, "This update is not for this device."),
    "too_old":             (951, SUMMARY_INVALID_STATE, "This system is too old to update directly."),
    "slot_unavailable":    (960, SUMMARY_INVALID_STATE, "The other system slot is not available."),
    "bootctl_failed":      (961, SUMMARY_INTERNAL, "The bootloader refused the update."),
    "busy":                (962, SUMMARY_INVALID_STATE, "Another update step is running."),
    "nothing_staged":      (963, SUMMARY_INVALID_STATE, "Nothing downloaded to install."),
    "resume_pending":      (964, SUMMARY_INVALID_STATE, "Resume your saved game before updating."),
    "game_running":        (965, SUMMARY_INVALID_STATE, "Save and close your game before updating."),
    "cancelled":           (970, SUMMARY_CANCELED, "The update was cancelled."),
    "ota_unavailable":     (990, SUMMARY_NOT_FOUND, "Updates are not set up on this system."),
    "bad_config":          (991, SUMMARY_INTERNAL, "The update settings are damaged."),
    "bad_keyfile":         (992, SUMMARY_INTERNAL, "The update keys are damaged."),
    "internal":            (999, SUMMARY_INTERNAL, "The update failed."),
}
ALIASES = {"nothing_to_apply": "internal", "no_previous": "internal", "bad_value": "internal"}


def result_code(description, summary, module=NIM_MODULE, level=LEVEL_PERMANENT):
    """The 3DS 32-bit result: description bits 0..9, module 10..17, summary 21..26, level 27..31."""
    return (description & 0x3FF) | (module & 0xFF) << 10 | (summary & 0x3F) << 21 | (level & 0x1F) << 27


def error_info(ota_code, detail=""):
    key = ALIASES.get(ota_code, ota_code)
    desc, summ, text = ERRORS.get(key) or ERRORS["internal"]
    if "%s" in text:
        text = text % (detail or "some")
    return {"ota": ota_code, "code": "%03d-%04d" % (NIM_MODULE, desc), "result": result_code(desc, summ), "text": text}


class UpdateBridge:
    """ota: ota.api.OtaApi. battery(): {percent, charging}. free_bytes(): free space on the data partition. reboot(): system reboot.
    All of these are injected so the unit tests drive every error without a device."""

    def __init__(self, ota, battery=None, free_bytes=None, reboot=None, min_battery=30, min_free=32 << 20, clock=time.time, saves=None,
                 game_running=None):
        self.ota, self.battery, self.free_bytes, self.do_reboot = ota, battery, free_bytes, reboot
        self.saves = saves      # saves.api.SavesApi: the saves are backed up before an update is applied (docs/saves.md)
        self.game_running = game_running
        self.min_battery, self.min_free, self.clock = min_battery, min_free, clock
        self.lock = threading.RLock()
        self.worker = None      # the thread running check -> precheck -> ota.apply
        self.owner = None       # who started the update glue is tracking: "nim" | "app"
        self.result = None      # "up_to_date" | "available" after a check with nothing running
        self.error = None
        self.applying = False   # ota.apply was started by us and its outcome is not yet reported
        self.sys_total = 0
        self.seq = 0            # bumps on every new run (a client can tell a fresh result from a stale one)

    # ---- the engine, through its own API ----------------------------------------------------------------------
    def _ota(self, cmd, **args):
        return self.ota.handle(cmd, args)

    def _engine_status(self):
        s = self._ota("ota.status")
        return s

    def _running(self, s=None):
        s = s or self._engine_status()
        return self.installing() or bool(s.get("busy"))

    def installing(self):
        return self.worker is not None and self.worker.is_alive()

    # ---- commands ----------------------------------------------------------------------------------------------
    def status(self):
        with self.lock:
            s = self._engine_status()
            out = {"seq": self.seq, "owner": self.owner, "version": s["version"], "build": s["build"], "channel": s["channel"],
                   "update": None, "progress": None, "error": None, "last_result": s.get("last_result"), "reboot_required": s["state"] == "reboot_required" and not s.get("busy")}
            upd = s.get("update") or {}
            if upd.get("available"):
                out["update"] = {k: upd.get(k) for k in ("version", "build", "notes", "released", "download_bytes")}
            prog = s.get("progress")
            if prog:
                if prog["piece"] == "system":
                    self.sys_total = prog["total"]
                done = prog["done"] + (self.sys_total if prog["piece"] == "boot" else 0)
                total = max(upd.get("download_bytes") or 0, done, prog["total"])
                out["progress"] = {"done": done, "total": total, "pct": int(100 * done / total) if total else 0}
            if s["state"] == "reboot_required" and s.get("busy"):
                # the engine saves 'pending' (state reboot_required) BEFORE bootctl.set_active; its thread is still busy until the mark is done.
                # A client that sees reboot_required may reboot at once and boot the old slot, so say "downloading" (all bytes in) until then.
                phase = "downloading"
                if out["progress"] is None:
                    out["progress"] = {"done": 1, "total": 1, "pct": 100}
            elif s["state"] == "reboot_required":
                phase = "reboot_required"
            elif self._running(s):
                phase = "downloading" if s.get("busy") else "checking"  # the engine thread only runs apply/prepare; check runs on ours
                if phase == "downloading" and out["progress"] is None:
                    out["progress"] = {"done": 0, "total": upd.get("download_bytes") or 0, "pct": 0}
            elif self.error:
                phase, out["error"] = "error", self.error
            elif self.applying and s["last_error"]:  # the engine thread failed after we handed it the job
                self.applying, self.error = False, error_info(s["last_error"])
                phase, out["error"] = "error", self.error
            elif self.result == "up_to_date":
                phase = "up_to_date"
            elif self.result == "available" or s["state"] == "available":
                phase = "available"
            else:
                phase = "idle"
            if phase == "reboot_required":
                self.applying = False
            out["phase"] = phase
            return out

    def check(self, owner="app"):
        """Check only (no download). Blocking; used by 'IsSystemUpdateAvailable' and the app's 'Check now'."""
        with self.lock:
            if self._running():
                return {"started": False, "running": True, "owner": self.owner, "status": self.status()}
            self._reset(owner)
        try:
            return {"started": True, "result": self._do_check(), "status": self.status()}
        except OtaError as e:
            with self.lock:
                self.error = error_info(e.code, e.detail)
            return {"started": True, "result": "error", "status": self.status()}

    def start(self, owner="app"):
        with self.lock:
            s = self._engine_status()
            if self._running(s) or s["state"] in ("reboot_required",):
                return {"started": False, "running": True, "owner": self.owner, "status": self.status()}
            self._reset(owner)
            self.worker = threading.Thread(target=self._run, daemon=True)
            self.worker.start()
        return {"started": True, "owner": owner, "seq": self.seq}

    def cancel(self):
        self._ota("ota.cancel")
        return {}

    def dismiss(self):
        """Forget a finished result/error (the menu that showed it is done with it)."""
        with self.lock:
            if not self._running():
                self.error, self.result, self.owner = None, None, None
        return {}

    def reboot(self, *, ordinary=False):
        with self.lock:
            status = self._engine_status()
            if ((not ordinary or status["pending_update"]) and status.get("busy")
                    or (self.installing() and status["state"] != "reboot_required")):
                raise OtaError("busy")
            if not ordinary and status["state"] != "reboot_required":
                raise OtaError("nothing_staged", "no update waiting for a reboot")
            if status["pending_update"]:
                self._guard_install()
            if self.do_reboot:
                self.do_reboot()
        return {}

    # ---- internals ---------------------------------------------------------------------------------------------
    def _reset(self, owner):
        self.seq += 1
        self.owner, self.error, self.result, self.applying, self.sys_total = owner, None, None, False, 0

    def _do_check(self):
        info = self._ota("ota.check")
        if info.get("blocked") == "too_old":
            raise OtaError("too_old")
        if info.get("unreachable"):   # the user asked (update.check / update.start): say it could not look; the automatic check (engine.maintenance) stays silent
            raise OtaError("check_failed")
        self.result = "available" if info.get("available") else "up_to_date"
        return self.result

    def _precheck(self):
        b = self.battery() if self.battery else None
        if b and b.get("present", True) and not b.get("charging") and b.get("percent", 100) < self.min_battery:
            raise OtaError("low_battery", "%d%% < %d%%" % (b["percent"], self.min_battery))
        if self.free_bytes is not None and self.free_bytes() < self.min_free:
            raise OtaError("no_space", "free space below %d bytes" % self.min_free)

    def _guard_install(self):
        self.ota.e.check_guard()
        if self.game_running is not None and self.game_running():
            raise OtaError("game_running")

    def _backup_saves(self):
        """The one hook of the saves backup: before ota.apply (so before anything is downloaded to the other slot or marked), back up the
        saves. No room -> refuse the update and say how much to free; any other failure refuses too (never update without the backup)."""
        if self.saves is None:
            return
        try:
            r = self.saves.backup_for_update(self._engine_status()["version"])
        except OtaError:
            raise
        except Exception:
            raise OtaError("saves_backup_failed")
        if r.get("status") == "skipped":
            raise OtaError("saves_no_space", str(r.get("free_mb", 1)))

    def _run(self):
        try:
            if self._do_check() == "up_to_date":
                return
            self._precheck()
            self._guard_install()
            self._backup_saves()
            self._guard_install()
            with self.lock:
                self.applying = True
                try:
                    self.ota.handle("ota.apply", {}, before_switch=self._guard_install)
                except OtaError:
                    self.applying = False
                    raise
            # ota.apply runs on the engine's thread from here; status() reports it until it ends
            while self._engine_status().get("busy"):
                time.sleep(0.2)
        except OtaError as e:
            with self.lock:
                self.error, self.applying = error_info(e.code, e.detail), False
        except OSError as e:
            with self.lock:
                self.error, self.applying = error_info("no_space" if getattr(e, "errno", 0) == 28 else "internal"), False
        except Exception:  # never leave the menu spinning on a glue bug
            with self.lock:
                self.error, self.applying = error_info("internal"), False

    def handle(self, cmd, req):
        if cmd == "update.status":
            return self.status()
        if cmd == "update.check":
            return self.check(req.get("source", "app"))
        if cmd == "update.start":
            return self.start(req.get("source", "app"))
        if cmd == "update.cancel":
            return self.cancel()
        if cmd == "update.dismiss":
            return self.dismiss()
        if cmd == "update.reboot":
            return self.reboot()
        if cmd == "power.reboot":
            return self.reboot(ordinary=True)
        raise ValueError("unknown_cmd")


def build(ota, battery, power, state_dir="/var/lib/eternalos", saves=None, game_running=None):
    """UpdateBridge for sysbridge, or None when this build has no OTA."""
    if ota is None:
        return None

    def free():
        st = os.statvfs(state_dir if os.path.isdir(state_dir) else "/")
        return st.f_bavail * st.f_frsize
    return UpdateBridge(ota, battery=battery.status, free_bytes=free, reboot=lambda: power.act("reboot"), saves=saves,
                        game_running=game_running)


def dispatch(api, cmd, req):
    if api is None:
        raise WifiError("ota_unavailable")
    try:
        return api.handle(cmd, req)
    except OtaError as e:
        raise WifiError(e.code, error_info(e.code, e.detail)["text"])
