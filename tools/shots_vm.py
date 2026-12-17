"""One private HVF snapshot per run. Serial commands and grim share one socket."""

import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

import qmp
from PIL import Image
from shots_privacy import ocr

TOOLS = Path(__file__).resolve().parent


class Skip(Exception):
    pass


def tiles_match(im, expected):
    """Recognize icon colors at the centers of the native HOME grid."""
    colors = {
        "settings": (100, 55, 185),
        "camera": (254, 215, 140),
        "sound": (120, 190, 250),
        "card": (224, 223, 223),
        "wrench": (190, 186, 165),
    }
    for x, y, icon in expected:
        cx, cy = round(im.width * x), round(im.height * y)
        color = im.crop((cx - 30, cy - 30, cx + 30, cy + 30)).resize((1, 1)).getpixel((0, 0))
        if any(abs(a - b) > 32 for a, b in zip(color, colors[icon])):
            return False
    return True


class VM:
    def __init__(self, tmp):
        self.tmp = tmp
        self.env = dict(os.environ, R=str(tmp), QEMU_EXTRA="", GRIM_FLAGS="")
        self.mode = None
        self.ready = False
        self.unwrapped = None
        self.layout_attempted = False
        self.version = None

    def tool(self, name, *args, timeout=160):
        return subprocess.check_output(
            [sys.executable, TOOLS / (name + ".py"), *args],
            env=self.env,
            timeout=timeout,
            stderr=subprocess.DEVNULL,
        ).decode()

    def guest(self, cmd):
        return self.tool("gx", "-t", "130", cmd).strip()

    def boot(self):
        disk = self.tmp / "disk"
        subprocess.run([TOOLS / "showcase-data.sh", disk], check=True, stdout=subprocess.DEVNULL)
        self.env["DISK"] = str(disk / "showcase.qcow2")
        subprocess.run(
            [TOOLS / "run-arm64.sh", "--headless", "--keep", "--two-screens"],
            env=self.env,
            check=True,
            timeout=220,
        )
        self.guest('test "$(cat /data/showcase)" = EternalOS && grep -q Virtual-1 /etc/eternalos/splash.conf')
        v = self.guest("cat /etc/eternalos/ota-release.json 2>/dev/null || echo unknown")
        if "version" in v:
            import json

            self.version = json.loads(v)["version"]
        else:
            # The development VM predates the release file.
            stamp = Path(os.getenv("ETERNALOS_WORK", Path.home() / "eternalos/work")) / "shared/stamp"
            self.version = "dev-" + stamp.read_text().split()[1][:12] if stamp.exists() else "dev"

    def close(self):
        pid = self.tmp / "qemu.pid"
        if pid.exists():
            try:
                os.kill(int(pid.read_text()), signal.SIGTERM)
            except ProcessLookupError:
                pass

    def panel(self, n):
        path = self.tmp / "panel.png"
        self.tool("guestshot", self.tmp / "ser.sock", path, f"Virtual-{n}", timeout=75)
        return Image.open(path).convert("RGB")

    def pair(self):
        return self.panel(1), self.panel(2)

    def wait(self, probe, reason, limit=95):
        end = time.monotonic() + limit
        while time.monotonic() < end:
            if probe():
                return
        raise Skip(reason + " not ready")

    def tap(self, x, y):
        self.tool("qmp", self.tmp / "qmp.sock", "mtap", "gpu0", "1", str(x), str(y))

    def setup(self):
        if self.ready:
            return
        self.guest("python3 /data/showcase_guest.py init")
        self.wait(
            lambda: (
                "primed"
                in self.guest("grep primed /home/kiosk/.local/share/azahar-emu/eternalos-applets.json || true")
            ),
            "HOME layout",
            220,
        )
        self.guest("python3 /data/showcase_guest.py personalize")
        self.wait(lambda: "ok" in self.guest("pgrep -x azahar >/dev/null && echo ok || true"), "HOME")
        self.mode = "3ds"
        self.ready = True

    def unwrap(self):
        if self.unwrapped:
            return
        if self.layout_attempted:
            raise Skip("HOME layout not verified")
        self.layout_attempted = True
        # Only tap through the recognized notice. Never open an unknown tile.
        end = time.monotonic() + 120
        while time.monotonic() < end:
            im = self.panel(2)
            text = ocr(im).casefold()
            if "unwrap" in text and ("eternalos" in text or "system settings" in text):
                self.tap(0.237, 0.77)
            elif "open" in text and ("eternalos" in text or "system settings" in text):
                self.unwrapped = self.arrange_home()
                return
            elif "change theme" in text or "theme shop" in text:
                self.tap(0.04, 0.93)
            elif "themes" in text or "next" in text:
                self.tap(0.5, 0.81)
            elif "close" in text or "notifications" in text:
                self.tap(0.75, 0.95)
            elif "game card" in text or "nothing inserted" in text:
                self.tap(0.237, 0.77)
        raise Skip("HOME notice or Settings gift not recognized")

    def drag(self, x, y, dest_x, dest_y):
        # Same virtio-multitouch protocol as qmp.mtap. The delays here
        # control the duration of the press and stroke, not screen readiness.
        client = qmp.Q(str(self.tmp / "qmp.sock"))

        def event(kind, axis="x", value=0):
            return {
                "type": "mtt",
                "data": {
                    "type": kind,
                    "slot": 0,
                    "tracking-id": -1 if kind == "end" else 1,
                    "axis": axis,
                    "value": int(value * 32767),
                },
            }

        def send(*events):
            result = client.cmd("input-send-event", device="gpu0", head=1, events=events)
            if "return" not in result:
                raise Skip("HOME drag failed")

        try:
            send(event("begin"), event("data", "x", x), event("data", "y", y))
            time.sleep(1.2)
            for i in range(1, 21):
                send(
                    event("data", "x", x + (dest_x - x) * i / 20),
                    event("data", "y", y + (dest_y - y) * i / 20),
                )
                time.sleep(0.07)
            time.sleep(0.4)
            send(event("end"))
        finally:
            client.f.close()
            client.s.close()

    def arrange_home(self):
        # HOME inserts the empty game card itself. Use its native three-row
        # grid to swap the card and Health & Safety with Camera and Sound.
        self.tap(0.96, 0.07)
        self.wait(lambda: tiles_match(self.panel(2), [(0.24, 0.34, "settings")]), "two rows", 25)
        self.tap(0.96, 0.07)
        grid = [(0.165, 0.29, "settings"), (0.33, 0.29, "camera"), (0.33, 0.51, "sound")]
        self.wait(lambda: tiles_match(self.panel(2), grid), "three rows", 25)
        self.drag(0.165, 0.51, 0.33, 0.29)
        self.wait(lambda: tiles_match(self.panel(2), [(0.165, 0.51, "camera")]), "Camera", 25)
        self.drag(0.165, 0.74, 0.33, 0.51)
        self.wait(lambda: tiles_match(self.panel(2), [(0.165, 0.74, "sound")]), "Sound", 25)
        # Move the card beyond the partially visible fourth slot too.
        self.drag(0.33, 0.29, 0.838, 0.51)
        swapped = [(0.33, 0.29, "wrench"), (0.838, 0.51, "card")]
        self.wait(lambda: tiles_match(self.panel(2), swapped), "game card moved", 25)
        self.tap(0.165, 0.29)
        self.wait(lambda: tiles_match(self.panel(2), [grid[0]]), "Settings", 25)
        self.tap(0.88, 0.07)
        self.wait(lambda: tiles_match(self.panel(2), [(0.24, 0.34, "settings")]), "two rows", 25)
        self.tap(0.88, 0.07)
        row = [(0.24, 0.65, "settings"), (0.50, 0.65, "camera"), (0.77, 0.65, "sound")]
        self.wait(lambda: tiles_match(self.panel(2), row), "clean HOME row", 25)
        pair = self.pair()
        if not tiles_match(pair[1], row) or "eternalos" not in ocr(pair[1]).casefold():
            raise Skip("HOME focus or layout not verified")
        return pair

    def dsi_menu(self):
        # Only dismiss the boot notice and select adjacent system tiles.
        # Never start a title. Sound has populated tiles on both sides.
        def screen():
            return ocr(self.panel(2)).casefold()

        def ready():
            text = screen()
            # The touch prompt blinks. Only tap on the steady notice,
            # including when the first press was too early for the menu.
            if "health" in text and "safety" in text:
                self.tap(0.5, 0.6)
                return False
            return "game card" in text

        self.wait(ready, "DSi Menu")
        self.tap(0.748, 0.58)
        self.wait(lambda: "dsi camera" in screen(), "DSi Camera", 35)
        self.tap(0.748, 0.58)
        self.wait(lambda: "dsi sound" in screen(), "DSi Sound", 35)
        top, bottom = self.pair()
        if "eternalos" not in ocr(top).casefold() or "dsi sound" not in ocr(bottom).casefold():
            raise Skip("DSi showcase menu not verified")
        return top, bottom

    def bridge(self, command):
        self.guest(
            "cd /opt/eternalos/modes/common && python3 -c 'import sbclient; "
            f'r=sbclient.call({command}); assert r and r.get("ok")\''
        )

    def switch(self, mode, theme):
        if mode == self.mode:
            return
        if mode.startswith("dsi") and "yes" not in self.guest(
            "test -f /data/system/dsi/nand.bin && echo yes || true"
        ):
            raise Skip("no sanitized VM copy (need DSi system files and melonDS source)")
        self.bridge(f'"settings.set", key="ui.appearance", value="{theme}"')
        system, _, target = mode.partition(" ")
        args = mode
        if target == "settings":
            args = f"{system} --game /usr/share/eternalos/applets/eternalos-settings-{system}.nds"
        elif target == "games":
            args = f"{system} --game /usr/share/eternalos/applets/eternalos-games-{system}.nds"
        elif mode == "hb":
            args = "3ds --game /data/boot.3dsx"
        self.guest(f"eternalos-ctl eternalos-mode --no-transition {args}")
        if system in ("ds", "dsi"):
            self.wait(
                lambda: self.guest("python3 /opt/eternalos/tests/swayfs.py").endswith("2"),
                "both fullscreen panels",
                30,
            )
        self.mode = mode

    def capture(self, shot):
        if shot["surface"] == "firstboot":
            if "yes" not in self.guest("test -e /run/eternalos/firstboot-frame && echo yes || true"):
                raise Skip("image booted directly to HOME")
            return self.pair()
        self.setup()
        for step in shot["steps"]:
            action, _, arg = step.partition(" ")
            if action == "mode":
                self.switch(arg, shot["theme"])
            elif action == "tap":
                self.tap(*arg.split())
            elif action == "key":
                self.tool("qmp", self.tmp / "qmp.sock", "key", arg, "200")
            elif action == "unwrap":
                self.unwrap()
            elif action == "overlay":
                self.bridge('"overlay.toggle"')
            elif step == "wait menu" and self.mode == "dsi":
                return self.dsi_menu()
            elif action == "wait" and arg != "home":
                patterns = {
                    "settings": "display|controls|updates",
                    "games": "games|library",
                    "overlay": "resume|quick settings|save state",
                    "launcher": "homebrew|launcher|3dsx",
                    "menu": "download|picto|card|eternalos|camera|system settings",
                }

                def visible(pattern=patterns[arg]):
                    pair = self.pair()
                    if all(
                        50 < im.convert("L").getextrema()[1]
                        and len(im.convert("L").resize((48, 36)).getcolors(2000)) > 12
                        for im in pair
                    ) and any(
                        re.search(pattern, ocr(im, 3) + ocr(im), re.IGNORECASE) for im in reversed(pair)
                    ):
                        self.result = pair
                        return True
                    return False

                try:
                    self.wait(visible, arg, 80)
                    return self.result
                finally:
                    if arg == "overlay":
                        self.bridge('"overlay.toggle"')
            elif step != "wait home":
                raise ValueError("unknown VM action")
        return self.unwrapped
