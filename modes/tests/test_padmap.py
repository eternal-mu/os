"""The RG DS pad reaches the games (device check 2, 2026-12-16: Azahar had only the keyboard profile, so face buttons, d-pad and circle pad could
not reach a game). The pad is the grabbed `gpio-keys-control` re-emitted by buttons.py as `eternalos-clone gpio-keys-control`; the stick is `adc-joystick`.
The mapping is generated at mode start from the device profile and the live input nodes (SDL's own GUID, button order and joystick order), for
Azahar, melonDS and RetroArch. The tests build a fake /sys/class/input with the real node names of the device. No device, no SDL."""
import json, os, sys, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'common'))
sys.path.insert(0, os.path.join(HERE, '..', '..'))
import modelib as ml, padmap, retro

ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))
RGDS = json.load(open(os.path.join(ROOT, 'devices/rgds/device.json')))
QEMU = json.load(open(os.path.join(ROOT, 'stage/overlay/etc/eternalos/device.json')))
MODES = ml.load_modes()
CLONE = "eternalos-clone gpio-keys-control"
# Linux key codes of the RG DS pad (BTN_SOUTH .. BTN_THUMBR, d-pad 0x220-0x223) and of the other nodes
PAD_KEYS = [0x130, 0x131, 0x133, 0x134, 0x136, 0x137, 0x138, 0x139, 0x13a, 0x13b, 0x13c, 0x13d, 0x13e, 0x220, 0x221, 0x222, 0x223]


