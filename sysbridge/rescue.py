#!/usr/bin/env python3
"""Rescue access over the USB cable: a way back in when the normal developer ssh (sysbridge's eternalos-ssh.service) never came up.

`rescue.py serve` (unit eternalos-rescue.service) waits for the USB gadget network interface, listens on it ONLY (SO_BINDTODEVICE, v4 and v6,
so never Wi-Fi) on port 2222 and hands each connection to `dropbear -i` (no new crypto). Login is key only: the keys in /storage/.ssh/
authorized_keys (and the data dir's), each rewritten with `command="rescue.py cmd",no-pty,no-*-forwarding`, so a key can run these
verbs and nothing else:
  status                       uptime, boot id, device, kernel, failed units, whether ssh / sysbridge / kiosk run
  logs [N] [unit ...]          last N journal lines per unit (default 200, max 2000), dmesg and the boot log, all scrubbed (sysbridge/report.py)
  disarm | extend N            bench failsafe (devices/rgds/boot/eternalos-bench-failsafe.sh, only with the bench flag on the card): `disarm` stops the
                               self-reboot to ROCKNIX; `extend N` (seconds of uptime, 10..3600) rewrites its deadline and re-arms it. status shows `failsafe`.
  reboot | reboot-rocknix      `systemctl reboot`, then `reboot -f` after 20 s and sysrq `b` after 5 s more (a hung stop job cannot stop it).
                               reboot-rocknix is the same: on the RG DS the one-shot is consumed before the kernel starts, so a reboot returns to ROCKNIX.
It depends on nothing but systemd, python3, dropbear and /run: not on sysbridge, the kiosk, the data partition or the network manager."""
import os
import re
import select
import socket
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import safeio_path  # noqa: E402,F401  (modes/common on sys.path)
import safeio  # noqa: E402

PORT = 2222
RUN_DIR = "/run/eternalos-rescue"
IFACE = "usb0"
KEY_SOURCES = ("/storage/.ssh/authorized_keys", "/run/eternalos/storage/.ssh/authorized_keys", "/var/lib/eternalos/dev/authorized_keys",
               "/data/ssh/authorized_keys")
HOST_KEY_PERSIST = "/data/ssh/rescue_ed25519"
GAMES_DIRS = ("/storage/games", "/storage/roms", "/storage/games-internal/roms", "/storage/games-external")
BOOT_LOGS = ("/flash/eternalos/last-boot.log", "/run/eternalos/flash/eternalos/last-boot.log", "/run/eternalos/storage/eternalos/boot_ok", "/storage/eternalos/boot_ok")
DEFAULT_UNITS = ("eternalos-rescue", "eternalos-usbnet", "eternalos-ssh", "sysbridge", "kiosk")
STATUS_UNITS = ("eternalos-ssh", "sysbridge", "kiosk", "eternalos-usbnet")
LOG_DEFAULT, LOG_MAX, UNITS_MAX, OUT_MAX = 200, 2000, 8, 256 * 1024
SELF = os.path.abspath(__file__)
FORCED = 'command="/usr/bin/python3 %s cmd",no-pty,no-port-forwarding,no-agent-forwarding,no-X11-forwarding'
_KEYTYPE = re.compile(r"^(ssh-ed25519|ssh-rsa|ecdsa-sha2-nistp(?:256|384|521)|sk-ssh-ed25519@openssh\.com|sk-ecdsa-sha2-nistp256@openssh\.com)\s+[A-Za-z0-9+/=]+(?:\s+[^\n]*)?$")
_UNIT = re.compile(r"^[A-Za-z0-9_.@\-]{1,64}$")
USAGE = "usage: status | logs [N] [unit ...] | reboot | reboot-rocknix | disarm | extend N"
FAILSAFE_FILE = "/run/eternalos/boot/eternalos/bench-failsafe"   # seconds of uptime (the FAT the initramfs mounted); present = armed
DISARM_FILE = "/run/eternalos/failsafe-disarm"
EXTEND_MIN, EXTEND_MAX = 10, 3600


class Refused(Exception):
    pass


