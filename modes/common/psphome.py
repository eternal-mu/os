"""The PSP home on PPSSPP (ppsspp/, docs/spikes/psp-home.md): the private NAND, what PPSSPP is started with, the config that keeps it offline,
and the readers of the patched PPSSPP's control socket. Gated by device: only a device that lists `psp-home` has the `psp` home (tools/home_gate.py).

No Sony file is in the repo or the image. The firmware is the user's own updater EBOOT.PBP (<storage>/eternalos/system/psp/EBOOT.PBP); PPSSPP's own
firmware installer (the Firmware screen's code, run headless through ppsspp/patches) unpacks it into a private flash0/flash1 on the data partition. No key tooling.
That install replaces a directory, so every step here refuses first: the updater is checked before anything is touched, the install runs in a stage beside
the NAND, the stage must be complete before it takes the NAND's place, and a directory is only ever deleted when our own marker file is in it."""
import json, os, re, shutil, socket, subprocess, time

import modelib, retro, safeio

MIB = 1024 * 1024
MIN_UPDATER, MAX_UPDATER = 1 * MIB, 256 * MIB      # a real updater is tens of MiB; this only catches an empty, truncated or wrong file
MARKER = ".eternalos-psp-nand"                      # in a NAND tree we made: the updater (size, mtime) it came from
STAGE_MARKER = ".eternalos-psp-stage"               # in a stage or an old tree we made
STAGE_SUFFIX, OLD_SUFFIX = ".new", ".old"
SHELL = os.path.join("flash0", "vsh", "module", "vshmain.prx")   # the XMB itself: what makes the tree bootable
STATUS_FRESH_MS = 5000
MIN_DEPTH = 4                                       # a NAND path has at least this many components: never "/", "/home" or a user's home


class ProvisionError(Exception):
    """A refusal or a failure, in words the user can read. Never carries a path or the installer's output."""


def nand_dir(modes):
    """The private NAND root (holds flash0 and flash1): on the data partition, never on the card (modes.json psp.nand; $ETERNALOS_PSP_NAND for tests)."""
    return os.environ.get("ETERNALOS_PSP_NAND") or modes["modes"]["psp"]["nand"]


def updater_path(modes, storage):
    return f"{modelib.files_dir(storage)}/{modes['modes']['psp']['files']['updater']}"


def check_updater(path):
    """The size of a plausible updater EBOOT.PBP, else ProvisionError. A symlink, a directory, an empty or odd-sized file, or one without the PBP magic is refused."""
    try:
        st = os.lstat(path)
    except OSError:
        raise ProvisionError("The PSP updater file is not there.")
    if not os.path.isfile(path) or os.path.islink(path):
        raise ProvisionError("The PSP updater must be a plain file.")
    if not MIN_UPDATER <= st.st_size <= MAX_UPDATER:
        raise ProvisionError("That does not look like a PSP updater (wrong size).")
    try:
        with open(path, "rb") as f:
            magic = f.read(4)
    except OSError:
        raise ProvisionError("The PSP updater could not be read.")
    if magic != b"\0PBP":
        raise ProvisionError("That does not look like a PSP updater EBOOT.PBP.")
    return st.st_size


def _check_target(nand):
    if not isinstance(nand, str) or not nand or not os.path.isabs(nand) or os.path.normpath(nand) != nand:
        raise ProvisionError("The PSP firmware folder is not a safe path.")
    parts = [p for p in nand.split(os.sep) if p]
    if len(parts) < MIN_DEPTH:
        raise ProvisionError("The PSP firmware folder is not a safe path.")
    p = os.sep
    for part in parts:
        p = os.path.join(p, part)
        if os.path.islink(p):
            raise ProvisionError("The PSP firmware folder is not a safe path.")
    if os.path.lexists(nand) and not os.path.isdir(nand):
        raise ProvisionError("The PSP firmware folder is not a safe path.")


def _ours(d):
    """A directory we may delete: it has one of our markers, or it is empty."""
    try:
        return os.path.isdir(d) and not os.path.islink(d) and (os.path.isfile(os.path.join(d, MARKER)) or os.path.isfile(os.path.join(d, STAGE_MARKER)) or not os.listdir(d))
    except OSError:
        return False


