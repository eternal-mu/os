"""Local wireless between two devices; the 2-hour soak (opt-in)."""
import os, re, time
from ..core import test, expect


@test("local", "local.wireless_pair", "Two devices find each other over local wireless", needs=("second_device",))
def local_pair(t):
    expect(False, "local wireless (3DS local play / StreetPass) is not built; needs a second device to run against")


def sample(t):
    rc, out = t.shell("awk '/MemAvailable/{print $2}' /proc/meminfo; "
                      "cat /sys/class/thermal/thermal_zone*/temp 2>/dev/null | sort -n | tail -1; "
                      "cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq /sys/devices/system/cpu/cpu0/cpufreq/cpuinfo_max_freq 2>/dev/null; "
                      "pgrep -n -x azahar")
    n = out.split()
    return dict(mem_kb=int(n[0]), temp_c=int(n[1]) / 1000 if len(n) > 1 and n[1].isdigit() else None,
                cur=int(n[2]) if len(n) > 3 else None, max=int(n[3]) if len(n) > 4 else None, pid=n[-1] if len(n) > 1 else None)


@test("soak", "soak.long", "Soak (default 2 h): memory, temperature, throttling, no crash", opt_in="soak", timeout=7200 + 900)
def soak(t):
    secs = int(os.environ.get("ETERNALOS_SOAK_SECONDS", "7200"))
    t.launch_game()
    first = sample(t); rows = [first]; end = time.time() + secs; throttled = 0
    while time.time() < end:
        time.sleep(min(30, max(1, end - time.time())))
        s = sample(t); rows.append(s)
        expect(s["pid"] == first["pid"], "Azahar restarted/crashed during the soak (pid %s -> %s)" % (first["pid"], s["pid"]))
        if s["cur"] and s["max"] and s["cur"] < .7 * s["max"]:
            throttled += 1
    mem_drop = (first["mem_kb"] - rows[-1]["mem_kb"]) / 1024
    tmax = max((r["temp_c"] for r in rows if r["temp_c"] is not None), default=None)
    t.metric("mem_drop_mb", round(mem_drop)); t.metric("temp_max_c", tmax); t.metric("throttled_samples", throttled); t.metric("samples", len(rows))
    expect(mem_drop < 200, "available memory fell %d MB over the soak" % mem_drop)
    expect(tmax is None or tmax < 85, "temperature reached %s C" % tmax)
    expect(throttled <= .1 * len(rows), "CPU throttled in %d of %d samples" % (throttled, len(rows)))