# ---- the verbs: parsing and rendering (pure, unit-tested in tests/unit/test_rescue.py) -----------------------------------------------
def parse_command(text):
    """SSH_ORIGINAL_COMMAND -> (verb, args). Anything else raises Refused: no shell, no quoting, no paths."""
    parts = (text or "").split()
    if not parts:
        raise Refused(USAGE)
    verb, args = parts[0], parts[1:]
    if verb in ("status", "reboot", "reboot-rocknix"):
        if args:
            raise Refused("%s takes no arguments" % verb)
        return verb, []
    if verb == "disarm":
        if args:
            raise Refused("disarm takes no arguments")
        return verb, []
    if verb == "extend":
        if len(args) != 1 or not (args[0].isdigit() and args[0].isascii()) or not EXTEND_MIN <= int(args[0]) <= EXTEND_MAX:
            raise Refused("extend N: N is seconds of uptime, %d..%d" % (EXTEND_MIN, EXTEND_MAX))
        return verb, [int(args[0])]
    if verb == "logs":
        n = LOG_DEFAULT
        if args and args[0].isdigit() and args[0].isascii():
            n, args = int(args[0]), args[1:]
        if not 1 <= n <= LOG_MAX:
            raise Refused("N must be 1..%d" % LOG_MAX)
        units = [a[:-8] if a.endswith(".service") else a for a in args] or list(DEFAULT_UNITS)
        if len(units) > UNITS_MAX:
            raise Refused("at most %d units" % UNITS_MAX)
        for u in units:
            if not _UNIT.match(u) or u.startswith("-") or ".." in u:
                raise Refused("bad unit name")
        return "logs", [n] + units
    raise Refused(USAGE)


def forced_keys(texts, command=None):
    """authorized_keys text with every plain public key line given the forced command. Lines that already carry options, comments and
    junk are dropped (an optioned key could carry its own `command=`); duplicates are removed."""
    cmd = FORCED % (command or SELF)
    seen, out = set(), []
    for t in texts:
        for ln in (t or "").splitlines():
            ln = ln.strip()
            if not _KEYTYPE.match(ln):
                continue
            ident = " ".join(ln.split()[:2])
            if ident not in seen:
                seen.add(ident)
                out.append("%s %s" % (cmd, ln))
    return "\n".join(out) + "\n" if out else ""


def render_status(f):
    """Facts dict -> `key value` lines, one per line, stable order."""
    order = ["uptime", "boot_id", "device", "kernel", "mode", "boot_ok"] + ["unit:" + u for u in STATUS_UNITS] + ["failsafe", "failed"]
    lines = ["%s %s" % (k, f[k]) for k in order if k in f and k != "failed"]
    failed = f.get("failed") or []
    lines.append("failed %d" % len(failed))
    lines += ["  " + x for x in failed]
    return "\n".join(lines) + "\n"


def parse_failed(text):
    """`systemctl --failed --no-legend --plain` -> the unit names."""
    return [ln.split()[0] for ln in (text or "").splitlines() if ln.split()]


def cmdline_mode(cmdline):
    m = re.search(r"\beternalos\.(?:mode|selftest)=(\S+)", cmdline or "")
    return m.group(1) if m else "-"


def tail_text(text, n):
    return "\n".join((text or "").splitlines()[-n:]) + "\n" if text else ""


def cap(text, limit=OUT_MAX):
    b = text.encode("utf-8", "replace")
    return text if len(b) <= limit else "[cut]\n" + b[-limit:].decode("utf-8", "replace")


# ---- the system side (every external call goes through `run`/`read`, so tests use fakes) -------------------------------------------
def _run(argv, timeout=8):
    try:
        p = subprocess.run(argv, capture_output=True, text=True, errors="replace", timeout=timeout)
        return p.stdout
    except subprocess.TimeoutExpired:
        return "[timeout: %s]\n" % " ".join(argv[:3])
    except OSError as e:
        return "[%s]\n" % e


def _read(path, limit=262144):
    try:
        with open(path, "rb") as f:
            try:
                f.seek(max(0, f.seek(0, os.SEEK_END) - limit))
            except OSError:  # /proc seq_files (/proc/uptime) refuse SEEK_END with EINVAL: read from the start
                f.seek(0)
            return f.read().decode("utf-8", "replace")
    except OSError:
        return None


