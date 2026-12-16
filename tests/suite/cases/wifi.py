"""Wi-Fi: scan, join, wrong password, connection test, status bars, wireless toggle. VM: mac80211_hwsim + hostapd; device: a bench AP."""
import time
from ..core import test, expect, px, hue
from .. import ui

N = ("sysbridge", "wifi_fixture")


def pill(t):
    """Status-bar Internet pill (native top-screen pixel): blue = connected to the Internet, else idle."""
    r, g, b = px(t.shot("top"), "top", 32, 5)
    return "internet" if b > 200 and r < 100 else "idle"


def slot(t, n, ssid, sec, pw=""):
    return t.call("wifi.slot_set", slot=n, ssid=ssid, security=sec, passphrase=pw)


def fixture(t):
    if not getattr(t, "_wifi_fix", False):
        t.wifi_fixture_up(); t._wifi_fix = True
    return t


@test("wifi", "wifi.scan", "Scan lists the fixture networks incl. WPA3", needs=N)
def scan(t):
    fixture(t)
    nets = t.call("wifi.scan", fresh=True)["networks"]
    names = {n["ssid"]: n for n in nets}
    expect(len(nets) >= 4, "scan found %d networks, want 4: %s" % (len(nets), sorted(names)))
    expect(names.get("DUO-SAE", {}).get("security") == "wpa3", "DUO-SAE not reported as wpa3")
    expect(all(0 <= n["signal"] <= 100 for n in nets), "signal outside 0..100")


@test("wifi", "wifi.join", "Join an open and a WPA2 network (DHCP lease, default route)", needs=N, timeout=240)
def join(t):
    fixture(t)
    slot(t, 1, "DUO-CAFE", "open"); t.call("wifi.connect", slot=1)
    expect(t.call("wifi.status")["ssid"] == "DUO-CAFE", "not linked to DUO-CAFE")
    slot(t, 3, "DUO-HOME", "wpa2", "eternalos-home-pw"); t.call("wifi.connect", slot=3)
    st = t.call("wifi.status")
    expect(st["linked"] and st["ssid"] == "DUO-HOME", "not linked to DUO-HOME: %s" % st)
    if "our_image" in t.caps:
        rc, out = t.shell("ip -4 route show default")
        expect("via 10.10.1.1" in out, "default route not via the AP: %r" % out.strip())


@test("wifi", "wifi.wrong_password", "Wrong password reports bad_password", needs=N)
def wrong_pw(t):
    fixture(t)
    slot(t, 2, "DUO-LOCKED", "wpa2", "not-the-password")
    r = t.bridge("wifi.connect", slot=2)
    expect(not r.get("ok") and r.get("error") == "bad_password", "wrong password gave %r" % r)


@test("wifi", "wifi.wpa3_refused", "A WPA3 slot is refused (3DS settings cannot represent it)", needs=N)
def wpa3(t):
    r = t.bridge("wifi.slot_set", slot=1, ssid="DUO-SAE", security="wpa3", passphrase="x")
    expect(not r.get("ok") and r.get("error") == "unsupported", "WPA3 slot gave %r" % r)


@test("wifi", "wifi.connection_test", "3DS connection test passes through System Settings", needs=N + ("display", "input"), timeout=400)
def connection_test(t):
    fixture(t)
    t.call("wifi.disconnect", slot=1) if t.call("wifi.status")["linked"] else None
    t.ensure_home()
    ui.taps(t, ui.SETTINGS, 15); ui.taps(t, ui.SEARCH_AP, 5)
    ui.taps(t, [ui.PICK_FIRST_AP], 5); ui.taps(t, [ui.SAVE_OK], 12)
    expect(t.call("wifi.status")["linked"], "Settings save did not join a network")
    ui.taps(t, [ui.TEST_OK], 20)
    r, g, b = px(t.shot("top"), "top", 64, 155)
    expect(b > 200 and r < 120, "connection-test icons not blue (rgb %s)" % ((r, g, b),))


@test("wifi", "wifi.status_bars", "Status bar shows Internet when linked, idle when not", needs=N + ("display",))
def status_bars(t):
    fixture(t)
    t.ensure_home()
    slot(t, 1, "DUO-CAFE", "open"); t.call("wifi.connect", slot=1); time.sleep(8)
    expect(pill(t) == "internet", "pill not Internet while linked")
    t.call("wifi.disconnect", slot=1); time.sleep(8)
    expect(pill(t) == "idle", "pill still Internet after disconnect")


@test("wifi", "wifi.toggle", "Wireless toggle: off blocks only the station radio and idles the bar; on rejoins", needs=N + ("display",), timeout=240)
def toggle(t):
    fixture(t)
    slot(t, 1, "DUO-CAFE", "open"); t.call("wifi.connect", slot=1)
    t.call("wifi.enable", enabled=False); time.sleep(6)
    st = t.call("wifi.status")
    expect(not st["enabled"] and not st["linked"], "radio off but status %s" % st)
    if "our_image" in t.caps:
        rc, out = t.shell("rfkill -n -o ID,SOFT")
        expect("0 blocked" in out and not any(l.split()[:1] in (["1"], ["2"], ["3"], ["4"]) and "blocked" in l and "unblocked" not in l
                                              for l in out.splitlines()), "rfkill state wrong (AP radios must stay up): %r" % out)
    expect(pill(t) == "idle", "bar not idle with the radio off")
    t.call("wifi.enable", enabled=True)
    t.wait_for(lambda: t.call("wifi.status")["linked"], 60, 3, "rejoin after the radio comes back")
    time.sleep(6)
    expect(pill(t) == "internet", "pill did not return after rejoin")
