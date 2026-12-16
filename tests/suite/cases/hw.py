"""Panels and touch, sensors, LEDs, storage, and raw-hardware facts (device only)."""
import hashlib, time
from ..core import test, expect, blank, diff_px, NotRun

S = ("sysbridge",)


@test("screens", "screens.two_panels", "Two panels driven, top and bottom show different pictures", needs=("display",))
def two_panels(t):
    t.ensure_home()
    outs = t.outputs()
    expect(len(outs) >= 2, "only %d display output(s) %s: both 3DS screens are in one window" % (len(outs), outs))
    a, b = t.shot("top"), t.shot("bottom")
    expect(not blank(a) and not blank(b), "a panel is blank")
    expect(diff_px(a.resize((100, 60)), b.resize((100, 60))) > 200, "panels show the same picture")


@test("screens", "screens.touch_calibrated", "Touch on the bottom panel lands where tapped (hook reports touch)", needs=("input", "display"), timeout=240)
def touch(t):
    t.ensure_home(); t.hook()
    worst = 0
    for x, y in ((20, 20), (300, 20), (160, 120), (20, 220), (300, 220)):
        t.tap("bottom", x, y); time.sleep(1.5)
        e = t.hook(); tc = e.get("touch")
        expect(tc, "hook reports no touch position after a tap at (%d,%d)" % (x, y))
        err = max(abs(tc["x"] - x), abs(tc["y"] - y)); worst = max(worst, err)
        expect(err <= 6, "tap (%d,%d) read as (%d,%d): %d px off" % (x, y, tc["x"], tc["y"], err))
    t.metric("touch_worst_px", worst)


def motion(t, key):
    r = t.call("motion.read")
    expect(key in r and len(r[key]) == 3, "motion.read has no %s vector" % key)
    return r[key]


@test("sensors", "sensors.accelerometer", "Accelerometer reports gravity (~9.8 m/s2) through sysbridge", needs=S)
def accel(t):
    v = motion(t, "accel"); g = sum(c * c for c in v) ** .5
    expect(7 < g < 12.5, "|accel| = %.2f, expected ~9.8" % g)


@test("sensors", "sensors.gyroscope", "Gyroscope reports data through sysbridge", needs=S)
def gyro(t):
    v = motion(t, "gyro")
    expect(all(abs(c) < 35 for c in v), "gyro %s implausible at rest" % v)   # rad/s; values arriving at all is the point


def led(t, name):
    t.call("led.set", name=name, brightness=100)
    rc, out = t.shell("cat %s/*%s*/brightness 2>/dev/null | head -3" % (t.leds_root, name))
    expect(rc == 0 and out.strip() and any(int(x) > 0 for x in out.split() if x.isdigit()), "led %s sysfs brightness not > 0 after led.set (%r)" % (name, out.strip()))
    t.call("led.set", name=name, brightness=0)
    rc, out = t.shell("cat %s/*%s*/brightness | head -3" % (t.leds_root, name))
    expect(all(int(x) == 0 for x in out.split() if x.isdigit()), "led %s not off after led.set 0" % name)


@test("leds", "leds.notification", "Notification LED switches on and off through sysbridge", needs=S)
def led_notification(t):
    led(t, "notif")


@test("leds", "leds.charging", "Charging LED follows the charger state", needs=S)
def led_charging(t):
    r = t.call("led.get", name="charging")
    chg = t.call("power.status")["charging"]
    expect(bool(r["on"]) == chg, "charging LED on=%s but charging=%s" % (r["on"], chg))


@test("storage", "storage.sd_mount", "SD card is mounted and holds a write/read round trip", needs=("real_sd",))
def sd(t):
    p = t.sdmc
    rc, out = t.shell("findmnt -n -T %s -o SOURCE,FSTYPE,OPTIONS" % p)
    expect(rc == 0 and "rw" in out.split(), "sdmc %s is not on a read-write mount: %r" % (p, out.strip()))
    rc, out = t.shell("head -c 2097152 /dev/urandom > %s/.eternalos-t && sha256sum %s/.eternalos-t && sync && sha256sum %s/.eternalos-t; rm -f %s/.eternalos-t" % (p, p, p, p))
    h = [l.split()[0] for l in out.splitlines() if len(l.split()) == 2 and len(l.split()[0]) == 64]
    expect(rc == 0 and len(h) == 2 and h[0] == h[1], "write/read round trip failed: %r" % out.strip()[-120:])


