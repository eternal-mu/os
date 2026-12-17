"""The updater. Synchronous methods; the sysbridge hook (api.py) runs the long ones on a thread.

Invariants (each has a test):
  * the booted slot and the slot the bootloader will try next are never written
  * nothing is switched until the whole inactive slot has been read back and matched against the signed hashes
  * the manifest is verified (signature first) before any field of it is used, every time it is loaded
  * state is written atomically; a crash at any point leaves the old slot active and bootable
"""
import contextlib
import hashlib
import json
import os
import shutil
import time
import urllib.parse

from . import API, manifest as mf
from .bootctl import other
from .errors import OtaError
from .transfer import FileSink, HttpFetcher, extract_tar, hash_sink, stream_into

SCHEMA = 1
MAX_SIG = 4096
NOT_PUBLISHED = (401, 403, 404)   # HTTP answers that mean "nothing for this device on that host (yet)", not "could not look"


def _sync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


class Config:
    def __init__(self, state_dir, pubkeys, device, release, manifest_urls=None, store_path=None, store_schema=1, channel="stable",
                 allow_http=False, hosts=()):
        """release: what the running image says about itself: {version, build, system_sha256, boot_sha256, boot_rev}.
        manifest_urls: {channel: absolute URL of that channel's signed manifest.json}; the signature is at <url>.sig and blob URLs in
        the manifest resolve against it. hosts: extra host[:port] a manifest may name blobs on (default: the manifest's own host).
        allow_http: tests only (a local server); a device is HTTPS only."""
        self.state_dir, self.pubkeys, self.device, self.release = state_dir, pubkeys, device, release
        self.manifest_urls, self.store_path, self.store_schema, self.channel = dict(manifest_urls or {}), store_path, store_schema, channel
        self.allow_http, self.hosts = allow_http, tuple(hosts)


