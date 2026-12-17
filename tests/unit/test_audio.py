import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "sysbridge"))
from audio import Audio, EvdevJack, FakeJack  # noqa: E402
from hw import Mixer  # noqa: E402
from store import Store  # noqa: E402

PROFILE = {"audio": {"route": {"speaker": [["amixer", "sset", "Speaker", "on"], ["amixer", "sset", "Headphone", "off"]],
                                "headphones": [["amixer", "sset", "Headphone", "on"], ["amixer", "sset", "Speaker", "off"]]},
                     "mic": {"source": "mic0"}}}


class Rec:
    def __init__(self):
        self.calls = []

    def __call__(self, argv, **kw):
        self.calls.append(argv)


def make(profile=PROFILE, plugged=False):
    d = tempfile.mkdtemp()
    st, mx, jack, rec = Store(d + "/s.json"), Mixer("none"), FakeJack(plugged), Rec()
    return Audio(st, mx, profile, jack=jack, runner=rec), st, mx, jack, rec


class AudioTest(unittest.TestCase):

    def test_missing_route_tool_never_crashes(self):
        """A route command whose tool is not installed (no alsa-utils in the image) must not take sysbridge down."""
        def missing(argv, **kw):
            raise FileNotFoundError(argv[0])
        d = tempfile.mkdtemp()
        st, jack = Store(d + "/s.json"), FakeJack(False)
        a = Audio(st, Mixer("none"), PROFILE, jack=jack, runner=missing)
        self.assertEqual(a.output, "speaker")
        jack.plugged = True
        self.assertTrue(a.poll())
        self.assertEqual(a.output, "headphones")

    def test_route_flips_both_ways(self):
        a, st, mx, jack, rec = make()
        self.assertEqual(a.status()["output"], "speaker")
        rec.calls.clear(); jack.plugged = True
        self.assertTrue(a.poll()); self.assertEqual((a.status()["jack"], a.output), (True, "headphones"))
        self.assertEqual(rec.calls[0], ["amixer", "sset", "Headphone", "on"])
        rec.calls.clear(); jack.plugged = False
        self.assertTrue(a.poll()); self.assertEqual(a.output, "speaker"); self.assertEqual(rec.calls[0], ["amixer", "sset", "Speaker", "on"])
        self.assertFalse(a.poll())  # no change, no commands
        self.assertEqual(len(rec.calls), 2)

    def test_volume_kept_per_output(self):
        a, st, mx, jack, rec = make()
        a.set_setting("audio.volume", 70)
        jack.plugged = True; a.poll()
        self.assertEqual((st.get("audio.volume"), mx.get()), (30, 30))  # headphones default
        a.set_setting("audio.volume", 20)
        jack.plugged = False; a.poll()
        self.assertEqual((st.get("audio.volume"), mx.get()), (70, 70))
        jack.plugged = True; a.poll()
        self.assertEqual(st.get("audio.volume"), 20)
        self.assertEqual(a.status()["volume"], {"speaker": 70, "headphones": 20})

    def test_mute_stays_through_route_change(self):
        a, st, mx, jack, rec = make()
        st.set("audio.mute", True); jack.plugged = True; a.poll()
        self.assertEqual(mx.get(), 0)

    def test_startup_keeps_stored_volume_even_with_jack_in(self):
        d = tempfile.mkdtemp(); st = Store(d + "/s.json"); st.set("audio.volume", 64)
        a = Audio(st, Mixer("none"), PROFILE, jack=FakeJack(True), runner=Rec())
        self.assertEqual((a.output, st.get("audio.volume")), ("headphones", 64))

    def test_events(self):
        a, st, mx, jack, rec = make()
        base = a.events_since(0)["seq"]
        jack.plugged = True; a.poll()
        ev = a.events_since(base)["events"]
        self.assertEqual([(e["type"], e["value"]) for e in ev], [("jack", True), ("output", "headphones")])
        self.assertEqual(a.events_since(a.seq)["events"], [])

    def test_mic_default_on_and_setting(self):
        a, st, *_ = make()
        self.assertEqual(a.status()["mic"], {"present": True, "enabled": True, "active": True, "source": "mic0", "input": "device", "mode": "device"})
        a.set_setting("audio.mic", False)
        self.assertFalse(a.status()["mic"]["active"])

    def test_mic_mode_is_what_the_game_hears(self):
        """mode: device (the real capture source), blow (steady noise, works with no mic at all) or off (silence); the master switch wins."""
        for present, enabled, inp, mode in ((True, True, "device", "device"), (True, True, "blow", "blow"), (True, True, "off", "off"),
                                            (False, True, "device", "off"), (False, True, "blow", "blow"), (True, False, "device", "off"),
                                            (True, False, "blow", "off"), (True, True, "junk", "device")):
            a, st, *_ = make(PROFILE if present else {"audio": {"mic": {"source": None}}})
            st.set("audio.mic", enabled); st.values["audio.mic.input"] = inp
            m = a.status()["mic"]
            self.assertEqual((m["mode"], m["active"]), (mode, mode == "device"), (present, enabled, inp))

    def test_changing_the_input_is_a_mic_event(self):
        a, st, *_ = make()
        seq = a.seq
        a.set_setting("audio.mic.input", "blow")
        self.assertEqual((a.status()["mic"]["mode"], a.events_since(seq)["events"][-1]["type"], a.events_since(seq)["events"][-1]["value"]), ("blow", "mic", "blow"))

    def test_no_mic_device_means_inactive_not_error(self):
        a, *_ = make({"audio": {"mic": {"source": None}}})
        self.assertEqual(a.status()["mic"], {"present": False, "enabled": True, "active": False, "source": "", "input": "device", "mode": "off"})
        a2, *_ = make({})  # no audio section at all
        self.assertFalse(a2.status()["mic"]["active"]); self.assertEqual(a2.output, "speaker")

    def test_unreadable_jack_keeps_state(self):
        class Gone:
            def read(self): return None
        a, *_ = make(); a.jack = Gone()
        self.assertFalse(a.poll()); self.assertEqual(a.output, "speaker")


