#!/usr/bin/env python3
"""tests/e2e/virtual-handheld.sh: the whole browser setup against a fake microSD and a virtual handheld (docs/testing-virtual-handheld.md).

  1 fake microSD   a raw 8 GB sparse image; the card .img.xz is written to it the way a card writer does (Connect hands that step to Etcher / Raspberry Pi Imager)
  2 browser        the real Connect install pages (a local build of the site) in Playwright Chromium: language, Wi-Fi, system files, games, "Choose the ETERNALOS drive"
  3 fake system    invented system files and games (vh_fakefiles.py), or --real-files <private dir>
  4 virtual handheld  the fake microSD booted in the arm64 VM; setup.json applied, storage, first-run screens
  5 Connect to the VM  the device-served Connect page over the network transport, through a forwarded port
  6 results/private/virtual-handheld/<run>/: pass/fail table, browser screenshots, VM screen captures; exit 1 on any red
"""
import argparse
import hashlib
import http.server
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import vh_card as cardlib  # noqa: E402
import vh_fakefiles as fakefiles  # noqa: E402
import vh_report as rp  # noqa: E402
import vh_vm as vmlib  # noqa: E402
from vh_steps import parse_card_ref, rewrite_pin, scan_forbidden, FORBIDDEN_IN_PUBLIC  # noqa: E402

REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
CARD_REPO = "eternal-mu/docs"
PSK = "vh-fake-psk-0123"            # an obviously fake Wi-Fi password, written to the fake card's setup.json and looked for afterwards
SSID = "VH-TestNet"
LANGUAGE = 2                        # French: one the DS family shares and an id that is not the default, so "applied" means something


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def sh(*cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def get_card(ref, cache):
    """-> (xz path, file name, tag, sha256). A release tag is downloaded from the docs repo (read-only) and verified; a path is used as is."""
    kind, value = parse_card_ref(ref)
    if kind == "path":
        p = os.path.abspath(value)
        m = re.search(r"rgds-card-(\d[^/]*?)\.img\.xz$", p)
        return p, os.path.basename(p), ("v" + m.group(1)) if m else "local", sha256_file(p)
    d = os.path.join(cache, value)
    os.makedirs(d, exist_ok=True)
    r = sh("gh", "release", "download", value, "-R", CARD_REPO, "-p", "rgds-card-*", "--dir", d, "--skip-existing")
    if r.returncode:
        raise SystemExit(f"cannot download {value} from {CARD_REPO}: {r.stderr.strip()[:200]}")
    xz = next(os.path.join(d, f) for f in os.listdir(d) if f.endswith(".img.xz"))
    want = open(xz + ".sha256").read().split()[0]
    have = sha256_file(xz)
    if want != have:
        raise SystemExit(f"{xz}: sha256 {have} does not match the release's {want}")
    return xz, os.path.basename(xz), value, have


class Static(threading.Thread):
    """The built site, served from a scratch copy on a local port."""
    def __init__(self, root):
        super().__init__(daemon=True)
        class Quiet(http.server.SimpleHTTPRequestHandler):
            def log_message(self, *args):
                pass
        h = lambda *a, **k: Quiet(*a, directory=root, **k)
        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), h)
        self.port = self.srv.server_address[1]

    def run(self):
        self.srv.serve_forever()

    def stop(self):
        self.srv.shutdown()


def node(script, cfg_path, env):
    return subprocess.run(["node", os.path.join(HERE, "browser", script), cfg_path], env=env, capture_output=True, text=True)


