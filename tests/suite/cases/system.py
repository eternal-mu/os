"""Battery, brightness, volume, clock and time zone."""
import re, time
from ..core import test, expect, px, hue, NotRun

S = ("sysbridge",)


def bat_hue(t):
    return hue(px(t.shot("top"), "top", 384, 8))


def sysfs_battery(t):
    rc, out = t.shell("for d in /sys/class/power_supply/*; do [ \"$(cat $d/type 2>/dev/null)\" = Battery ] && echo $(cat $d/capacity) $(cat $d/status) && break; done")
    m = re.search(r"(\d+) (\w+)", out)
    expect(m, "no Battery power_supply in sysfs: %r" % out.strip())
    return int(m.group(1)), m.group(2) in ("Charging", "Full")


@test("battery", "battery.level", "Battery level reported by sysbridge matches the power source", needs=S)
def level(t):
    if "fake_battery" in t.caps:
        for pct, lvl in ((100, 5), (40, 4), (8, 2), (3, 1)):
            t.set_battery(pct, False)
            p = t.call("power.status")
            expect(p["percent"] == pct and p["level"] == lvl, "fake %d%% -> %s" % (pct, p))
    else:
        pct, _ = sysfs_battery(t)
        p = t.call("power.status")
        expect(p["present"] and abs(p["percent"] - pct) <= 2, "sysbridge %s vs sysfs %d%%" % (p, pct))


@test("battery", "battery.charging", "Charging state follows the charger (VM: fake; device: uhubctl charge on/off)", needs=S, timeout=240)
def charging(t):
    if "fake_battery" in t.caps:
        t.set_battery(40, True); expect(t.call("power.status")["charging"], "not charging with the fake charging")
        t.set_battery(40, False); expect(not t.call("power.status")["charging"], "still charging after unplug")
    elif "usb_power" in t.caps:
        try:
            t.set_usb_power(False)
            time.sleep(10)
            t.wait_for(lambda: not sysfs_battery(t)[1], 60, 3, "discharging with USB power off")
        finally:
            t.set_usb_power(True)
        t.wait_for(lambda: sysfs_battery(t)[1] and t.call("power.status")["charging"], 120, 5, "charging after USB power back")
    else:
        t.need("usb_power")


@test("battery", "battery.status_bar_icon", "Status-bar battery: blue on battery, orange while charging", needs=S + ("display",), timeout=240)
def bar_icon(t):
    t.ensure_home()
    if "fake_battery" in t.caps:
        for pct, chg, want in ((100, False, "blue"), (40, True, "orange"), (100, False, "blue")):
            t.set_battery(pct, chg); time.sleep(3)
            expect(bat_hue(t) == want, "battery icon %s, want %s (%d%% charging=%s)" % (bat_hue(t), want, pct, chg))
    else:
        chg = t.call("power.status")["charging"]
        expect(bat_hue(t) == ("orange" if chg else "blue"), "icon %s but charging=%s" % (bat_hue(t), chg))


@test("display", "display.brightness_store", "Brightness setting round-trips through the store", needs=S)
def brightness_store(t):
    old = t.call("settings.get", key="display.brightness")["value"]
    try:
        for v in (20, 100, 55):
            t.call("settings.set", key="display.brightness", value=v)
            expect(t.call("settings.get", key="display.brightness")["value"] == v, "brightness %d did not stick" % v)
    finally:
        t.bridge("settings.set", key="display.brightness", value=old)


@test("display", "display.backlight_applies", "Brightness reaches every panel backlight", needs=S + ("backlight",))
def backlight(t):
    rd = lambda: [int(x) for x in t.shell("cat /sys/class/backlight/*/brightness")[1].split()]
    mx = [int(x) for x in t.shell("cat /sys/class/backlight/*/max_brightness")[1].split()]
    expect(mx, "no /sys/class/backlight device")
    old = t.call("settings.get", key="display.brightness")["value"]
    try:
        t.call("settings.set", key="display.brightness", value=100); hi = rd()
        t.call("settings.set", key="display.brightness", value=20); lo = rd()
    finally:
        t.bridge("settings.set", key="display.brightness", value=old)
    expect(all(l < h for l, h in zip(lo, hi)), "backlight did not drop on every panel: %s -> %s" % (hi, lo))


@test("audio", "audio.volume_store", "Volume and mute round-trip through the store", needs=S)
def volume_store(t):
    old = t.call("settings.all")["values"]
    try:
        t.call("settings.set", key="audio.volume", value=35); t.call("settings.set", key="audio.mute", value=True)
        v = t.call("settings.all")["values"]
        expect(v["audio.volume"] == 35 and v["audio.mute"] is True, "stored %s" % {k: v[k] for k in ("audio.volume", "audio.mute")})
    finally:
        for k in ("audio.volume", "audio.mute"):
            t.bridge("settings.set", key=k, value=old[k])


@test("audio", "audio.mixer_monitor", "Volume reaches the mixer (read from the mixer, never a speaker)", needs=S + ("mixer",))
def mixer(t):
    old = t.call("settings.all")["values"]
    def mix():
        m = re.search(r"\[(\d+)%\]", t.shell("amixer sget Master")[1]); expect(m, "amixer has no Master control")
        return int(m.group(1))
    try:
        t.call("settings.set", key="audio.mute", value=False)
        t.call("settings.set", key="audio.volume", value=40); time.sleep(1)
        expect(abs(mix() - 40) <= 6, "mixer at %d%% after volume 40" % mix())
        t.call("settings.set", key="audio.mute", value=True); time.sleep(1)
        expect(mix() == 0, "mixer at %d%% while muted" % mix())
    finally:
        for k in ("audio.volume", "audio.mute"):
            t.bridge("settings.set", key=k, value=old[k])
        t.shell("amixer sset Master 0 >/dev/null 2>&1")      # silent after


@test("clock", "clock.set_both_directions", "Clock can be set forward and back", needs=S)
def clock(t):
    now = int(time.time())
    try:
        for off in (3600, -7200):
            t.call("time.set", epoch=now + off); time.sleep(1)
            got = t.call("time.get")["epoch"]
            expect(abs(got - (now + off)) < 15, "time.get %d, want ~%d (offset %+d)" % (got, now + off, off))
    finally:
        t.bridge("time.set", epoch=int(time.time()))


@test("clock", "clock.time_zone", "Time zone change reaches the system clock", needs=S)
def zone(t):
    old = t.call("settings.get", key="time.zone")["value"]
    try:
        for z, off in (("Asia/Tokyo", "+0900"), ("Etc/GMT+5", "-0500")):
            t.call("settings.set", key="time.zone", value=z); time.sleep(1)
            expect(t.call("time.get")["zone"] == z, "zone not %s" % z)
            rc, out = t.shell("date +%z")
            if "our_image" in t.caps or "real_hw" in t.caps:
                expect(out.strip().endswith(off), "date says %r in %s, want %s" % (out.strip(), z, off))
    finally:
        t.bridge("settings.set", key="time.zone", value=old)