def _drop(d):
    """Delete a directory tree that is ours; one that is not is left alone and refused."""
    if not os.path.lexists(d):
        return
    if not _ours(d):
        raise ProvisionError("A folder next to the PSP firmware is not ours, so it was left alone.")
    shutil.rmtree(d)


def _complete(root):
    """The tree PPSSPP's installer leaves: the shell is a plain, non-empty file, flash1 is there, and nothing in it is a link."""
    shell = os.path.join(root, SHELL)
    try:
        if os.path.islink(shell) or not os.path.isfile(shell) or os.path.getsize(shell) == 0: return False
        if not os.path.isdir(os.path.join(root, "flash1")): return False
        for r, ds, fs in os.walk(root):
            if any(os.path.islink(os.path.join(r, n)) for n in ds + fs): return False
    except OSError:
        return False
    return True


def installed(nand):
    """True when `nand` is a complete tree we made."""
    try:
        return os.path.isfile(os.path.join(nand, MARKER)) and not os.path.islink(nand) and _complete(nand)
    except OSError:
        return False


def _stamp(updater):
    st = os.stat(updater)
    return {"v": 1, "size": st.st_size, "mtime_ns": st.st_mtime_ns}


def write_marker(nand, updater):
    tmp = os.path.join(nand, MARKER + ".tmp")
    with open(tmp, "w") as f:
        json.dump(_stamp(updater), f)
    os.replace(tmp, os.path.join(nand, MARKER))


def _read_marker(nand):
    try:
        with open(os.path.join(nand, MARKER)) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


def needs_install(nand, updater):
    """No tree, an incomplete one, or one made from another updater file (size or time differs)."""
    if not installed(nand): return True
    try: return _read_marker(nand) != _stamp(updater)
    except OSError: return True


def provision(updater, nand, install, log=lambda m: None):
    """Install the firmware from `updater` into `nand`, replacing what is there. `install(updater, stage)` fills a fresh stage directory (PPSSPP's
    installer, run_installer). Order: check the updater and the target, clear a crashed run's leftovers (ours only), install into <nand>.new, require a
    complete tree, mark it, swap it in (<nand> becomes <nand>.old, then goes). Any failure leaves the old tree exactly as it was."""
    check_updater(updater)
    _check_target(nand)
    stage, old = nand + STAGE_SUFFIX, nand + OLD_SUFFIX
    if os.path.lexists(nand) and not (_ours(nand) or os.listdir(nand) == []):
        raise ProvisionError("The PSP firmware folder holds files that are not EternalOS's, so it was not touched.")
    for d in (stage, old):
        if os.path.lexists(d) and not _ours(d):
            raise ProvisionError("A folder next to the PSP firmware is not ours, so it was left alone.")
    parent = os.path.dirname(nand)
    os.makedirs(parent, exist_ok=True)
    if not os.path.lexists(nand) and os.path.isdir(old) and _complete(old):   # a crash between the two renames: the old tree is the one to keep
        os.replace(old, nand)
    _drop(stage); _drop(old)
    os.makedirs(stage)
    open(os.path.join(stage, STAGE_MARKER), "w").close()
    try:
        install(updater, stage)
        if not _complete(stage):
            raise ProvisionError("The PSP updater did not unpack into a usable firmware.")
        write_marker(stage, updater)
        os.remove(os.path.join(stage, STAGE_MARKER))
        if os.path.lexists(nand):
            os.replace(nand, old)
            try:
                os.replace(stage, nand)
            except OSError:
                os.replace(old, nand)
                raise
            _drop(old)
        else:
            os.replace(stage, nand)
    except ProvisionError:
        _drop(stage)
        raise
    except Exception:
        _drop(stage)
        raise ProvisionError("The PSP firmware could not be installed.")
    log("psp: firmware installed")


def install_argv(modes, updater, stage):
    """PPSSPP's own installer (ppsspp/patches: --install-firmware on PPSSPPHeadless, the Firmware screen's InstallFirmware) into the stage."""
    return [modes["ppsspp"]["headless"], f"--install-firmware={updater}", f"--nand={stage}"]