def prepare_site(site, out, xz_name, tag, sha, rebuild, R):
    """Build the public site (npm run build:public) if needed, copy dist-public to a scratch dir, and point the install page's pin at the card under test.
    The scratch copy is the only place the pin moves; the public build is never touched. Returns (scratch dir, pinned URL)."""
    dist = os.path.join(site, "dist-public")
    if rebuild or not os.path.isdir(dist):
        if not os.path.isdir(os.path.join(site, "node_modules")):
            r = sh("npm", "ci", "--no-audit", "--no-fund", cwd=site)
            if r.returncode:
                raise SystemExit("npm ci failed: " + r.stderr[-300:])
        r = sh("npm", "run", "build:public", cwd=site)
        if r.returncode:
            raise SystemExit("npm run build:public failed: " + (r.stdout + r.stderr)[-400:])
    # the public build must not hold the test hooks (the picker stand-in) or anything that looks like a test key
    hits = scan_forbidden(dist)
    R.check("site", "public build holds no test hook (picker stand-in, test key, fake-file marker)", not hits, ", ".join(hits[:4]))
    scratch = os.path.join(out, "site")
    if os.path.isdir(scratch):
        shutil.rmtree(scratch)
    shutil.copytree(dist, scratch)
    url, changed = rewrite_pin(scratch, CARD_REPO, tag, xz_name, sha)
    R.add("site", "install page pin", rp.INFO, f"{'moved to ' if changed else 'already '}{tag} in the scratch copy" if changed else f"pinned to {tag}")
    return scratch, url


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--card", default="v0.0.0-fulltest.14", help="release tag of eternal-mu/docs, or a path to a rgds-card-*.img.xz")
    ap.add_argument("--real-files", help="a private folder with ds/ dsi/ 3ds/ games/ (your own files); results stay in a private dir, nothing is copied into a repo")
    ap.add_argument("--site", default=os.environ.get("VH_SITE"), help="the Connect site source folder (built with npm run build:public); env VH_SITE")
    ap.add_argument("--rebuild-site", action="store_true")
    ap.add_argument("--boot-pieces", default=os.environ.get("VH_BOOT_PIECES"), help="dir with esp-qemu-arm64.img + boot-qemu-arm64.img (default: rebuilt from this checkout, cached)")
    ap.add_argument("--out", help="results dir (default results/private/virtual-handheld/<time>)")
    ap.add_argument("--work", default=os.path.expanduser("~/.cache/eternalos-vh"), help="cache: downloaded cards, the fake microSD, boot pieces")
    ap.add_argument("--card-size", type=int, default=8_000_000_000, help="bytes of the fake microSD (sparse)")
    ap.add_argument("--homes", default="ds,dsi,3ds,psp", help="which homes' (and the PSP update) files to put on the card")
    ap.add_argument("--start-home", default="3ds")
    ap.add_argument("--left-over-mib", type=int, default=950, help="a sparse game this big that does not fit before the first start (0 = none)")
    ap.add_argument("--viewport", default="1100x1000", help="browser size WxH (390x844 and 1280x900 for the phone and desktop screenshots)")
    ap.add_argument("--games-files", action="store_true", help="pick the games as single files (the old route) instead of one games folder sorted by system")
    ap.add_argument("--x86", action="store_true", help="boot the card in the x86 VM on this Linux host (tests/e2e/vh/vh_x86.py) instead of the arm64 VM on the Mac")
    ap.add_argument("--strict", action="store_true", help="with --x86: a step the x86 image cannot run is red, not blocked")
    ap.add_argument("--doc", help="write the step table (step, expected, seen, result, time) to this Markdown file")
    ap.add_argument("--skip-vm", action="store_true")
    ap.add_argument("--keep", action="store_true", help="leave the VM and the fake card in place")
    a = ap.parse_args(argv)
    global DOC
    DOC = os.path.abspath(a.doc) if a.doc else None
    t0 = time.time()
    R = rp.Report()
    stamp = time.strftime("%Y%m%d-%H%M%S")
    out = os.path.abspath(a.out or os.path.join(REPO, "results", "private", "virtual-handheld", stamp))
    os.makedirs(out, exist_ok=True)
    os.makedirs(a.work, exist_ok=True)
    homes = [h for h in a.homes.split(",") if h]
    if not a.site or not os.path.isfile(os.path.join(a.site, "package.json")):
        raise SystemExit("--site <Connect site source> (or VH_SITE) is required: the real Connect pages are built from it")
    env = dict(os.environ, PW_PACKAGE_JSON=os.path.join(os.path.abspath(a.site), "package.json"))
    cleanup = []
    try:
        # ---- 0 prerequisites ----
        need = {"node": "node 22+"}
        if not a.skip_vm and not a.x86:
            need.update({"qemu-system-aarch64": "brew install qemu", "hdiutil": "macOS", "diskutil": "macOS"})
        missing = [f"{k} ({v})" for k, v in need.items() if not shutil.which(k)]
        R.check("setup", "tools present (node; with the VM: qemu, hdiutil, diskutil)", not missing, ", ".join(missing))
        if missing:
            return finish(R, out, t0)
        # ---- 1 card, fakes ----
        xz, xz_name, tag, sha = get_card(a.card, os.path.join(a.work, "cards"))
        R.add("setup", "card under test", rp.INFO, f"{xz_name}, sha256 {sha[:12]}…, {os.path.getsize(xz) // 2**20} MiB compressed")
        fake = os.path.join(a.work, "fake")
        if a.real_files:
            manifest = fakefiles.real_files(a.real_files, out)
            fake = os.path.abspath(a.real_files)
            R.add("setup", "system files and games", rp.INFO, "your own files from the --real-files folder (nothing copied; results stay private)")
        else:
            manifest = fakefiles.generate(fake, tuple(homes), left_over_mib=a.left_over_mib, folders=not a.games_files)
            R.add("setup", "system files and games", rp.INFO, f"invented stand-ins ({sum(len(v) for v in manifest['homes'].values())} system files, {len(manifest['games'])} games); no test key needed: Connect and the OS check names, sizes and headers only")
        games = [os.path.join(fake, g["path"]) for g in manifest["games"]] if not a.real_files else [os.path.join(a.real_files, g["path"]) for g in manifest["games"]]
        # ---- 2 site ----
        scratch, card_url = prepare_site(a.site, a.work, xz_name, tag, sha, a.rebuild_site, R)
        srv = Static(scratch)
        srv.start()
        cleanup.append(srv.stop)
        # ---- 3 browser: install ----
        sd = os.path.join(a.work, "fake-sd.img")
        mount = os.path.join(out, "mnt")
        writer = [sys.executable, os.path.join(HERE, "vh_card.py"), "write-and-mount", "--xz", xz, "--img", sd, "--size", str(a.card_size), "--mount", mount]
        cfg = {"url": f"http://127.0.0.1:{srv.port}", "outDir": out, "fakeDir": fake, "homes": homes, "viewport": dict(zip(("width", "height"), map(int, a.viewport.split("x")))), "startHome": a.start_home, "language": LANGUAGE,
               "ssid": SSID, "psk": PSK, "zone": "America/Chicago", "games": games, "gamesDir": None if (a.games_files or a.real_files) else os.path.join(fake, "games", "Roms"), "gamesExpect": ["ds:", "3ds:", "nes:"], "manifest": manifest, "mountsUnder": out,
               "card": {"url": card_url, "xz": xz}, "writeHook": writer}
        cfg_path = os.path.join(out, "install-config.json")
        with open(cfg_path, "w") as f:
            json.dump(cfg, f)
        cleanup.append(lambda: cardlib.unmount(sd, mount))
        cleanup.append(lambda: [os.rmdir(d) for d in (mount, os.path.join(out, "mnt-after")) if os.path.isdir(d) and not os.listdir(d)])
        r = node("install-flow.mjs", cfg_path, env)
        (open(os.path.join(out, "install.log"), "w")).write(r.stdout + r.stderr)
        R.from_browser("connect install", os.path.join(out, "install-steps.json"))
        if not os.path.exists(os.path.join(out, "card-files.json")):
            R.add("connect install", "card written", rp.FAIL, "the install flow did not reach the copy step; the VM steps are skipped")
            return finish(R, out, t0)
        card_files = json.load(open(os.path.join(out, "card-files.json")))
        # ---- 3b browser: the hosted Manage page (the games that did not fit, the PSP update, the update check) on the site's simulated handheld ----
        r = node("manage-flow.mjs", cfg_path, env)
        (open(os.path.join(out, "manage.log"), "w")).write(r.stdout + r.stderr)
        R.from_browser("connect manage (simulated handheld)", os.path.join(out, "manage-steps.json"))
        # ---- 4 virtual handheld ----
        cardlib.unmount(sd, mount)
        if a.skip_vm:
            R.add("vm", "virtual handheld", rp.SKIP, "--skip-vm")
            return finish(R, out, t0)
        if a.x86:
            from vh_x86 import run_x86_phase
            a.psk = PSK
            run_x86_phase(a, R, out, sd, card_files, manifest, a.strict)
            if a.strict:
                for row in R.rows:
                    if row["phase"] == "x86 vm" and row["status"] == rp.SKIP:
                        row["status"] = rp.FAIL
            return finish(R, out, t0)
        from vh_vmphase import run_vm_phase
        a.psk, a.language_id = PSK, LANGUAGE
        run_vm_phase(a, R, out, env, sd, card_files, manifest, tag, srv, cleanup)
    finally:
        if not a.keep:
            for fn in reversed(cleanup):
                try:
                    fn()
                except Exception as e:  # noqa: BLE001
                    print("cleanup:", e)
    return finish(R, out, t0)


DOC = None
START, END = "<!-- table:start -->", "<!-- table:end -->"


def write_doc(R, path):
    """Put the step table between the two marker comments of the doc (the text around them is kept)."""
    text = open(path).read() if os.path.exists(path) else f"{START}\n{END}\n"
    i, j = text.find(START), text.find(END)
    if i < 0 or j < i:
        raise SystemExit(f"{path}: the table markers {START} / {END} are missing")
    with open(path, "w") as f:
        f.write(text[: i + len(START)] + f"\n\nLast run {time.strftime('%Y-%m-%d %H:%M')}: " + R.steps_table() + "\n" + text[j:])


def finish(R, out, t0):
    R.save(out)
    if DOC:
        write_doc(R, DOC)
    c = R.counts()
    print(f"\n{R.markdown()}\n{c['PASS']} pass, {c['FAIL']} fail, {c['SKIP']} skipped in {int(time.time() - t0)} s; results in {out}")
    return R.exit_code


if __name__ == "__main__":
    sys.exit(main())
