#!/usr/bin/env bash
# Local play (docs/local-play.md), loopback proof: two patched melonDS processes (Qt offscreen, FreeBIOS, our own homebrew .nds) on one host. One hosts LAN mode
# on the control line, the other joins 127.0.0.1; both report the other in their own LAN session; leaving works from either side. The driver is sysbridge's own
# lpemu.MelondsLink (the code the device runs), not a hand-made socket client. No commercial game, no Nintendo file.
# usage: tests/melonds/headless-lan.sh [OUT_DIR=$HOME/.cache/eternalos/melonds-linux/out]
set -uo pipefail
HERE="$(cd "$(dirname "$0")/.." && pwd)"
OUT="${1:-$HOME/.cache/eternalos/melonds-linux/out}"
IMG=eternalos-melonds-builder-linux
[ -x "$OUT/melonDS" ] || { echo "no $OUT/melonDS: run melonds/build-linux.sh first"; exit 2; }
W="$(mktemp -d)"; N="eternalos-lan-$$"
cleanup() {
    docker rm -f "$N-a" "$N-b" >/dev/null 2>&1
    docker run --rm -v "$W:/w" "$IMG" find /w -mindepth 1 -delete 2>/dev/null   # files made in the container are root's
    rmdir "$W" 2>/dev/null
}
trap cleanup EXIT
python3 "$HERE/guest/mkhomebrew.py" "$W/hb.nds" counter
for i in a b; do
    mkdir -p "$W/$i/cfg/melonDS" "$W/$i/run"
    printf '[Emu]\nExternalBIOSEnable = false\nDirectBoot = true\nConsoleType = 0\n\n[3D]\nRenderer = 0\n\n[Screen]\nUseGL = false\nVSync = false\n' > "$W/$i/cfg/melonDS/melonDS.toml"
done
chmod -R a+rwX "$W"
for i in a b; do
    docker run -d --name "$N-$i" --network host --user "$(id -u):$(id -g)" -v "$OUT:/out:ro" -v "$W:/w" \
      -e QT_QPA_PLATFORM=offscreen -e XDG_RUNTIME_DIR=/w/$i/run -e LC_ALL=C.UTF-8 -e XDG_CONFIG_HOME=/w/$i/cfg -e HOME=/w/$i -e ETERNALOS_CTL=/w/$i/run/ctl.sock \
      -e ETERNALOS_RUN=/w/$i/run -e ETERNALOS_SHOT_DIR=/w/$i/shots "$IMG" /out/melonDS /w/hb.nds >/dev/null
done
for i in a b; do for _ in $(seq 1 120); do [ -S "$W/$i/run/ctl.sock" ] && break; sleep 0.5; done; done
python3 -u -I - "$HERE/../sysbridge" "$W/a/run/ctl.sock" "$W/b/run/ctl.sock" <<'PY'
import sys, time
sys.path.insert(0, sys.argv[1])
import lpemu
a = lpemu.MelondsLink(path=lambda: sys.argv[2], nickname=lambda: "Host_A", slots=4)
b = lpemu.MelondsLink(path=lambda: sys.argv[3], nickname=lambda: "Guest_B")
fail = 0
def check(name, ok, extra=""):
    global fail
    print(("PASS  " if ok else "FAIL  ") + name + (("  " + str(extra)) if extra and not ok else ""))
    fail += 0 if ok else 1
def until(f, secs=10):
    end = time.time() + secs
    while time.time() < end:
        v = f()
        if v: return v
        time.sleep(0.25)
    return f()
check("both emulators answer on their control line", a.call("status") and b.call("status"))
check("idle: no session on either side", a.probe() == {"alive": False, "players": 0} and b.probe() == {"alive": False, "players": 0}, (a.probe(), b.probe()))
check("A hosts (lan host Host_A 4)", a.start("host", None, 7064))
check("A reports a session with one player", until(lambda: a.probe() == {"alive": True, "players": 1}), a.probe())
check("a second host on A is refused (busy)", not a.start("host", None, 7064))
check("B joins A on 127.0.0.1", b.start("join", "127.0.0.1", 7064))
check("A sees B in its own LAN session (players 2)", until(lambda: a.probe() == {"alive": True, "players": 2}), a.probe())
check("B sees A in its own LAN session (players 2)", until(lambda: b.probe() == {"alive": True, "players": 2}), b.probe())
print("status A:", a.call("lan status"), " B:", b.call("lan status"))
b.stop()
check("B left: B is off", until(lambda: b.probe() == {"alive": False, "players": 0}), b.probe())
check("B left: A is back to one player", until(lambda: a.probe() == {"alive": True, "players": 1}), a.probe())
check("B joins again", b.start("join", "127.0.0.1", 7064))
check("both see two players again", until(lambda: a.probe() == {"alive": True, "players": 2} and b.probe() == {"alive": True, "players": 2}), (a.probe(), b.probe()))
a.stop()
check("A left: A is off", until(lambda: a.probe() == {"alive": False, "players": 0}), a.probe())
check("A left: B notices the host is gone (one player)", until(lambda: (b.probe() or {}).get("players") == 1), b.probe())
b.stop()
check("B's leave after that is quiet and ends its mode", until(lambda: b.probe() == {"alive": False, "players": 0}), b.probe())
check("join to nobody fails (no host at 127.0.0.2)", not b.start("join", "127.0.0.2", 7064))
check("and leaves B off", b.probe() == {"alive": False, "players": 0}, b.probe())
check("host again after all that", a.start("host", None, 7064) and until(lambda: a.probe() == {"alive": True, "players": 1}))
a.stop()
print("headless-lan:", "FAILED" if fail else "ALL PASS")
sys.exit(1 if fail else 0)
PY
rc=$?
[ $rc -ne 0 ] && docker logs "$N-a" 2>&1 | grep -v "^PU\|^FW\|remapping\|ALSA" | tail -5
exit $rc