def run_installer(modes, updater, stage, runner=subprocess.run, log=lambda m: None):
    """Run the installer; any failure is a ProvisionError with no path and none of its output (they name the user's files)."""
    try:
        r = runner(install_argv(modes, updater, stage), capture_output=True, text=True, timeout=900)
    except (OSError, subprocess.SubprocessError):
        raise ProvisionError("The PSP firmware installer could not run.")
    if r.returncode != 0:
        log(f"psp: installer exited {r.returncode}")
        raise ProvisionError("The PSP updater did not install. Check that it is the official updater file.")


def ensure(modes, storage, install=None, log=lambda m: None):
    """Before the PSP home starts: install the firmware when there is none or the updater file changed. True when it installed. With the NAND installed
    and the updater gone it runs on what it has; with neither, a clear refusal."""
    nand = nand_dir(modes)
    up = updater_path(modes, storage)
    have = os.path.isfile(up) and not os.path.islink(up)
    if installed(nand) and (not have or not needs_install(nand, up)):
        return False
    if not have:
        raise ProvisionError("Add your own PSP updater (EBOOT.PBP) in EternalOS Connect first.")
    provision(up, nand, install or (lambda u, s: run_installer(modes, u, s, log=log)), log=log)
    return True


# ---- what PPSSPP is started with
def run_paths(modes):
    """(config dir, memory stick dir): PPSSPP's own settings and its PSP/ folder, private, beside the NAND on the data partition."""
    base = os.path.dirname(nand_dir(modes))
    return os.path.join(base, "config"), os.path.join(base, "memstick")


def argv(modes, nand, cfg_dir, memstick):
    """The shell (XMB) from the private NAND, fullscreen, the user's own memory stick folder and config. No disc, no game: the XMB is the home."""
    return [modes["ppsspp"]["binary"], "--vsh", f"--nand={nand}", f"--memstick={memstick}", f"--config={cfg_dir}/ppsspp.ini", "--fullscreen"]


def ra_env(settings, storage):
    """RetroAchievements for the PSP home (docs/retroachievements.md "PSP"): the patched PPSSPP reads the shared sign-in (<dir>/token.json, the one the DS, DSi and
    3DS homes use) itself at start. Only the directory and two switches go in the environment: never the user name or the token. Hardcore needs `ra.hardcore` on,
    `ra.enabled` on, RA_HARDCORE_ALLOWED and a valid shared sign-in; anything else is softcore."""
    ra_dir = os.path.join(storage, "eternalos", "ra")
    s = settings or {}
    on = s.get("ra.enabled", True) is not False
    hard = on and modelib.RA_HARDCORE_ALLOWED and s.get("ra.hardcore", False) is True and retro.ra_account(ra_dir) is not None
    return {"ETERNALOS_RA_DIR": ra_dir, "ETERNALOS_RA_ENABLED": "1" if on else "0", "ETERNALOS_RA_HARDCORE": "1" if hard else "0"}


def launch_info(hardcore=False):
    """launch.json of the PSP home. A hardcore session also names its engine, so sysbridge's overlay shows the Hardcore badge and "Off in hardcore" rows."""
    return {"mode": "psp", "game": None, "title_id": "psp", "game_id": "", **({"engine": "ppsspp", "hardcore": True} if hardcore else {})}


def env(modes, run, storage=None, settings=None):
    """The patched PPSSPP's control socket and status file live in the run dir (docs/melonds-patch.md has the same protocol). ETERNALOS_GAMES: the games folder
    the XMB's game tiles name their game in (ppsspp/eternalos/tile.h). With a storage, the RetroAchievements switches too (`ra_env`)."""
    e = {"ETERNALOS_RUN": run, "ETERNALOS_CTL": f"{run}/ppsspp.sock"}
    if storage: e["ETERNALOS_GAMES"] = os.path.join(storage, "games"); e.update(ra_env(settings, storage))
    return e


def link_up(call):
    """True/False from sysbridge's wifi.status (`call` is sbclient.call), None when it does not answer."""
    r = call("wifi.status")
    v = ((r or {}).get("result") or {}).get("linked") if isinstance(r, dict) and r.get("ok") else None
    return v if isinstance(v, bool) else None


def network_settings(settings, linked=None):
    """The [Network] keys of ppsspp.ini: PPSSPP's own Wi-Fi follows the real link. Linked (sysbridge's wifi.status) turns EnableWlan on; down or unknown keeps it
    off. Its infrastructure traffic then goes over the host's connection, so there is no separate PSP network to join: the XMB's Network Settings only
    need to hand a saved connection to the device (network_tick) so the device itself can join it."""
    return {"EnableWlan": "True" if linked is True else "False"}