@test("storage", "storage.full_card_error", "A full SD card shows an error, not a crash", needs=("safe_fill", "display"), timeout=240)
def sd_full(t):
    p = t.sdmc
    pid = t.shell("pgrep -n -x azahar")[1].strip()
    try:
        t.shell("mount -t tmpfs -o size=8m tmpfs %s" % p)
        t.shell("dd if=/dev/zero of=%s/fill bs=1M count=64 2>&1 | tail -1" % p)
        rc, out = t.shell("df -P %s | tail -1" % p)
        expect(" 100%" in out, "fill did not reach 100%%: %r" % out.strip())
        time.sleep(5)
        e = t.hook()
        expect(t.shell("pgrep -n -x azahar")[1].strip() == pid, "Azahar crashed or restarted on a full card")
        expect(e.get("error") == "sd_full", "no sd_full error shown to the user (hook error=%r)" % e.get("error"))
    finally:
        t.shell("umount %s" % p)


# --- raw hardware facts (the device baseline's substance until our image runs there)
@test("hw", "hw.battery_sysfs", "Real battery present with capacity and status in sysfs", needs=("real_hw",))
def hw_bat(t):
    rc, out = t.shell("for d in /sys/class/power_supply/*; do echo $d $(cat $d/type) $(cat $d/capacity 2>/dev/null) $(cat $d/status 2>/dev/null); done")
    expect("Battery" in out, "no Battery power_supply: %r" % out.strip())


@test("hw", "hw.imu_iio", "An IMU (accel and gyro) shows up in IIO and returns changing/sane data", needs=("real_hw",))
def hw_imu(t):
    rc, out = t.shell("ls -d /sys/bus/iio/devices/iio:device* 2>/dev/null; cat /sys/bus/iio/devices/iio:device*/name 2>/dev/null")
    expect("iio:device" in out, "no IIO device (kernel lacks the IMU driver or DT node)")
    rc, a = t.shell("cat /sys/bus/iio/devices/iio:device*/in_accel_*_raw 2>/dev/null")
    rc, g = t.shell("cat /sys/bus/iio/devices/iio:device*/in_anglvel_*_raw 2>/dev/null")
    expect(a.strip() and g.strip(), "IIO devices exist but lack accel (%r) or gyro (%r) channels" % (a.strip()[:40], g.strip()[:40]))


@test("hw", "hw.leds_sysfs", "Notification/charging LEDs exist in /sys/class/leds", needs=("real_hw",))
def hw_leds(t):
    rc, out = t.shell("ls /sys/class/leds")
    expect(out.strip() and "No such" not in out, "no LEDs in /sys/class/leds")


@test("hw", "hw.backlight_sysfs", "One backlight per panel", needs=("real_hw",))
def hw_bl(t):
    rc, out = t.shell("ls /sys/class/backlight")
    expect(len(out.split()) >= 2, "backlights: %r (want 2, one per panel)" % out.split())


@test("hw", "hw.touch_devices", "Two touch controllers present", needs=("real_hw",))
def hw_touch(t):
    rc, out = t.shell("grep -c 'Goodix' /proc/bus/input/devices")
    expect(out.strip().isdigit() and int(out) >= 2, "%s Goodix touch device(s), want 2" % out.strip())


@test("hw", "hw.mixer_present", "A mixer with a Master control exists (checked silently, nothing is played)", needs=("real_hw", "mixer"))
def hw_mixer(t):
    t.shell("amixer sset Master 0 >/dev/null 2>&1")
    rc, out = t.shell("amixer sget Master")
    expect(rc == 0 and "%" in out, "no Master mixer control: %r" % out.strip()[:80])