class Engine:
    def __init__(self, cfg, bootctl, fetcher=None, clock=time.time):
        self.cfg, self.bc, self.clock = cfg, bootctl, clock
        self.fetcher = fetcher or HttpFetcher(allow_http=cfg.allow_http)
        self.dir = cfg.state_dir
        os.makedirs(self.dir, exist_ok=True)
        self.path = os.path.join(self.dir, "state.json")
        self.st = self._load()
        self.cancelled = False
        self.guard = None  # callable -> error code string or None; set by sysbridge (a pending sleep-resume blocks switch/rollback)
        self.progress = None  # live, in memory: {"piece","done","total"}
        self.reconcile()

    # ---- state ---------------------------------------------------------------------------------------------------
    def _fresh(self):
        r, booted = self.cfg.release, self.bc.booted()
        slot = {"valid": True, "good": True, "version": r["version"], "build": r["build"],
                "system_sha256": r.get("system_sha256"), "boot_sha256": r.get("boot_sha256"), "boot_rev": r.get("boot_rev")}
        return {"schema": SCHEMA, "channel": self.cfg.channel, "auto": False, "slots": {booted: slot, other(booted): None},
                "pending": None, "staged": None, "update": None, "last_result": None, "failed_builds": [], "last_error": None}

    def _load(self):
        try:
            with open(self.path) as f:
                st = json.load(f)
            if st.get("schema") == SCHEMA:
                return st
        except (OSError, ValueError):
            pass
        return self._fresh()

    def _save(self):
        tmp = self.path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(self.st, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, self.path)
        _sync_dir(self.dir)

    # ---- boot reconciliation: run at every start ---------------------------------------------------------------------
    def reconcile(self):
        st, booted = self.st, self.bc.booted()
        p = st["pending"]
        if st["slots"].get(booted) is None:  # state lost or never written for this slot: trust the image's own release.json
            st["slots"][booted] = self._fresh()["slots"][self.bc.booted()]
        if p:
            if p.get("kind") != "rollback" and (booted == p["slot"] or self.bc.active() == p["slot"] or p.get("switched")):
                self._record_release(p["build"])
            if booted == p["slot"]:
                if p.get("kind") == "rollback" or self.bc.is_successful(booted):
                    self._finish_pending(ok=True)
                # else: running the new slot, waiting for mark_good()
            elif self.bc.active() == p["slot"]:
                pass  # switched, not rebooted yet
            elif p.get("switched") and self.bc.is_unbootable(p["slot"]):  # the bootloader gave up on the new slot and fell back
                self._finish_pending(ok=False)
            else:  # power failed between saving state and set_active(): the switch never happened
                st["pending"] = None
        # Older state files have no floor. Recover what we can from installed and failed releases.
        self._record_release(self.cfg.release["build"])
        for slot in st["slots"].values():
            if slot and slot.get("good"):
                self._record_release(slot["build"])
        for build in st["failed_builds"]:
            self._record_release(build)
        self._restore_store_if_newer()
        self._save()

    def _record_release(self, build):
        self.st["release_high_water"] = max(build, self.st.get("release_high_water", 0))

    def _new_release(self, build):
        return build > self.st["release_high_water"]

    def _finish_pending(self, ok):
        st, p = self.st, self.st["pending"]
        if ok:
            if p.get("kind") == "rollback":
                self.bc.mark_successful(self.bc.booted())
            st["slots"][p["slot"]].update(valid=True, good=True)
            st["last_result"] = {"kind": "rolled_back_by_user" if p.get("kind") == "rollback" else "updated",
                                 "build": p["build"], "version": p["version"], "at": self.clock()}
        else:
            st["slots"][p["slot"]] = dict(st["slots"][p["slot"]] or {}, valid=False, good=False)
            if p["build"] not in st["failed_builds"]:
                st["failed_builds"].append(p["build"])
            st["last_result"] = {"kind": "rolled_back", "build": p["build"], "version": p["version"], "reason": "boot_failed", "at": self.clock()}
        st["pending"] = None
        st["staged"] = None
        st["update"] = None

    def _restore_store_if_newer(self):
        sp, bk = self.cfg.store_path, os.path.join(self.dir, "backup", "settings.json")
        if not sp or not os.path.exists(sp) or not os.path.exists(bk):
            return
        try:
            with open(sp) as f:
                live = json.load(f).get("schema", 0)
        except (OSError, ValueError):
            live = None
        if live is not None and live > self.cfg.store_schema:
            shutil.copyfile(bk, sp + ".tmp")
            os.replace(sp + ".tmp", sp)

    # ---- status ----------------------------------------------------------------------------------------------------
    def current(self):
        return self.st["slots"][self.bc.booted()]

    def previous(self):
        s = self.st["slots"].get(other(self.bc.booted()))
        return s if s and s.get("valid") and s.get("good") else None

    def status(self):
        st, cur, booted = self.st, self.current(), self.bc.booted()
        p, upd = st["pending"], st["update"]
        if upd and upd.get("available") and not self._new_release(upd["build"]):
            upd = None
        if p and booted == p["slot"] and p.get("kind") != "rollback":
            state = "unconfirmed"
        elif p and self.bc.active() == p["slot"]:
            state = "reboot_required"
        elif st["staged"] and st["staged"].get("verified") and self._new_release(st["staged"]["build"]):
            state = "ready"
        elif self.progress:
            state = "downloading"
        elif upd and upd.get("available"):
            state = "available"
        else:
            state = "idle"
        prev = self.previous()
        return {"ota": API, "state": state, "version": cur["version"], "build": cur["build"], "slot": booted,
                "channel": st["channel"], "auto": st["auto"], "update": upd,
                "pending_update": bool(p and p.get("kind") == "update" and p["slot"] != booted),
                "can_rollback": bool(prev) and self.bc.active() == booted and not self.bc.is_unbootable(other(booted)),
                "previous": {"version": prev["version"], "build": prev["build"]} if prev else None,
                "progress": dict(self.progress) if self.progress else None,
                "last_result": st["last_result"], "last_error": st["last_error"]}

    def set_channel(self, channel):
        if channel not in mf.CHANNELS:
            raise OtaError("bad_value", "channel")
        if channel != self.st["channel"]:
            self.st.update(channel=channel, update=None, staged=None)
            self._save()

    def set_auto(self, on):
        if not isinstance(on, bool):
            raise OtaError("bad_value", "auto")
        self.st["auto"] = on
        self._save()

    # ---- check ---------------------------------------------------------------------------------------------------------
    def _manifest_paths(self):
        return os.path.join(self.dir, "manifest.json"), os.path.join(self.dir, "manifest.json.sig")

    def _manifest_url(self, ch):
        u = self.cfg.manifest_urls.get(ch)
        if not u:
            raise OtaError("bad_config", f"no manifest_url for channel {ch}")
        return u

    def _blob_url(self, p):
        """Absolute URL of a piece: its (signed) url resolved against the channel's manifest URL. The host must be the manifest's own
        or one the config lists: a signed manifest naming some other host is refused before any request."""
        murl = self._manifest_url(self.st["channel"])
        url = urllib.parse.urljoin(murl, p["url"])
        ok = {urllib.parse.urlsplit(murl).netloc.lower(), *(h.lower() for h in self.cfg.hosts)}
        if urllib.parse.urlsplit(url).netloc.lower() not in ok:
            raise OtaError("bad_host", urllib.parse.urlsplit(url).netloc)
        return url

    def _load_manifest(self, raw, sig):
        m = mf.parse(raw, sig, self.cfg.pubkeys, self.st["channel"], self.cfg.device, now=self.clock())
        if m["expires"] is None and self.st.get("expires_seen"):
            # SR-13: once this device has seen a manifest with a signed expiry, one without is a replay of a pre-expiry manifest
            raise OtaError("expired", "manifest has no expiry")
        return m

    def check(self):
        ch = self.st["channel"]
        try:
            url = self._manifest_url(ch)
            try:
                raw = self.fetcher.get(url, mf.MAX_MANIFEST)
                sig = self.fetcher.get(url + ".sig", MAX_SIG).decode("ascii", "replace")
            except OtaError as e:
                if e.code != "network":
                    raise
                # The host answered 404/401/403 (not published yet, or a private repo: beta.1 cards look on eternal-mu/os, docs/ota.md): plain
                # "no update right now". No connection, DNS, timeout, a dropped transfer or a 5xx: the same but `unreachable`, so a MANUAL check can say
                # it could not look (update_bridge, the Settings apps) while the automatic one stays silent. Neither stores an error or caches anything:
                # the next check (the page, the auto update) just asks again. A manifest that IS there but wrong (signature, channel, size) is an error below.
                self.st["last_error"] = None
                self._save()
                info = {"available": False, "checked_at": self.clock(), "channel": ch}
                if e.http not in NOT_PUBLISHED:
                    info["unreachable"] = True
                return info
            m = self._load_manifest(raw, sig)
        except OtaError as e:
            self.st["last_error"] = e.code
            self._save()
            raise
        if m["expires"] is not None:
            self.st["expires_seen"] = True
        # SR-13: a component never goes below the highest version a verified manifest has offered; an older entry is dropped (the OS update is unaffected)
        floor, refused, comps = self.st.setdefault("component_floor", {}), [], {}
        for name, c in m["components"].items():
            k, f = mf.version_key(c["version"]), mf.version_key(floor.get(name))
            if k is not None and f is not None and k < f:
                refused.append(name)
                continue
            comps[name] = c
            if k is not None and (f is None or k > f):
                floor[name] = c["version"]
        self.st["components"] = comps  # the verified manifest's side files (hbmenu): known even when there is no OS update
        cur = self.current()["build"]
        info = {"available": False, "checked_at": self.clock(), "channel": ch}
        if refused:
            info["components_refused"] = refused
        if self._new_release(m["build"]):
            if m["min_build"] > cur:
                info.update(blocked="too_old", min_build=m["min_build"])
            else:
                boot_same = m["boot"]["sha256"] == self.current().get("boot_sha256")
                info.update(available=True, version=m["version"], build=m["build"], notes=m["notes"], released=m["released"],
                            manifest_sha256=hashlib.sha256(raw).hexdigest(),
                            download_bytes=m["system"]["size"] + (0 if boot_same else m["boot"]["size"]), boot_changed=not boot_same)
            for path, data in zip(self._manifest_paths(), (raw, sig.encode())):
                with open(path + ".tmp", "wb") as f:
                    f.write(data)
                os.replace(path + ".tmp", path)
        self.st["update"], self.st["last_error"] = info, None
        if self.st["staged"] and self.st["staged"].get("manifest_sha256") != info.get("manifest_sha256"):
            self.st["staged"] = None  # a newer release replaced what was being fetched
        self._save()
        return info

    def component(self, name):
        """The last checked manifest's side file `name` (`hbmenu`) with its URL made absolute, or None. Only a manifest whose signature verified is ever recorded."""
        c = (self.st.get("components") or {}).get(name)
        return dict(c, url=self._blob_url(c)) if c else None

    def fetch_component(self, entry, limit):
        """The bytes behind a `component()` entry. The caller checks size and sha256 (the host is untrusted: the signed hash is what counts)."""
        return self.fetcher.get(entry["url"], limit)

    # ---- stage: download + write + verify ----------------------------------------------------------------------
    def _check_free_to_write(self):
        booted, act = self.bc.booted(), self.bc.active()
        p = self.st["pending"]
        if p and p.get("kind") != "rollback":
            raise OtaError("busy", "an update is waiting for reboot or confirmation")
        if act != booted:
            raise OtaError("busy", "a slot switch is pending")
        if not self.bc.is_successful(booted):
            raise OtaError("busy", "the running slot is not confirmed yet")
        return other(booted)

    def stage(self):
        """Fetch what the cached, verified manifest names into the inactive slot; read it back; do not switch."""
        mp, sp = self._manifest_paths()
        try:
            with open(mp, "rb") as f, open(sp) as g:
                raw = f.read(mf.MAX_MANIFEST + 1)
                m = self._load_manifest(raw, g.read(MAX_SIG + 1))
        except OSError:
            raise OtaError("nothing_to_apply", "run check first")
        target = self._check_free_to_write()
        cur = self.current()
        if not self._new_release(m["build"]):
            raise OtaError("nothing_to_apply")
        if m["min_build"] > cur["build"]:
            raise OtaError("too_old")
        update = self.st["update"] or {}
        digest = hashlib.sha256(raw).hexdigest()
        if (not update.get("available") or update.get("build") != m["build"]
                or update.get("manifest_sha256", digest) != digest):
            raise OtaError("nothing_to_apply", "run check first")
        assert target != self.bc.booted() and target != self.bc.active()  # the one guard that must never be removed
        self.cancelled = False
        sg = self.st["staged"]
        if not sg or sg.get("manifest_sha256") != digest or sg.get("slot") != target:
            sg = self.st["staged"] = {"build": m["build"], "version": m["version"], "slot": target,
                                     "manifest_sha256": digest, "system_off": 0, "boot_off": 0, "verified": False}
        sg["verified"] = False
        self.st["slots"][target] = dict(self.st["slots"].get(target) or {}, valid=False, good=False)
        self._save()
        try:
            self.bc.mark_unbootable(target)  # an interrupted write must never be bootable
            self._write_piece(m, "system", m["system"], target, sg)
            booted_slot = self.st["slots"][self.bc.booted()]
            if m["boot"]["sha256"] == booted_slot.get("boot_sha256") and m["boot"]["kind"] == "raw":
                self._copy_boot(m["boot"], self.bc.booted(), target)
            else:
                self._write_piece(m, "boot", m["boot"], target, sg)
        except OtaError as e:
            self.st["last_error"] = e.code
            raise
        finally:
            self.progress = None
            self._save()
        sg["verified"] = True
        self.st["slots"][target] = {"valid": True, "good": False, "version": m["version"], "build": m["build"],
                                    "system_sha256": m["system"]["sha256"], "boot_sha256": m["boot"]["sha256"], "boot_rev": m["boot"]["rev"]}
        self.st["last_error"] = None
        self._save()
        return {"slot": target, "version": m["version"], "build": m["build"]}

    def _tick(self, piece, total, sg, key):
        last = [0]

        def cb(off):
            if self.cancelled:
                raise OtaError("cancelled")
            self.progress = {"piece": piece, "done": off, "total": total}
            sg[key] = off
            if off - last[0] >= 4 << 20 or off >= total:
                last[0] = off
                self._save()
        return cb

    def _write_piece(self, m, piece, p, target, sg):
        key = f"{piece}_off"
        tar_dir = None
        if piece == "boot" and p["kind"] == "tar":
            os.makedirs(os.path.join(self.dir, "staging"), exist_ok=True)
            sink = FileSink(os.path.join(self.dir, "staging", "boot.tar"), create=True)
            tar_dir = self.bc.target("boot", target)
        else:
            sink = FileSink(self.bc.target(piece, target))
        try:
            if tar_dir is None and sink.capacity() < p["size"]:
                raise OtaError("too_big", f"{piece} is {p['size']} bytes, slot holds {sink.capacity()}")
            off = sg.get(key, 0)
            if off >= p["size"] or off < 0:
                off = 0
            if off:  # resume: only trust bytes that really are on disk
                if sink.capacity() < off:
                    off = 0
            while off < p["size"]:
                resp = self.fetcher.open(self._blob_url(p), off)  # always the original URL: a redirect is followed afresh on resume
                try:
                    if resp.status == 416:
                        if not off:
                            raise OtaError("network", "server rejected a request from the start of the blob")
                        off = 0
                        sg[key] = 0
                        continue
                    if resp.status == 200 and off:
                        off = 0  # server ignored Range: start over
                    elif resp.status == 206 and resp.start != off:
                        raise OtaError("network", "server resumed at the wrong offset")
                    off = stream_into(resp, sink, off, p["size"], self._tick(piece, p["size"], sg, key))
                finally:
                    resp.close()
            # verify before anything can be switched: read back what is now on the slot
            digest, got = hash_sink(sink, p["size"])
            if got != p["size"] or digest != p["sha256"]:
                sg[key] = 0
                raise OtaError("hash_mismatch", piece)
            if tar_dir is not None:
                sink.truncate(p["size"])
                new = tar_dir.rstrip("/") + ".new"
                extract_tar(sink.path, new)
                old = tar_dir.rstrip("/") + ".old"
                shutil.rmtree(old, ignore_errors=True)
                if os.path.exists(tar_dir):
                    os.rename(tar_dir, old)
                os.rename(new, tar_dir)
                shutil.rmtree(old, ignore_errors=True)
                os.unlink(sink.path)
        finally:
            sink.close()

    def _copy_boot(self, p, src_slot, dst_slot):
        """Boot piece unchanged: copy it from the booted slot instead of downloading it again, then verify the copy."""
        src, dst = FileSink(self.bc.target("boot", src_slot)), FileSink(self.bc.target("boot", dst_slot))
        try:
            off = 0
            while off < p["size"]:
                b = src.read_at(off, min(1 << 20, p["size"] - off))
                if not b:
                    raise OtaError("hash_mismatch", "boot copy short")
                dst.write_at(off, b)
                off += len(b)
            dst.sync()
            if hash_sink(dst, p["size"]) != (p["sha256"], p["size"]):
                raise OtaError("hash_mismatch", "boot copy")
        finally:
            src.close()
            dst.close()

    # ---- switch / confirm / rollback ----------------------------------------------------------------------------
    def _activate_pending(self):
        pending = self.st["pending"]
        try:
            self.bc.set_active(pending["slot"])
        except OtaError:
            # A backend can report an error after writing the switch. Keep the record if the result is uncertain.
            with contextlib.suppress(OtaError):
                if self.bc.active() == pending["from"]:
                    self.st["pending"] = None
                    self._save()
            raise

    def switch(self):
        """Make the staged slot the next boot. The caller reboots."""
        self.check_guard()
        sg = self.st["staged"]
        booted = self.bc.booted()
        if not sg or not sg.get("verified") or not self._new_release(sg["build"]):
            raise OtaError("nothing_staged")
        target = sg["slot"]
        slot = self.st["slots"].get(target)
        if target == booted or self.bc.active() != booted or not slot or not slot.get("valid"):
            raise OtaError("busy")
        self._backup_store()
        self.st["pending"] = {"slot": target, "from": booted, "build": sg["build"], "version": sg["version"], "kind": "update", "switched": False}
        self._save()  # state first: if power fails between the two writes, reconcile() sees pending that never switched
        self._activate_pending()
        self.st["pending"]["switched"] = True
        self._record_release(sg["build"])
        self._save()
        return {"reboot_required": True, "slot": target, "version": sg["version"]}

    def mark_good(self):
        """Called once the new system has proved itself (HOME alive). Confirms the booted slot with the bootloader."""
        booted = self.bc.booted()
        self.bc.mark_successful(booted)
        s = self.st["slots"][booted]
        s["good"], s["valid"] = True, True
        if self.st["pending"] and self.st["pending"]["slot"] == booted:
            self._finish_pending(ok=True)
        self._save()
        return {"slot": booted, "version": s["version"]}

    def check_guard(self):
        code = self.guard() if self.guard else None
        if code:
            raise OtaError(code, "a saved game state is waiting to resume (docs/sleep.md)")

    def rollback(self):
        self.check_guard()
        booted, prev_slot = self.bc.booted(), other(self.bc.booted())
        p = self.st["pending"]
        if (p and p.get("kind") != "rollback" and booted != p["slot"]) or self.bc.active() != booted:
            raise OtaError("busy", "a switch is already pending")
        prev = self.previous()
        if not prev:
            raise OtaError("no_previous")
        if self.bc.is_unbootable(prev_slot):
            raise OtaError("no_previous", "previous slot is unbootable")
        self.st["pending"] = {"slot": prev_slot, "from": booted, "build": prev["build"], "version": prev["version"], "kind": "rollback", "switched": False}
        self.st["staged"] = None
        self._save()
        self._activate_pending()
        try:
            self.bc.mark_successful(prev_slot)  # known good content: the bootloader must not count tries against it
        except OtaError:
            pass  # a HAL that only confirms the running slot: reconcile() confirms it after the reboot
        self.st["pending"]["switched"] = True
        self._save()
        return {"reboot_required": True, "slot": prev_slot, "version": prev["version"]}

    def _backup_store(self):
        sp = self.cfg.store_path
        if sp and os.path.exists(sp):
            directory = os.path.join(self.dir, "backup")
            os.makedirs(directory, exist_ok=True)
            path = os.path.join(directory, "settings.json")
            tmp = path + ".tmp"
            try:
                shutil.copyfile(sp, tmp)
                with open(tmp, "rb") as f:
                    os.fsync(f.fileno())
                os.replace(tmp, path)
                _sync_dir(directory)
            finally:
                with contextlib.suppress(FileNotFoundError):
                    os.unlink(tmp)

    # ---- scheduled work -------------------------------------------------------------------------------------------------
    def maintenance(self):
        """Auto-update: check, then fetch and verify the slot, never switch. Returns the status."""
        if self.st["auto"] and not self.st["pending"]:
            info = self.check()
            if info.get("available") and not (self.st["staged"] or {}).get("verified"):
                self.stage()
        return self.status()

    def prepare(self):
        """check (if nothing cached) -> stage. Leaves the slot written and verified, not switched."""
        if not (self.st["staged"] or {}).get("verified"):
            if not (self.st["update"] or {}).get("available"):
                if not self.check().get("available"):
                    raise OtaError("nothing_to_apply")
            self.stage()

    def apply(self, before_switch=None):
        """prepare -> switch. The caller reboots."""
        self.prepare()
        if before_switch is not None:
            before_switch()
        return self.switch()