# ---- the XMB's Network Settings -> the device's Wi-Fi (docs/home-settings.md "Interface for the PSP home")
SECURITY_OF_AUTH = {0: "open", 1: "wep", 2: "wpa2"}        # PSP registry auth_proto (/CONFIG/NETWORK/INFRASTRUCTURE/n); anything else (802.1x) is not joined
SSID_MAX = 32


def _unhex(v):
    try: return bytes.fromhex(v) if isinstance(v, str) else None
    except ValueError: return None


def decode_saved(net):
    """{"ssid", "security", "passphrase"} from the patched PPSSPP's `net.take` record (ppsspp/eternalos/net.h: free-text fields are hex), or None for anything
    that is not a connection wifi.join can take. The key is only ever held in this return value."""
    if not isinstance(net, dict): return None
    ssid, wpa, wep = _unhex(net.get("ssid")), _unhex(net.get("wpa", "")), _unhex(net.get("wep", ""))
    auth = net.get("auth")
    if ssid is None or wpa is None or wep is None or isinstance(auth, bool) or auth not in SECURITY_OF_AUTH or not 1 <= len(ssid) <= SSID_MAX: return None
    try: name = ssid.decode("utf-8")
    except UnicodeDecodeError: return None
    sec = SECURITY_OF_AUTH[auth]
    if sec == "open": key = b""
    elif sec == "wep": key = wep.rstrip(b"\0")
    else: key = wpa.rstrip(b"\0")
    try: pw = key.decode("ascii")
    except UnicodeDecodeError: return None
    if not pw.isprintable() or (sec == "wep" and len(pw) not in (5, 13, 10, 26)) or (sec == "wpa2" and not (8 <= len(pw) <= 64)): return None
    return {"ssid": name, "security": sec, "passphrase": pw}


def network_tick(sock, join, log=lambda m: None, ctl=None):
    """One look at the PSP home for a connection saved in the XMB's Network Settings: asks the patched PPSSPP (`net.take`, once per save), and hands it to
    `join(ssid=, security=, passphrase=, connect=True)` (sysbridge's wifi.join: a slot, then connect). -> "joined" | "refused" | "skipped" | None (nothing saved).
    The passphrase goes from the control socket to `join` and nowhere else: no file, no log line, no return value. Logs name neither the network nor the key."""
    r = (ctl or globals()["ctl"])(sock, "net.take")
    net = r.get("net") if isinstance(r, dict) and r.get("ok") is True else None
    if not isinstance(net, dict): return None
    c = decode_saved(net)
    if c is None:
        log("psp: a saved network connection could not be used (open, WEP or WPA only)"); return "skipped"
    try: rep = join(ssid=c["ssid"], security=c["security"], passphrase=c["passphrase"], connect=True)
    except Exception: rep = None                                   # noqa: BLE001 (a failed call never stops the home)
    if not isinstance(rep, dict) or rep.get("ok") is not True:
        log("psp: connection not joined (%s)" % (rep.get("error") if isinstance(rep, dict) and rep.get("error") else "no answer")); return "refused"
    return "joined"


def wlan_tick(sock, linked, state, ctl=None):
    """Tell the running PPSSPP when the real link changes (`wlan on|off`), once per change. `linked` None (unknown) changes nothing; `state` remembers the last answer."""
    if linked is None or state.get("linked") == linked: return
    r = (ctl or globals()["ctl"])(sock, "wlan on" if linked else "wlan off")
    if isinstance(r, dict) and r.get("ok") is True: state["linked"] = linked


# ---- shared settings: the store <-> ppsspp.ini's [SystemParam] (docs/home-settings.md; sysbridge/homesync.py reads it back through ini_fields)
# Seeded before every start (config_fragment) and read back after it stops. Every store key is named here and nowhere else, so a rename of the shared keys
# is one edit. The names are homesync.SHARED's (tests/unit/test_homes_gate.py checks they agree); a key the store lacks is left out of both directions.
PSP_LANGUAGE = {0: "ja", 1: "en", 2: "fr", 3: "es", 4: "de", 5: "it"}      # the PSP ids the store's languages map to (the rest have no store value)
TIME_FORMAT = {0: "24h", 1: "12h"}                                          # ParamTimeFormat
DATE_FORMAT = {0: "ymd", 1: "mdy", 2: "dmy"}                                # ParamDateFormat: YYYYMMDD, MMDDYYYY, DDMMYYYY
STORE = {"nickname": "user.nickname", "language": "user.language", "zone": "time.zone", "time": "time.format", "date": "time.dateformat"}
_NICK = re.compile(r"^[A-Za-z0-9_-]{3,16}$")                              # PPSSPP's own rule for a nickname it keeps