def words(bits, n=768):
    """/sys/.../capabilities/* text: 64-bit hex words, most significant first."""
    v = 0
    for b in bits: v |= 1 << b
    return " ".join("%x" % ((v >> (64 * i)) & (2 ** 64 - 1)) for i in reversed(range(max(1, (n + 63) // 64))))


class Sys:
    """A fake /sys: devices under <root>/devices/<path>/input/inputN, the class dir <root>/class/input/inputN -> there."""
    def __init__(self, tmp):
        self.root = tmp
        self.n = 0
        os.makedirs(os.path.join(tmp, "class/input"))

    @property
    def input_dir(self): return os.path.join(self.root, "class/input")

    def add(self, name, parent, keys=(), absb=(), ident=(0x19, 1, 1, 0x100)):
        d = os.path.join(self.root, "devices", parent, "input/input%d" % self.n)
        os.makedirs(os.path.join(d, "id")); os.makedirs(os.path.join(d, "capabilities")); os.makedirs(os.path.join(d, "event%d" % self.n))
        open(os.path.join(d, "name"), "w").write(name + "\n")
        for k, v in zip(("bustype", "vendor", "product", "version"), ident): open(os.path.join(d, "id", k), "w").write("%04x\n" % v)
        open(os.path.join(d, "capabilities/key"), "w").write(words(keys) + "\n")
        open(os.path.join(d, "capabilities/abs"), "w").write(words(absb, 64) + "\n")
        os.symlink(d, os.path.join(self.root, "class/input/input%d" % self.n))
        self.n += 1


def rgds_sys(tmp, clone=True, stick_abs=(0, 1)):
    s = Sys(tmp)
    s.add("adc-keys-home", "platform/adc-keys-home", keys=[278])
    s.add("gpio-keys-volume", "platform/gpio-keys-volume", keys=[114, 115])
    s.add("Goodix Capacitive TouchScreen", "platform/fe5c0000.i2c/i2c-3/3-0014", keys=[0x14a], absb=[0, 1, 0x35, 0x36], ident=(0x18, 0x416, 0x911, 0x100))
    s.add("Goodix Capacitive TouchScreen", "platform/fe5e0000.i2c/i2c-5/5-0014", keys=[0x14a], absb=[0, 1, 0x35, 0x36], ident=(0x18, 0x416, 0x911, 0x100))
    s.add("gpio-keys-control", "platform/gpio-keys-control", keys=PAD_KEYS, ident=(0x19, 1, 1, 0x100))
    s.add("adc-joystick", "platform/adc-joystick", absb=list(stick_abs), ident=(0x19, 0, 0, 0))
    s.add("rk805 pwrkey", "platform/rk805-pwrkey", keys=[116])
    if clone: s.add(CLONE, "virtual", keys=PAD_KEYS, ident=(0x19, 1, 1, 0x100))
    return s


class Sdl(unittest.TestCase):
    def test_crc16_is_sdls_crc16_arc(self):
        self.assertEqual(padmap.crc16(b"123456789"), 0xBB3D)
        self.assertEqual(padmap.crc16(b""), 0)

    def test_guid_layout_bus_crc_vendor_product_version(self):
        g = padmap.sdl_guid(3, 0x054c, 0x09cc, 0x0111, "Wireless Controller")
        c = padmap.crc16(b"Wireless Controller")
        self.assertEqual(g, "0300" + "%02x%02x" % (c & 255, c >> 8) + "4c050000" + "cc090000" + "11010000")
        self.assertEqual(len(g), 32)

    def test_guid_without_vendor_and_product_carries_the_name(self):
        g = padmap.sdl_guid(0x19, 0, 0, 0, "adc-joystick")
        self.assertEqual(g[:4], "1900"); self.assertEqual(bytes.fromhex(g[8:]).rstrip(b"\0"), b"adc-joystic")   # SDL keeps 11 characters


class ReadInputs(unittest.TestCase):
    def test_reads_names_ident_keys_and_axes_in_sdl_order(self):
        with tempfile.TemporaryDirectory() as t:
            s = rgds_sys(t)
            nodes = padmap.read_inputs(s.input_dir)
            by = {n["name"]: n for n in nodes}
            self.assertEqual(by["gpio-keys-control"]["ident"], (0x19, 1, 1, 0x100))
            self.assertEqual(sorted(by["gpio-keys-control"]["keys"]), sorted(PAD_KEYS))
            self.assertEqual(by["adc-joystick"]["abs"], [0, 1])
            self.assertEqual(len([n for n in nodes if n["name"] == "Goodix Capacitive TouchScreen"]), 2)


class PadFor(unittest.TestCase):
    def pad(self, **kw):
        with tempfile.TemporaryDirectory() as t:
            return padmap.pad_for(RGDS, rgds_sys(t, **kw).input_dir)

    def test_profile_declares_the_pad_by_its_real_node_names(self):
        p = RGDS["pad"]
        self.assertEqual(p["evdev"], "gpio-keys-control"); self.assertEqual(p["clone"], CLONE)
        self.assertEqual(p["stick"]["evdev"], "adc-joystick")

    def test_button_indices_follow_sdls_order_of_the_key_codes(self):
        b = self.pad()["buttons"]
        # SDL numbers the pad's key codes ascending from BTN_JOYSTICK (0x120): SOUTH 0, EAST 1, NORTH 2, WEST 3, TL 4, TR 5, ..., d-pad last
        self.assertEqual((b["B"], b["A"], b["X"], b["Y"]), (0, 1, 2, 3))
        self.assertEqual((b["L"], b["R"]), (4, 5))
        self.assertEqual((b["Select"], b["Start"]), (8, 9))
        self.assertEqual((b["Up"], b["Down"], b["Left"], b["Right"]), (13, 14, 15, 16))

    def test_index_follows_the_keys_the_node_really_has(self):
        with tempfile.TemporaryDirectory() as t:
            s = Sys(t)   # no BTN_NORTH: WEST moves down one
            keys = [k for k in PAD_KEYS if k != 0x133]
            s.add("gpio-keys-control", "platform/gpio-keys-control", keys=keys)
            b = padmap.pad_for(RGDS, s.input_dir)["buttons"]
            self.assertEqual((b["B"], b["A"], b["Y"], b["L"]), (0, 1, 2, 3))

    def test_guid_is_the_clones_name_with_the_nodes_ident(self):
        g = self.pad()["guid"]
        self.assertEqual(g, padmap.sdl_guid(0x19, 1, 1, 0x100, CLONE))

    def test_clone_not_there_yet_still_maps_from_the_physical_node(self):
        p = self.pad(clone=False)
        self.assertEqual(p["guid"], padmap.sdl_guid(0x19, 1, 1, 0x100, CLONE))
        self.assertEqual(p["buttons"]["A"], 1)

    def test_joystick_index_counts_the_nodes_sdl_lists_in_sysfs_path_order(self):
        # platform/adc-joystick (0), platform/gpio-keys-control (1), virtual/<clone> (2): touch, home, volume, power keys are not joysticks
        self.assertEqual(self.pad()["joy_index"], 2)
        self.assertEqual(self.pad(clone=False)["joy_index"], 2)

    def test_circle_pad_is_the_adc_joystick_axes(self):
        s = self.pad()["stick"]
        self.assertEqual(s["guid"], padmap.sdl_guid(0x19, 0, 0, 0, "adc-joystick"))
        self.assertEqual((s["axis_x"], s["axis_y"]), (0, 1))

    def test_stick_axes_are_ranked_among_the_present_axes(self):
        with tempfile.TemporaryDirectory() as t:
            s = rgds_sys(t, stick_abs=(2, 0, 1, 5))   # X, Y, Z, RZ: axis_x 0, axis_y 1
            st = padmap.pad_for(RGDS, s.input_dir)["stick"]
            self.assertEqual((st["axis_x"], st["axis_y"]), (0, 1))

    def test_no_stick_node_means_no_circle_pad(self):
        with tempfile.TemporaryDirectory() as t:
            s = Sys(t); s.add("gpio-keys-control", "platform/gpio-keys-control", keys=PAD_KEYS)
            self.assertIsNone(padmap.pad_for(RGDS, s.input_dir)["stick"])

    def test_no_pad_node_at_all_means_no_mapping(self):
        with tempfile.TemporaryDirectory() as t:
            self.assertIsNone(padmap.pad_for(RGDS, Sys(t).input_dir))

    def test_a_profile_without_a_pad_block_maps_nothing(self):
        with tempfile.TemporaryDirectory() as t:
            d = rgds_sys(t).input_dir
            self.assertIsNone(padmap.pad_for(QEMU, d))
            self.assertIsNone(padmap.pad_for({}, d))
            self.assertIsNone(padmap.pad_for(None, "/nonexistent"))


class Azahar(unittest.TestCase):
    def frag(self, profile=RGDS, base=""):
        with tempfile.TemporaryDirectory() as t:
            return ml.azahar_pad_ini(profile, base=base, sysfs=rgds_sys(t).input_dir)

    def test_every_3ds_button_has_an_sdl_binding_on_the_clone_guid(self):
        f = self.frag(); g = padmap.sdl_guid(0x19, 1, 1, 0x100, CLONE)
        self.assertTrue(f.startswith("[Controls]\n"))
        for name, idx in (("a", 1), ("b", 0), ("x", 2), ("y", 3), ("l", 4), ("r", 5), ("select", 8), ("start", 9), ("up", 13), ("down", 14), ("left", 15), ("right", 16)):
            self.assertIn("profiles\\1\\button_%s\\default=false\n" % name, f)
            self.assertIn("profiles\\1\\button_%s=\"engine:sdl,guid:%s,port:0,button:%d\"\n" % (name, g, idx), f)

    def test_circle_pad_from_the_stick(self):
        f = self.frag(); g = padmap.sdl_guid(0x19, 0, 0, 0, "adc-joystick")
        self.assertIn("profiles\\1\\circle_pad=\"engine:sdl,guid:%s,port:0,axis_x:0,axis_y:1" % g, f)

    def test_first_boot_adds_the_profile_array_once(self):
        self.assertIn("profiles\\size=1\n", self.frag(base="[UI]\nx=1\n"))
        self.assertNotIn("profiles\\size", self.frag(base="[Controls]\nprofiles\\size=1\n"))

    def test_merged_into_the_kiosk_config_keeps_the_keyboard_profile_and_motion(self):
        base = "[Controls]\nprofiles\\size=1\nprofiles\\1\\name=default\nprofiles\\1\\button_zl\\default=true\n[Audio]\nx=1\n"
        out = ml.merge_ini(base, self.frag(base=base) + ml.azahar_motion_ini({}, RGDS, base=base))
        self.assertIn("profiles\\1\\name=default", out); self.assertIn("button_zl\\default=true", out); self.assertIn("[Audio]", out)
        self.assertEqual(out.count("profiles\\1\\button_a="), 1)
        self.assertEqual(out.count("profiles\\size=1"), 1)
        self.assertIn("motion_device=engine:otherhookudp", out)

    def test_the_vm_profile_and_a_missing_pad_write_nothing(self):
        self.assertEqual(self.frag(profile=QEMU), "")
        self.assertEqual(self.frag(profile={}), "")
        self.assertEqual(ml.azahar_pad_ini(RGDS, sysfs="/nonexistent"), "")


class Melonds(unittest.TestCase):
    def conf(self, profile):
        with tempfile.TemporaryDirectory() as t:
            c, _ = ml.build_config("ds", MODES, {}, storage="/storage", profile=profile, sysfs=rgds_sys(t).input_dir)
            return c

    def test_joystick_buttons_and_the_clones_joystick_id(self):
        import tomllib
        c = tomllib.loads(self.conf(RGDS))
        j = c["Instance0"]["Joystick"]
        self.assertEqual((j["A"], j["B"], j["X"], j["Y"], j["L"], j["R"], j["Start"], j["Select"]), (1, 0, 2, 3, 4, 5, 9, 8))
        self.assertEqual((j["Up"], j["Down"], j["Left"], j["Right"]), (13, 14, 15, 16))
        self.assertEqual(c["Instance0"]["JoystickID"], 2)

    def test_vm_profile_has_no_joystick_table_values(self):
        import tomllib
        c = tomllib.loads(self.conf(QEMU))
        self.assertNotIn("Up", c["Instance0"].get("Joystick", {})); self.assertNotIn("JoystickID", c["Instance0"])


class RetroArch(unittest.TestCase):
    def cfg(self, profile):
        with tempfile.TemporaryDirectory() as t:
            return retro.build_cfg({}, "nes", "/storage", "gid", MODES, profile=profile, sysfs=rgds_sys(t).input_dir)

    def test_player_one_is_the_clone_with_its_buttons(self):
        c = self.cfg(RGDS)
        self.assertEqual((c["input_player1_a_btn"], c["input_player1_b_btn"], c["input_player1_x_btn"], c["input_player1_y_btn"]), ("1", "0", "2", "3"))
        self.assertEqual((c["input_player1_up_btn"], c["input_player1_right_btn"]), ("13", "16"))
        self.assertEqual((c["input_player1_l_btn"], c["input_player1_r_btn"], c["input_player1_start_btn"], c["input_player1_select_btn"]), ("4", "5", "9", "8"))
        self.assertEqual(c["input_player1_joypad_index"], "2"); self.assertEqual(c["input_joypad_driver"], "sdl2")
        self.assertEqual(c["input_autodetect_enable"], "false")

    def test_vm_profile_keeps_the_keyboard_only(self):
        c = self.cfg(QEMU)
        self.assertNotIn("input_player1_a_btn", c); self.assertNotIn("input_player1_joypad_index", c)
        self.assertEqual(c["input_player1_a"], "x")


if __name__ == "__main__":
    unittest.main()


class QtQuoting(Azahar):
    """Found on the RG DS 12-17: an unquoted value with commas is a string list to QSettings, so Azahar read every binding as empty,
    fell back to its keyboard defaults and wrote those into its config: no physical button worked."""
    def test_every_sdl_value_is_quoted(self):
        import re
        bad = [l for l in self.frag().splitlines() if "engine:sdl" in l and not re.search(r'="[^"]*"$', l)]
        self.assertEqual(bad, [])