class EvdevTest(unittest.TestCase):
    def test_missing_device_reads_none(self):
        d = tempfile.mkdtemp()
        self.assertIsNone(EvdevJack(name="x", sysfs=d).read())
        self.assertIsNone(EvdevJack(path=d + "/nope").read())

    def test_find_by_name(self):
        d = tempfile.mkdtemp(); os.makedirs(d + "/input3/event7")
        open(d + "/input3/name", "w").write("rk817 Headphones\n")
        self.assertEqual(EvdevJack(name="Headphones", sysfs=d, dev="/dev/input")._find(), "/dev/input/event7")


if __name__ == "__main__":
    unittest.main()


class AlsaMixerTest(unittest.TestCase):
    def test_alsa_set_get_and_missing_tool(self):
        class R:
            def __init__(self, out=""): self.calls, self.out = [], out
            def __call__(self, argv, **kw):
                self.calls.append(argv)
                class P: stdout = self.out
                return P
        r = R("  Front Left: Playback 54 [73%] [-20.00dB] [on]\n"); m = Mixer("alsa", r, card="Intel", control="PCM")
        m.set(40); self.assertEqual(r.calls[-1], ["amixer", "-q", "-c", "Intel", "sset", "PCM", "40%"])
        self.assertEqual(m.get(), 73)
        def boom(*a, **k): raise FileNotFoundError("amixer")
        m2 = Mixer("alsa", boom); m2.set(10); self.assertEqual(m2.get(), 10)  # no raise, level remembered


class BridgeTest(unittest.TestCase):
    def test_rgds_speaker_setting_updates_mixer_and_volume_keys(self):
        from pathlib import Path
        from backends import FakeWifi
        from buttons import Actions
        from hw import load_profile
        from sysbridge import Bridge

        profile = load_profile(Path(__file__).resolve().parents[2] / "devices/rgds/device.json")
        cfg = profile["audio"]
        rec, st, jack = Rec(), Store(), FakeJack()
        mixer = Mixer(cfg["backend"], rec, **cfg["mixer"])
        audio = Audio(st, mixer, profile, jack=jack, runner=rec)
        bridge = Bridge(FakeWifi({}), store=st, profile=profile, mixer=mixer, audio=audio)
        actions = Actions(lambda req: {"result": bridge.handle(req)}, None, log=lambda _: None)
        command = ["amixer", "-q", "-c", "rk817ext", "sset", "Master"]

        def setting(key, value):
            bridge.handle({"cmd": "settings.set", "key": key, "value": value})

        setting("audio.volume.speaker", 62)
        self.assertEqual(rec.calls[-1], command + ["62%"])
        self.assertEqual(st.get("audio.volume"), 62)
        actions.run("volume_up")
        self.assertEqual(rec.calls[-1], command + ["67%"])
        self.assertEqual(st.get("audio.volume.speaker"), 67)

        jack.plugged = True
        audio.poll()
        rec.calls.clear()
        setting("audio.volume.speaker", 42)
        self.assertEqual(rec.calls, [])
        self.assertEqual(st.get("audio.volume"), 30)
        jack.plugged = False
        audio.poll()
        self.assertEqual(rec.calls[-1], command + ["42%"])
        setting("audio.mute", True)
        setting("audio.volume.speaker", 71)
        self.assertEqual(rec.calls[-1], command + ["0%"])
        setting("audio.mute", False)
        self.assertEqual(rec.calls[-1], command + ["71%"])

    def test_commands_and_settings_hook(self):
        from backends import FakeWifi
        from sysbridge import Bridge
        a, st, mx, jack, rec = make()
        b = Bridge(FakeWifi({}), mixer=mx, store=st, profile=PROFILE, audio=a)
        self.assertEqual(b.handle({"cmd": "audio.status"})["output"], "speaker")
        b.handle({"cmd": "settings.set", "key": "audio.volume", "value": 66})
        self.assertEqual(st.get("audio.volume.speaker"), 66)
        b.handle({"cmd": "settings.set", "key": "audio.mic", "value": False})
        self.assertFalse(b.handle({"cmd": "audio.status"})["mic"]["active"])
        self.assertEqual(b.handle({"cmd": "audio.events", "since": 0})["events"][-1]["type"], "mic")
