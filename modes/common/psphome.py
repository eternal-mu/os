"""The PSP home on PPSSPP (ppsspp/, docs/spikes/psp-home.md): the private NAND, what PPSSPP is started with, the config that keeps it offline,
and the readers of the patched PPSSPP's control socket. Off by default: a default image has no `psp` home (tools/psp_gate.py).

No Sony file is in the repo or the image. The firmware is the user's own updater EBOOT.PBP (<storage>/eternalos/system/psp/EBOOT.PBP); PPSSPP's own
firmware installer (the Firmware screen's code, run headless through ppsspp/patches) unpacks it into a private flash0/flash1 on the data partition. No key tooling.
That install replaces a directory, so every step here refuses first: the updater is checked before anything is touched, the install runs in a stage beside
the NAND, the stage must be complete before it takes the NAND's place, and a directory is only ever deleted when our own marker file is in it."""
import json, os, shutil, socket, subprocess, time

import modelib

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


def env(modes, run):
    """The patched PPSSPP's control socket and status file live in the run dir (docs/melonds-patch.md has the same protocol)."""
    return {"ETERNALOS_RUN": run, "ETERNALOS_CTL": f"{run}/ppsspp.sock"}


def network_settings(settings):
    """HOOK POINT for the cross-home network settings work: the [Network] keys of ppsspp.ini. Offline now (the XMB's own network items have nothing to
    reach); the settings work replaces this one function to carry the device's Wi-Fi choices into the PSP network settings."""
    return {"EnableWlan": "False"}


def _volume(settings):
    v = (settings or {}).get("audio.volume", 100)
    return str(v) if isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 100 else "100"


def config_fragment(settings, profile):
    """ppsspp.ini keys this home sets (section -> key -> value); every other key stays the user's."""
    return {"General": {"CheckForNewVersion": "False", "RemoteDebuggerOnStartup": "False", "FirstRun": "False", "AutoLoadSaveState": "0"},
            "Graphics": {"FullScreen": "True"},
            "Sound": {"GameVolume": _volume(settings)},
            "Network": network_settings(settings)}


def write_config(path, settings, profile):
    """Merge our keys into the user's ppsspp.ini (0600, replaced whole)."""
    try:
        with open(path) as f: base = f.read()
    except OSError:
        base = ""
    frag = "".join(f"[{s}]\n" + "".join(f"{k} = {v}\n" for k, v in kv.items()) for s, kv in config_fragment(settings, profile).items())
    secs, cur = {}, None
    for ln in base.splitlines():
        t = ln.strip()
        if t.startswith("[") and t.endswith("]"): cur = t[1:-1]; secs.setdefault(cur, [])
        elif t and cur is not None: secs[cur].append(ln)
    for s, kv in config_fragment(settings, profile).items():
        keep = [l for l in secs.get(s, []) if l.split("=", 1)[0].strip() not in kv]
        secs[s] = keep + [f"{k} = {v}" for k, v in kv.items()]
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write("".join(f"[{s}]\n" + "".join(l + "\n" for l in ls) + "\n" for s, ls in secs.items()))
    os.replace(tmp, path)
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