def collect_status(run=_run, read=_read):
    f = {}
    up = (read("/proc/uptime") or "").split()
    f["uptime"] = (up[0] + "s") if up else "?"
    f["boot_id"] = (read("/proc/sys/kernel/random/boot_id") or "?").strip()
    f["device"] = (read("/etc/eternalos/device") or "?").strip()
    f["kernel"] = (read("/proc/sys/kernel/osrelease") or "?").strip()
    f["mode"] = cmdline_mode(read("/proc/cmdline"))
    ok = (read("/run/eternalos/storage/eternalos/boot_ok") or read("/storage/eternalos/boot_ok") or "-").strip()
    f["boot_ok"] = ok.splitlines()[0] if ok else "-"
    for u in STATUS_UNITS:
        f["unit:" + u] = (run(["systemctl", "is-active", u + ".service"], 5).strip() or "?").splitlines()[0]
    fm = read(FAILSAFE_FILE)
    f["failsafe"] = "off" if fm is None else ("disarmed" if os.path.exists(DISARM_FILE) else "armed %s s" % (fm.strip() or "120"))
    f["failed"] = parse_failed(run(["systemctl", "--failed", "--no-legend", "--plain", "--no-pager"], 8))
    return f


def collect_logs(n, units, run=_run, read=_read):
    out = []
    for u in units:
        out.append("==== journal %s (last %d)\n%s" % (u, n, tail_text(run(["journalctl", "-b", "--no-pager", "-o", "short-monotonic", "-u", u + ".service", "-n", str(n)], 15), n)))
    out.append("==== dmesg (last %d)\n%s" % (n, tail_text(run(["dmesg"], 8), n)))
    for p in BOOT_LOGS:
        t = read(p)
        if t is not None:
            out.append("==== %s\n%s" % (os.path.basename(p), tail_text(t, n)))
    return "".join(out)


def scrubber(games_dirs=GAMES_DIRS, wifi=True):
    """The bug-report scrubber (sysbridge/report.py) with the library's names. No scrubber, no logs: fail closed."""
    try:
        import report
    except Exception as e:  # noqa: BLE001
        raise Refused("logs unavailable: scrubber missing (%s)" % e)
    try:
        names = report.games_names([d for d in games_dirs if os.path.isdir(d)])
    except Exception:  # noqa: BLE001
        names = []
    try:
        ssids = report.wifi_names() if wifi else []
    except Exception:  # noqa: BLE001
        ssids = []
    return lambda t: report.scrub(t, names, ssids)


def reboot_script(grace=20, sysrq_after=5):
    """The detached shell that reboots: clean first, forced after `grace` s, sysrq `b` after `sysrq_after` more."""
    return ("systemctl reboot --no-block; sleep %d; sync; reboot -f; sleep %d; "
            "echo 1 > /proc/sys/kernel/sysrq; echo b > /proc/sysrq-trigger") % (grace, sysrq_after)


def failsafe_verb(verb, args, flag=None, disarm=None):
    """disarm: create the disarm file; extend N: rewrite the seconds and clear the disarm file (re-arm). Only when the bench flag exists."""
    flag, disarm = flag or FAILSAFE_FILE, disarm or DISARM_FILE
    if not os.path.exists(flag):
        return "no failsafe armed (no bench flag on the card)\n"
    if verb == "disarm":
        os.makedirs(os.path.dirname(disarm), exist_ok=True)
        try:
            os.unlink(disarm)   # a link planted there is removed itself, never followed; /run/eternalos is the session user's (SR-21)
        except FileNotFoundError:
            pass
        try:
            safeio.write_atomic(disarm, b"")
        except OSError as e:
            return "could not disarm: %s\n" % e
        return "failsafe disarmed: this boot will not reboot itself\n"
    with open(flag, "w") as f:
        f.write("%d\n" % args[0])
    try:
        os.unlink(disarm)
    except FileNotFoundError:
        pass
    return "failsafe armed: reboot to ROCKNIX at %d s of uptime\n" % args[0]


