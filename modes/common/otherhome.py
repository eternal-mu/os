"""The Other Menu home on Other (x86-64 boards with the `other-home` capability; other/, docs/spikes/other-other-menu.md): where its user-owned store is, what
it is started with, the settings that keep it offline, and the readers of the patched Other's control socket and status file (other/patches/0006).
No Nintendo file is read or written here: the firmware is the user's own mlc01 tree under <storage>/eternalos/system/other/ (homes.other_menu only looks
for its directories), and Other writes its saves and account into that same tree, so the store is writable and the user's."""
import json, os, socket, time
import xml.etree.ElementTree as ET

import homes

OFFLINE_EULA_VERSION = 65535     # the patched Other's --offline-menu-eula-version: the menu's notice version, so the offline boot reaches the grid (0004)
DEFAULT_PERSISTENT_ID = "2147483649"     # 0x80000001, the account Other creates and selects on a fresh mlc01
STATUS_FRESH_MS = 5000


def mlc_path(storage, m):
    """The Other mlc01, in the user's own files (the folder EternalOS Connect writes to). Never inside the image."""
    return os.path.join(storage, "eternalos", "system", m["mlc"])


def state_root(storage): return os.path.join(storage, "eternalos", "states", "other")


def env(storage, run):
    """Other's config, data and cache folders in the user's store (XDG), and where the patched Other puts its control socket and status file."""
    base = state_root(storage)
    return {"XDG_CONFIG_HOME": f"{base}/config", "XDG_DATA_HOME": f"{base}/data", "XDG_CACHE_HOME": f"{base}/cache",
            "ETERNALOS_RUN": run, "ETERNALOS_OTHER_CTL": f"{run}/other.sock"}


def argv(modes, mlc, found):
    """The Other command line for the installed menu of `found` (homes.other_menu): its title id, the user's mlc, fullscreen, the offline notice
    version, and the patched return to the menu. No account or online option exists on it: the network service stays Offline (write_settings)."""
    return [modes["other"]["binary"], "--mlc", mlc, "--title-id", found["title_id"], "-f",
            "--offline-menu-eula-version", str(OFFLINE_EULA_VERSION), "--return-to-menu"]


def _child(root, tag):
    e = root.find(tag)
    if e is None: e = ET.SubElement(root, tag)
    return e


def write_settings(config_home, mlc):
    """<config_home>/Other/settings.xml: the user's own file with the few things this home needs set (their other choices stay): the mlc, fullscreen, no
    update check, no online account (OnlineEnabled false, every account's selected service Offline). An absent or broken file starts from nothing.
    Returns the path."""
    d = os.path.join(config_home, "Other"); os.makedirs(d, exist_ok=True)
    path = os.path.join(d, "settings.xml")
    try: root = ET.parse(path).getroot()
    except (OSError, ET.ParseError): root = None
    if root is None or root.tag != "content": root = ET.Element("content")
    _child(root, "mlc_path").text = mlc
    _child(root, "fullscreen").text = "true"
    _child(root, "check_update").text = "false"
    _child(root, "use_discord_presence").text = "false"
    acc = _child(root, "Account")
    pid = acc.findtext("PersistentId") or DEFAULT_PERSISTENT_ID
    _child(acc, "PersistentId").text = pid
    _child(acc, "OnlineEnabled").text = "false"
    svc = _child(root, "AccountService")
    sel = svc.findall("SelectedService")
    for s in sel: svc.remove(s)
    for pid_ in {s.get("PersistentId") for s in sel} | {pid}:
        if pid_: ET.SubElement(svc, "SelectedService", {"PersistentId": pid_, "Service": "0"})
    ET.indent(root)
    tmp = path + ".tmp"
    ET.ElementTree(root).write(tmp, encoding="UTF-8", xml_declaration=True)
    os.replace(tmp, path)
    return path


def read_status(path, pids=None, now=None):
    """other-status.json (the patched Other writes it every second) when it is fresh and names a running Other, else None. A stock Other has none."""
    try:
        with open(path) as f: st = json.load(f)
    except (OSError, ValueError): return None
    if not isinstance(st, dict) or not isinstance(st.get("ts"), (int, float)) or isinstance(st.get("pid"), bool): return None
    now = (time.time() * 1000) if now is None else now
    if now - st["ts"] > STATUS_FRESH_MS or st.get("pid") not in (pids() if pids else []): return None
    return st


def ctl(sock_path, line, timeout=3):
    """One control line to the patched Other (other/patches/0006, same one-line-in, one-JSON-line-out protocol as melonDS's). None when nobody answers."""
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
