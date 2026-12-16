#!/usr/bin/env python3
"""A real sysbridge (sysbridge.py's Bridge) on a Unix socket over a throw-away card of synthetic games, for the Games cart host test.
   fake_bridge.py SOCKET STATE_DIR (full|empty|many)   prints 'ready' once it listens. Writes every mode.switch / applet.open to STATE_DIR/ran.
   full: DS games and homebrew with banners of their own (generated here: no real game data, generic names); many: 90 games to scroll through."""
import os, struct, sys
HERE = os.path.dirname(os.path.abspath(__file__))
for p in ("../../sysbridge", "../..", "../guest"):
    sys.path.insert(0, os.path.join(HERE, p))
import mkcart  # noqa: E402
from backends import FakeWifi  # noqa: E402
from store import Store  # noqa: E402
from sysbridge import Bridge, make_server  # noqa: E402
from games.library import Library  # noqa: E402


def cart(title, seed, homebrew, dsi=False):
    """mkcart.nds with a banner of its own: a different colour and pattern per seed; a retail-looking header (maker 01, letters) unless homebrew."""
    rom = bytearray(mkcart.nds(title))
    ban = struct.unpack_from("<I", rom, 0x68)[0]
    pal = [0] + [((seed * 37 + i * 53) % 32) | (((seed * 11 + i * 29) % 32) << 5) | (((seed * 19 + i * 7) % 32) << 10) for i in range(1, 16)]
    struct.pack_into("<16H", rom, ban + 0x220, *pal)
    for i in range(0x200):
        t, b = i // 32, i % 32
        a = 0 if (b < 4 and t % 4 == 0) else 1 + ((i // 8 + seed) % 15)
        c = 1 + ((i // 4 + seed * 3) % 15)
        rom[ban + 0x20 + i] = a | (c << 4) if (t + b) % 3 else 0x11 * (1 + seed % 15)
    if not homebrew:
        rom[12:16] = bytes("ABCD"[:3] + chr(ord("A") + seed % 26), "ascii"); rom[16:18] = b"01"
    return bytes(rom) + bytes([seed & 255]) * 64


FULL = [  # title, homebrew, system, played-order (0 = never)
    ("Sample Racer", False, "ds", 3), ("Sample Puzzle", False, "ds", 0), ("Another Sample", False, "ds", 5), ("Zebra Quest", False, "ds", 0),
    ("A Very Long Sample Title That Cannot Possibly Fit In One Row", False, "ds", 0), ("Sample Dsi Only", False, "dsi", 0),
    ("Test Homebrew A", True, "ds", 0), ("Test Homebrew B", True, "ds", 2), ("Demo Tool", True, "ds", 0),
]


def main():
    sock, d, kind = sys.argv[1], sys.argv[2], sys.argv[3]
    card = d + "/eternalos"
    for s in ("3ds", "ds", "dsi"):
        os.makedirs("%s/games/%s" % (card, s), exist_ok=True)
    rows = FULL if kind == "full" else [("Sample %02d" % i, i % 7 == 0, "ds", 0) for i in range(90)] if kind == "many" else []
    t = [1700000000.0]
    lib = Library(card, d + "/az", now=lambda: t[0], settle=0, log=lambda m: None)
    for i, (title, hb, system, _) in enumerate(rows):
        open("%s/games/%s/g%02d.nds" % (card, system, i), "wb").write(cart(title, i + 1, hb))
    lib.sync()
    ids = {e["title"]: gid for gid, e in lib.games().items()}
    for title, _, _, order in sorted(rows, key=lambda r: r[3]):
        if order:
            t[0] = 1700000000.0 + order * 86400; lib.mark_played(ids[title])
    os.makedirs(d + "/applets", exist_ok=True); os.makedirs(d + "/reports", exist_ok=True)
    open(d + "/mode", "w").write("ds\n")
    ran = open(d + "/ran", "a")
    def runner(m, game=None, origin=None):
        ran.write("%s %s %s\n" % (m, os.path.relpath(game, os.path.realpath(card)) if game else "", origin or "")); ran.flush()
    b = Bridge(FakeWifi({}), store=Store(d + "/store.json"), mode_file=d + "/mode", mode_runner=runner, applet_dir=d + "/applets",
               files_probe=lambda: "built-in", report={"dir": d + "/reports", "units": [], "files": []},
               profile={"name": "host-test", "games": {"storage": card, "azahar": d + "/az"}}, release={"version": "0.5.0", "build": 1})
    srv = make_server(sock, b)
    print("ready", flush=True)
    srv.serve_forever()


main()