def do_reboot(popen=subprocess.Popen):
    popen(["/bin/sh", "-c", reboot_script()], start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def execute(text, out, run=_run, read=_read, popen=subprocess.Popen, scrub=None):
    """Run one verb, write the reply to `out`. Returns the exit code."""
    try:
        verb, args = parse_command(text)
        if verb == "status":
            out.write((scrub or scrubber(wifi=False))(render_status(collect_status(run, read))))
        elif verb in ("disarm", "extend"):
            out.write(failsafe_verb(verb, args))
        elif verb == "logs":
            body = collect_logs(args[0], args[1:], run, read)
            out.write(cap((scrub or scrubber())(body)))
        else:
            out.write("rebooting (clean now, forced reboot in 20 s if still up)%s\n" % (
                "; this boot returns to ROCKNIX, the one-shot is already consumed" if verb == "reboot-rocknix" else ""))
            out.flush()
            do_reboot(popen)
        out.flush()
        return 0
    except Refused as e:
        out.write("refused: %s\n" % e)
        out.flush()
        return 2


# ---- the listener ------------------------------------------------------------------------------------------------------------------
def write_keys(run_dir=RUN_DIR, sources=KEY_SOURCES, read=_read):
    os.makedirs(run_dir, mode=0o700, exist_ok=True)
    text = forced_keys([read(p) or "" for p in sources])
    tmp = os.path.join(run_dir, "authorized_keys.new")
    with open(tmp, "w") as f:
        os.fchmod(f.fileno(), 0o600)
        f.write(text)
    os.replace(tmp, os.path.join(run_dir, "authorized_keys"))
    return bool(text)


def host_key(run_dir=RUN_DIR):
    """Persisted on the data partition when it is there, else made fresh in /run: never waits for the data partition."""
    for p in (HOST_KEY_PERSIST, os.path.join(run_dir, "host_ed25519")):
        if os.path.exists(p):
            return p
    k = os.path.join(run_dir, "host_ed25519")
    subprocess.run(["dropbearkey", "-t", "ed25519", "-f", k], capture_output=True, timeout=30)
    if os.path.isdir(os.path.dirname(HOST_KEY_PERSIST)) and os.access(os.path.dirname(HOST_KEY_PERSIST), os.W_OK) and os.path.exists(k):
        try:
            with open(k, "rb") as s, open(HOST_KEY_PERSIST, "xb") as d:
                os.fchmod(d.fileno(), 0o600)
                d.write(s.read())
        except OSError:
            pass
    return k


def ifindex(iface):
    try:
        return int(open("/sys/class/net/%s/ifindex" % iface).read())
    except (OSError, ValueError):
        return None


def listen(iface, port):
    socks = []
    for fam, addr in ((socket.AF_INET6, "::"), (socket.AF_INET, "0.0.0.0")):
        try:
            s = socket.socket(fam, socket.SOCK_STREAM)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, iface.encode() + b"\0")
            if fam == socket.AF_INET6:
                s.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
            s.bind((addr, port))
            s.listen(4)
            socks.append(s)
        except OSError as e:
            print("rescue: listen %s on %s: %s" % (addr, iface, e), file=sys.stderr, flush=True)
    return socks


def serve(iface=IFACE, port=PORT, sources=KEY_SOURCES, run_dir=RUN_DIR, max_conns=4):
    os.makedirs(run_dir, mode=0o700, exist_ok=True)
    hk, kids = host_key(run_dir), []
    while True:
        while ifindex(iface) is None:
            time.sleep(1)
        idx, socks = ifindex(iface), listen(iface, port)
        print("rescue: listening on %s port %d" % (iface, port), file=sys.stderr, flush=True)
        while socks and ifindex(iface) == idx:
            ready, _, _ = select.select(socks, [], [], 5)
            for s in ready:
                conn, _ = s.accept()
                kids = [k for k in kids if k.poll() is None]
                if len(kids) >= max_conns:
                    conn.close()
                    continue
                write_keys(run_dir, sources)
                kids.append(subprocess.Popen(["dropbear", "-i", "-s", "-j", "-k", "-E", "-m", "-D", run_dir, "-r", hk],
                                             stdin=conn, stdout=conn, stderr=None, close_fds=True))
                conn.close()
        for s in socks:
            s.close()
        time.sleep(1)


def main(argv):
    if len(argv) >= 2 and argv[1] == "serve":
        serve(os.environ.get("RESCUE_IFACE", IFACE), int(os.environ.get("RESCUE_PORT", PORT)))
        return 1
    if len(argv) >= 2 and argv[1] == "cmd":
        return execute(os.environ.get("SSH_ORIGINAL_COMMAND", ""), sys.stdout)
    print("usage: rescue.py serve | cmd", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
