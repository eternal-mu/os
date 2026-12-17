"""Render only named states from the portable harnesses, in a private temp tree."""

import os
import struct
import subprocess
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]


def render(shot, tmp):
    home, theme, state = shot["home"], shot["theme"], shot["state"]
    if shot["surface"] == "firstboot":
        folder = tmp / "firstboot"
        if not folder.exists():
            folder.mkdir()
            overlay = ROOT / "azahar/overlay/src"
            libs = subprocess.check_output(
                ["pkg-config", "--libs", "--cflags", "Qt6Widgets", "Qt6Svg"], text=True
            )
            subprocess.run(
                [
                    "c++",
                    "-std=c++17",
                    ROOT / "tools/shots_firstboot.cpp",
                    "-I",
                    overlay,
                    overlay / "core/eternalos/sb_client.cpp",
                    "-o",
                    folder / "render",
                    *libs.split(),
                ],
                check=True,
            )
            subprocess.run(
                [folder / "render"],
                cwd=folder,
                env=dict(os.environ, QT_QPA_PLATFORM="offscreen", HOME=str(folder)),
                check=True,
            )
        im = Image.open(folder / (theme + ".png"))
        return im.crop((0, 0, 800, 480)), im.crop((80, 480, 720, 960))
    if shot["surface"] == "gamescart":
        harness, name = "gamescart", f"{home}-full-{theme}-homebrew"
    else:
        harness = "settings-app" if home == "3ds" else "settings-app/nds"
        name = f"{home}-{theme}-{state}"
    folder = tmp / harness.replace("/", "-")
    if not folder.exists():
        folder.mkdir()
        subprocess.run(
            ["bash", ROOT / "tests" / harness / "run.sh", folder],
            cwd=ROOT,
            env=dict(os.environ, HOME=str(folder), TMPDIR=str(tmp)),
            check=True,
            stdout=subprocess.DEVNULL,
        )
    path = folder / name
    im = Image.open(
        path.with_suffix(".png") if path.with_suffix(".png").exists() else path.with_suffix(".ppm")
    )
    w, h = im.width, im.height // 2 - 2
    margin = 40 if w == 400 else 0
    return im.crop((0, 0, w, h)), im.crop((margin, h + 4, w - margin, im.height))


def transition(shot, tmp):
    from splash_render import VOID, patch

    data = patch("top", 480)
    w, h = struct.unpack("<II", data[:8])
    (tmp / "panel").write_bytes(data)
    (tmp / "panel.conf").write_text("top 640x480 0 0 panel\n")
    subprocess.run(["cc", ROOT / "tools/shots_transition.c", "-o", tmp / "motion"], check=True)
    count = round(shot["seconds"] * shot["fps"])
    raw = subprocess.check_output([tmp / "motion", str(shot["fps"]), str(count)], cwd=tmp)
    for i in range(count):
        im = Image.new("RGB", (640, 480), VOID)
        tile = Image.frombytes("RGB", (w, h), raw[i * w * h * 4 : (i + 1) * w * h * 4], "raw", "BGRX")
        im.paste(tile, ((640 - w) // 2, (480 - h) // 2))
        yield im
