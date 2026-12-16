"""Boot to HOME and the test game: frames, input, FPS."""
import time
from ..core import test, expect, blank, diff_px, load_png

BASE_VER = 1


@test("platform", "platform.hook", "Azahar test hook publishes applet/title, frame counter, FPS")
def hook(t):
    e = t.hook()
    miss = [k for k in ("applet", "title", "frame", "fps") if k not in e]
    expect(not miss, "hook state lacks keys %s" % miss)
    f0 = e["frame"]; time.sleep(2)
    expect(t.hook()["frame"] > f0, "hook frame counter does not advance at HOME")


@test("platform", "platform.sysbridge", "sysbridge answers hello with api 1", needs=("sysbridge",))
def sysbridge(t):
    h = t.call("hello")
    expect(h["api"] == 1, "sysbridge api %r != 1" % h["api"])
    expect(h.get("device"), "no device profile name")


@test("boot", "boot.home_both_panels", "Cold boot reaches HOME on both panels within the limit", needs=("display",))
def home_both(t):
    t.shutdown(); t.boot()
    top, bot = t.shot("top"), t.shot("bottom")
    expect(not blank(top), "top panel is blank")
    expect(not blank(bot), "bottom panel is blank")
    expect(diff_px(top.resize((100, 60)), bot.resize((100, 60))) > 200, "both panels show the same picture")
    e = t.emu()
    if e is not None:
        expect(e.get("applet") == "home", "hook applet is %r, not home" % e.get("applet"))
    expect(t.boot_s <= t.boot_max_s, "power-on to HOME took %.1fs, limit %ss" % (t.boot_s, t.boot_max_s))


@test("boot", "boot.clock_on_home", "HOME shows the time (status-bar clock drawn, clock sane)", needs=("display",))
def clock_on_home(t):
    t.ensure_home()
    top = t.shot("top"); w, h = top.size
    bar = top.crop((int(w * .35), 0, int(w * .65), int(h * .07)))
    expect(not blank(bar), "status-bar clock region is empty")
    if "sysbridge" in t.caps:
        d = abs(t.call("time.get")["epoch"] - time.time())
        expect(d < 300, "system clock is %ds off the host" % d)


def in_game(t):
    e = t.emu()
    if e is not None and e.get("applet") == "game":
        return
    t.launch_game()


@test("game", "game.launch", "Launch the test game from HOME", needs=("display", "input"), timeout=240)
def launch(t):
    t.launch_game()
    expect(not blank(t.shot("top")), "top panel blank after launch")
    e = t.emu()
    if e is not None:
        expect(e["applet"] == "game", "hook applet %r after launch" % e["applet"])


@test("game", "game.frames_advance", "Frames advance in the test game", needs=("display", "input"))
def frames(t):
    in_game(t)
    f0 = t.frames(); a = t.shot("top"); time.sleep(3); b = t.shot("top"); f1 = t.frames()
    if f0 is not None:
        t.metric("frames_in_3s", f1 - f0)
        expect(f1 - f0 > 30, "hook frame counter moved %d in 3 s" % (f1 - f0))
    else:
        expect(diff_px(a, b) > 500, "no hook and the picture did not change in 3 s")


@test("game", "game.input_changes_picture", "A button changes the picture", needs=("display", "input"))
def input_changes(t):
    in_game(t)
    c0 = t.shot("top"); time.sleep(2); c1 = t.shot("top")
    control = diff_px(c0, c1)
    t.press("a"); time.sleep(3)
    pressed = diff_px(c1, t.shot("top"))
    t.metric("diff_control", control); t.metric("diff_pressed", pressed)
    expect(pressed > control + 300, "picture change after A (%d px) not above idle change (%d px)" % (pressed, control))


@test("game", "game.fps_60s", "FPS over 60 s stays at the backend's bar", needs=("display",), timeout=400)
def fps(t):
    in_game(t)
    t.hook()
    s = []
    for _ in range(60):
        s.append(float(t.hook()["fps"])); time.sleep(1)
    mean, lo = sum(s) / len(s), min(s)
    t.metric("fps_mean", round(mean, 1)); t.metric("fps_min", lo)
    expect(mean >= t.fps_min, "mean FPS %.1f below %s (min %.1f)" % (mean, t.fps_min, lo))