def _ini_section(path, section):
    try:
        text = safeio.read_bounded(path, 1 << 20).decode("utf-8", "replace")   # kiosk owns the folder: no link, no pipe, no huge file (SR-19)
    except OSError:
        return None
    out, cur = {}, None
    for ln in text.splitlines():
        t = ln.strip()
        if t.startswith("[") and t.endswith("]"): cur = t[1:-1]
        elif cur == section and "=" in t: k, v = t.split("=", 1); out[k.strip()] = v.strip()
    return out


def _code(table, raw):
    try: return table.get(int(raw))
    except (TypeError, ValueError): return None


def zone_params(zone, now=None):
    """(standard offset in minutes, daylight saving on) of an IANA zone as the PSP keeps them (TimeZone and DayLightSavings), or None for an unknown zone."""
    try:
        import datetime, zoneinfo
        t = (now or datetime.datetime.now(datetime.timezone.utc)).astimezone(zoneinfo.ZoneInfo(zone))
        dst = t.dst() or datetime.timedelta(0)
        return int((t.utcoffset() - dst).total_seconds() // 60), bool(dst)
    except Exception:                                                     # noqa: BLE001 (unknown zone, no tz database)
        return None


def _zone_of_offset(minutes):
    """A fixed zone for a whole-hour offset (Etc/GMT-6 is UTC+6), else None."""
    if minutes % 60 or not -12 * 60 <= minutes <= 14 * 60: return None
    h = minutes // 60
    return "UTC" if h == 0 else "Etc/GMT%+d" % -h


def ini_read(path):
    """{"nickname", "language"} the user set in the PSP home, from ppsspp.ini's [SystemParam]; keys that are default, automatic, junk or have no store value are left out.
    None when the file cannot be read."""
    sec = _ini_section(path, "SystemParam")
    if sec is None: return None
    out = {}
    if _NICK.match(sec.get("NickName", "")) and sec["NickName"] != "PPSSPP": out["nickname"] = sec["NickName"]
    lang = _code(PSP_LANGUAGE, sec.get("GameLanguage"))
    if lang: out["language"] = lang
    return out


def ini_fields(path, current=None):
    """What the user set in the PSP home as store keys: {"user.nickname", "user.language", "time.zone", "time.format", "time.dateformat"} (only those found). `current` is the store's
    own values; the time zone is only reported when the XMB's offset differs from the standard offset of the store's zone (what we wrote), as a fixed whole-hour
    zone: the PSP keeps an offset, not a place, so it never replaces a zone with the same offset. The area name and daylight saving are not read back."""
    sec = _ini_section(path, "SystemParam")
    if sec is None: return None
    r = ini_read(path)
    out = {STORE[k]: v for k, v in r.items()}
    t, d = _code(TIME_FORMAT, sec.get("ParamTimeFormat")), _code(DATE_FORMAT, sec.get("ParamDateFormat"))
    if t: out[STORE["time"]] = t
    if d: out[STORE["date"]] = d
    cur = (current or {}).get(STORE["zone"])
    try: off = int(sec["TimeZone"])
    except (KeyError, ValueError): off = None
    mine = zone_params(cur) if isinstance(cur, str) else None
    if off is not None and mine is not None and off != mine[0] and _zone_of_offset(off): out[STORE["zone"]] = _zone_of_offset(off)
    return out


def system_param(settings):
    """ppsspp.ini's [SystemParam] from the store: name, language, zone (offset and daylight saving), time and date format; only the valid ones present."""
    s = settings or {}
    out = {}
    n, lang = s.get(STORE["nickname"]), s.get(STORE["language"])
    if isinstance(n, str) and _NICK.match(n) and n != "PPSSPP": out["NickName"] = n
    for i, c in PSP_LANGUAGE.items():
        if c == lang: out["GameLanguage"] = str(i)
    z = zone_params(s.get(STORE["zone"])) if isinstance(s.get(STORE["zone"]), str) else None
    if z: out["TimeZone"], out["DayLightSavings"] = str(z[0]), "True" if z[1] else "False"
    for key, table, ini in (("time", TIME_FORMAT, "ParamTimeFormat"), ("date", DATE_FORMAT, "ParamDateFormat")):
        for i, c in table.items():
            if c == s.get(STORE[key]): out[ini] = str(i)
    return out


def config_path(modes):
    """ppsspp.ini of the PSP home (what homesync reads back)."""
    return os.path.join(run_paths(modes)[0], "ppsspp.ini")


def _volume(settings):
    v = (settings or {}).get("audio.volume", 100)
    return str(v) if isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 100 else "100"


def config_fragment(settings, profile, linked=None):
    """ppsspp.ini keys this home sets (section -> key -> value); every other key stays the user's."""
    sp = system_param(settings)
    return {**({"SystemParam": sp} if sp else {}), "General": {"CheckForNewVersion": "False", "RemoteDebuggerOnStartup": "False", "FirstRun": "False", "AutoLoadSaveState": "0"},
            "Graphics": {"FullScreen": "True"},
            "Sound": {"GameVolume": _volume(settings)},
            "Network": network_settings(settings, linked)}


def write_config(path, settings, profile, linked=None):
    """Merge our keys into the user's ppsspp.ini (0600, replaced whole)."""
    try:
        base = safeio.read_bounded(path, 1 << 20).decode("utf-8", "replace")   # a link or a huge file is an error, never "no file": the user's settings are not replaced by ours alone
    except FileNotFoundError:
        base = ""
    frag = "".join(f"[{s}]\n" + "".join(f"{k} = {v}\n" for k, v in kv.items()) for s, kv in config_fragment(settings, profile, linked).items())
    secs, cur = {}, None
    for ln in base.splitlines():
        t = ln.strip()
        if t.startswith("[") and t.endswith("]"): cur = t[1:-1]; secs.setdefault(cur, [])
        elif t and cur is not None: secs[cur].append(ln)
    for s, kv in config_fragment(settings, profile, linked).items():
        keep = [l for l in secs.get(s, []) if l.split("=", 1)[0].strip() not in kv]
        secs[s] = keep + [f"{k} = {v}" for k, v in kv.items()]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    safeio.write_atomic(path, "".join(f"[{s}]\n" + "".join(l + "\n" for l in ls) + "\n" for s, ls in secs.items()).encode("utf-8"), mode=0o600, suffix=".tmp")   # SR-16: no write through a planted link
    return path


# ---- the patched PPSSPP's control line (ppsspp/eternalos/, one line in, one JSON line out, same protocol as melonDS's)
def ctl(sock_path, line, timeout=3):
    if "\n" in line or "\r" in line: raise ValueError("one line only")
    s = socket.socket(socket.AF_UNIX); s.settimeout(timeout)
    try:
        s.connect(sock_path); s.sendall(line.encode() + b"\n")
        buf = b""
        while not buf.endswith(b"\n") and len(buf) < 65536:
            c = s.recv(4096)
            if not c: break
            buf += c
        return json.loads(buf.decode())
    except (OSError, ValueError): return None
    finally: s.close()


def read_status(path, pids=None, now=None):
    """ppsspp-status.json (the patched PPSSPP writes it every second) when it is fresh and names a running PPSSPP, else None. A stock PPSSPP has none."""
    try:
        with open(path) as f: st = json.load(f)
    except (OSError, ValueError): return None
    if not isinstance(st, dict) or not isinstance(st.get("ts"), (int, float)) or isinstance(st.get("pid"), bool): return None
    now = (time.time() * 1000) if now is None else now
    if now - st["ts"] > STATUS_FRESH_MS or st.get("pid") not in (pids() if pids else []): return None
    return st


def rescan(sock_path):
    """Ask the patched PPSSPP to boot the XMB again so it lists the Games tiles that changed. True: done, or nothing to do (a title is running: the XMB lists the
    folder when the title exits). False: the emulator did not take it (no answer, an older build); the keeper asks again."""
    r = ctl(sock_path, "rescan")
    return bool(isinstance(r, dict) and r.get("ok"))
