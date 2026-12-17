"""One private HVF snapshot per run. Serial commands and grim share one socket."""

import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

from PIL import Image
from shots_privacy import ocr

TOOLS = Path(__file__).resolve().parent


class Skip(Exception):
    pass


class VM:
    def __init__(self, tmp):
        self.tmp = tmp
        self.env = dict(os.environ, R=str(tmp), QEMU_EXTRA="", GRIM_FLAGS="")
        self.mode = None
        self.ready = False
        self.unwrapped = None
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
        # Only tap through the recognized notice. Never open an unknown tile.
        end = time.monotonic() + 120
        while time.monotonic() < end:
            im = self.panel(2)
            text = ocr(im).casefold()
            if "unwrap" in text and ("eternalos" in text or "system settings" in text):
                self.tap(0.237, 0.77)
            elif "open" in text and ("eternalos" in text or "system settings" in text):
                self.unwrapped = self.pair()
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
            raise Skip("no verified factory-reset DSi NAND")
        self.bridge(f'"settings.set", key="ui.appearance", value="{theme}"')
        system, _, target = mode.partition(" ")
        args = mode
        if target == "settings":
            args = f"{system} --game /usr/share/eternalos/applets/eternalos-settings-{system}.nds"
        elif target == "games":
            args = f"{system} --game /data/cart/eternalos-games-{system}.nds"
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
