"""Sleep/resume, power menu, HOME-button suspend."""
import time
from ..core import test, expect, NotRun
from .. import ui
from .boot_game import in_game


@test("power", "power.sleep_resume", "Sleep and resume lands on the same frame", needs=("suspend", "display"), timeout=300)
def sleep_resume(t):
    in_game(t)
    e0 = t.hook(); f0 = e0["frame"]
    t.suspend_for(15)
    e1 = t.wait_for(t.emu, 60, 2, "hook after resume")
    expect(e1["applet"] == "game", "after resume applet is %r, not game" % e1["applet"])
    expect(f0 <= e1["frame"] <= f0 + 90, "frame %d -> %d: not the same frame (emulation kept running or restarted)" % (f0, e1["frame"]))
    time.sleep(3)
    expect(t.hook()["frame"] > e1["frame"], "frames do not advance after resume")


@test("power", "power.menu_power_off", "Power menu (held power button) powers off", needs=("input",), timeout=200)
def menu_off(t):
    t.press("power", 1500)
    t.wait_for(lambda: (t.emu() or {}).get("applet") == "power_menu", 8, 0.5, "the power menu (hook applet power_menu); not built")
    t.tap("bottom", *ui.POWER_MENU_OFF)
    t.wait_for(lambda: not getattr(t, "alive", lambda: True)(), 60, 2, "the target to power off")
    t.up = False


@test("power", "power.menu_restart", "Power menu restart reboots into HOME", needs=("input",), timeout=300)
def menu_restart(t):
    b0 = t.shell("cat /proc/sys/kernel/random/boot_id", 10)[1].strip()
    t.press("power", 1500)
    t.wait_for(lambda: (t.emu() or {}).get("applet") == "power_menu", 8, 0.5, "the power menu (hook applet power_menu); not built")
    t.tap("bottom", *ui.POWER_MENU_RESTART)
    t.wait_for(lambda: t.shell("cat /proc/sys/kernel/random/boot_id", 8)[1].strip() not in ("", b0), 150, 3, "a new boot id")
    t.wait_for(t.at_home, 120, 2, "HOME after the restart")


@test("power", "power.home_suspend_resume", "HOME button suspends the game; HOME again resumes it", needs=("input", "display"), timeout=240)
def home_suspend(t):
    in_game(t)
    f0 = t.hook()["frame"]
    t.press("home", 200)
    e = t.wait_for(lambda: (t.emu() or {}).get("applet") == "home" and t.emu(), 20, 1, "HOME over the suspended game")
    expect(e.get("suspended_title"), "hook does not report a suspended title under HOME")
    time.sleep(2)
    t.press("home", 200)
    e = t.wait_for(lambda: (t.emu() or {}).get("applet") == "game" and t.emu(), 20, 1, "the game back from HOME")
    expect(f0 <= e["frame"] <= f0 + 1500, "game did not resume where it was (frame %d -> %d)" % (f0, e["frame"]))
