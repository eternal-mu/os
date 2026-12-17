"""RG DS release blockers from device check 2 (2026-12-16), items 2-6: touch per panel, ota.json on the card, display.panels, the bug-report grim
under the kiosk's Wayland session, stray macOS files in the copied state. Host tests only (fake swaymsg/runuser/chown, no device)."""
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "sysbridge"))
sys.path.insert(0, str(ROOT))
import screens_conf as sc  # noqa: E402
import screenfit  # noqa: E402
import report  # noqa: E402

RGDS_TOML = ROOT / "devices/rgds.screens.toml"


class TouchPerPanel(unittest.TestCase):
    """Both Goodix controllers have one name and one sway identifier (1046:911), so sway cannot map them apart: a udev rule per I2C path sets
    WL_OUTPUT (libinput -> wlroots -> sway maps the touch to that output). The 3DS top screen has no touch: its controller is ignored."""

    def setUp(self):
        self.d = sc.load(RGDS_TOML)

    def test_bottom_controller_goes_to_the_bottom_output_by_i2c_path(self):
        r = sc.touch_udev_rules(self.d)
        line = [ln for ln in r.splitlines() if "fe5e0000.i2c" in ln][0]
        self.assertIn('ENV{WL_OUTPUT}="DSI-1"', line)
        self.assertIn('ENV{ID_INPUT_TOUCHSCREEN}=="1"', line)

    def test_top_controller_is_ignored_for_homes_without_top_touch(self):
        line = [ln for ln in sc.touch_udev_rules(self.d).splitlines() if "fe5c0000.i2c" in ln][0]
        self.assertIn('ENV{LIBINPUT_IGNORE_DEVICE}="1"', line)
        self.assertNotIn("WL_OUTPUT", line)

    def test_top_controller_maps_to_its_own_panel_when_a_home_uses_it(self):
        self.d["touch"]["top"] = "map"
        line = [ln for ln in sc.touch_udev_rules(self.d).splitlines() if "fe5c0000.i2c" in ln][0]
        self.assertIn('ENV{WL_OUTPUT}="DSI-2"', line)
        self.assertNotIn("IGNORE", line)

    def test_bad_top_value_is_refused(self):
        with tempfile.NamedTemporaryFile("w", suffix=".toml", delete=False) as f:
            f.write(RGDS_TOML.read_text().replace('top = "ignore"', 'top = "both"'))
        with self.assertRaises(SystemExit):
            sc.load(f.name)

    def test_name_only_devices_get_no_udev_rules(self):
        d = sc.load(ROOT / "devices/qemu.screens.toml")
        self.assertEqual(sc.touch_udev_rules(d), "")

    def test_cli_writes_the_rule_file_for_the_rgds_only(self):
        with tempfile.TemporaryDirectory() as t:
            subprocess.run([sys.executable, str(ROOT / "tools/screens_conf.py"), str(RGDS_TOML), t], check=True)
            self.assertIn("WL_OUTPUT", (Path(t) / "etc/udev/rules.d/71-eternalos-touch.rules").read_text())
            self.assertTrue(json.loads((Path(t) / "etc/eternalos/screens.json").read_text())["touch"]["udev"])
        with tempfile.TemporaryDirectory() as t:
            subprocess.run([sys.executable, str(ROOT / "tools/screens_conf.py"), str(ROOT / "devices/qemu.screens.toml"), t], check=True)
            self.assertFalse((Path(t) / "etc/udev/rules.d").exists())

    def run_inputs(self, screens):
        """eternalos-inputs against a fake swaymsg that lists two same-named Goodix devices; returns the commands it sent."""
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            (t / "screens.json").write_text(json.dumps(screens))
            fake = t / "bin"; fake.mkdir()
            inputs = json.dumps([{"identifier": "1046:911:Goodix_Capacitive_TouchScreen", "name": "Goodix Capacitive TouchScreen", "type": "touch"},
                                 {"identifier": "1046:911:Goodix_Capacitive_TouchScreen", "name": "Goodix Capacitive TouchScreen", "type": "touch"}])
            (fake / "swaymsg").write_text('#!/bin/sh\ncase "$1" in -t) [ "$2" = get_inputs ] && echo \'%s\'; exit 0;; esac\necho "$@" >> %s\n' % (inputs, t / "sent"))
            (fake / "swaymsg").chmod(0o755)
            env = dict(os.environ, PATH=str(fake) + ":" + os.environ["PATH"], ETERNALOS_SCREENS=str(t / "screens.json"))
            subprocess.run(["bash", str(ROOT / "stage/overlay/usr/local/bin/eternalos-inputs")], env=env, check=True, timeout=20)
            return (t / "sent").read_text() if (t / "sent").exists() else ""

    def test_eternalos_inputs_maps_the_shared_identifier_once_with_udev(self):
        """sway 1.10.1 ignores the udev WL_OUTPUT property (proved on the RG DS 2026-12-17: a virtual Goodix with WL_OUTPUT=DSI-1
        spanned both panels, an explicit map_to_output worked), so the one touch device sway sees (the other is
        LIBINPUT_IGNORE_DEVICE) is mapped by identifier, once, and never disabled."""
        scr = json.loads(json.dumps(self.d)); scr["touch"]["udev"] = True
        sent = self.run_inputs(scr).strip().splitlines()
        self.assertEqual(sent, ['input "1046:911:Goodix_Capacitive_TouchScreen" map_to_output DSI-1'])

    def test_eternalos_inputs_still_maps_by_name_without_udev(self):
        scr = json.loads(json.dumps(self.d)); scr["touch"]["udev"] = False
        self.assertIn("map_to_output DSI-1", self.run_inputs(scr))


class OtaOnTheCard(unittest.TestCase):
    def test_ota_json_is_beta_with_the_test_host_manifest(self):
        c = json.loads((ROOT / "devices/rgds/ota.json").read_text())
        self.assertEqual(c["channel_default"], "beta")
        # Kyle 12-17: beta.1 is the first public image and bakes in the stable update address, which names no GitHub repo (site/updates in the CL repo
        # redirects /os/<channel>/<file> to the eternal-mu/os release; a 404 behind it, before the first release, is "no update right now")
        self.assertEqual(c["manifest_url"]["beta"], "https://updates.eternal.mu/os/beta/manifest.json")
        self.assertEqual(c["manifest_url"]["stable"], "https://updates.eternal.mu/os/stable/manifest.json")
        self.assertNotIn("github.com", json.dumps(c))
        self.assertEqual(c["hosts"], [])   # blobs are named relative to the manifest, so none needs another host
        self.assertIn("https://updates.eternal.mu/os/beta/manifest.json", (ROOT / "docs/ota.md").read_text())
        self.assertEqual(c["pubkeys"], "/etc/eternalos/ota-pubkeys"); self.assertFalse(c.get("allow_http", False))
        self.assertTrue((ROOT / "stage/overlay/etc/eternalos/ota-pubkeys").exists())

    def test_the_card_build_installs_it_with_the_release_file(self):
        b = (ROOT / "devices/rgds/boot/build.sh").read_text()
        self.assertIn('cp "$HERE/devices/rgds/ota.json" "$L/etc/eternalos/ota.json"', b)
        self.assertIn('"$L/etc/eternalos/ota-release.json"', b)
        c = json.loads((ROOT / "devices/rgds/ota.json").read_text())
        self.assertEqual(c["release"], "/etc/eternalos/ota-release.json")
        r = json.loads((ROOT / "devices/rgds/ota-release.json").read_text())
        self.assertIsInstance(r["build"], int); self.assertIn("version", r)

    def test_updates_page_answers_instead_of_ota_unavailable(self):
        from ota.api import from_file
        from ota.errors import OtaError
        with tempfile.TemporaryDirectory() as t:
            c = json.loads((ROOT / "devices/rgds/ota.json").read_text())
            shutil.copy(ROOT / "stage/overlay/etc/eternalos/ota-pubkeys", Path(t) / "pk")
            shutil.copy(ROOT / "devices/rgds/ota-release.json", Path(t) / "rel.json")
            c.update(pubkeys=str(Path(t) / "pk"), release=str(Path(t) / "rel.json"), state_dir=str(Path(t) / "state"))
            (Path(t) / "ota.json").write_text(json.dumps(c))
            api = from_file(str(Path(t) / "ota.json"), "rgds")
            st = api.handle("ota.status", {})
            self.assertEqual(st["channel"], "beta"); self.assertEqual(st["state"], "idle")
            # no A/B slots on this layout: staging fails on the bootctl before anything is written
            with self.assertRaises(OtaError) as e:
                api.e.bc.target("system", "b")
            self.assertEqual(e.exception.code, "bootctl_failed")


class PanelsOnTheDevice(unittest.TestCase):
    def test_the_rgds_screen_map_gives_both_panels_sizes(self):
        with tempfile.TemporaryDirectory() as t:
            subprocess.run([sys.executable, str(ROOT / "tools/screens_conf.py"), str(RGDS_TOML), t], check=True)
            p = screenfit.panels_from_screens(json.loads((Path(t) / "etc/eternalos/screens.json").read_text()))
        self.assertEqual(set(p), {"top", "bottom"})
        self.assertEqual((p["top"]["w_px"], p["top"]["h_px"]), (640, 480)); self.assertAlmostEqual(p["bottom"]["w_mm"], 81.28)

    def test_every_device_that_ships_panel_sizes_keeps_them_through_the_conf(self):
        for f in (ROOT / "devices").glob("*.screens.toml"):
            d = tomllib.loads(f.read_text())
            if "size_mm" in d["top"]:
                with tempfile.TemporaryDirectory() as t:
                    subprocess.run([sys.executable, str(ROOT / "tools/screens_conf.py"), str(f), t], check=True)
                    self.assertTrue(screenfit.panels_from_screens(json.loads((Path(t) / "etc/eternalos/screens.json").read_text())), f.name)

    def test_preflight_refuses_a_devpack_whose_screens_json_has_no_sizes(self):
        s = (ROOT / "devices/rgds/preflight-static.sh").read_text()
        self.assertIn("size_mm", s)


class BugReportGrim(unittest.TestCase):
    """report.grim_grab ran grim as root with no Wayland environment: the shots of a bug report were empty on the device."""

    def run_grab(self, sockets=("wayland-1",), rc=0, out=b"\xff\xd8jpeg"):
        calls = []

        def run(argv, **kw):
            calls.append((argv, kw))
            if argv[:2] == ["id", "-u"]:
                return subprocess.CompletedProcess(argv, 0, stdout="1000\n", stderr="")
            return subprocess.CompletedProcess(argv, rc, stdout=out, stderr=b"")
        with tempfile.TemporaryDirectory() as t:
            os.makedirs(os.path.join(t, "1000"))
            for s in sockets: open(os.path.join(t, "1000", s), "w").close()
            data = report.grim_grab("DSI-2", os.path.join(t, "x.tmp"), run=run, runtime_base=t + "/")
        return data, calls

    def test_runs_as_the_kiosk_user_with_its_wayland_socket_and_reads_stdout(self):
        data, calls = self.run_grab()
        argv = [c[0] for c in calls if "grim" in c[0]][0]
        self.assertEqual(argv[:4], ["runuser", "-u", "kiosk", "--"])
        self.assertIn("XDG_RUNTIME_DIR=/run/user/1000", argv); self.assertIn("WAYLAND_DISPLAY=wayland-1", argv)
        self.assertEqual(argv[-1], "-"); self.assertIn("-o", argv); self.assertEqual(argv[argv.index("-o") + 1], "DSI-2")
        self.assertEqual(data, b"\xff\xd8jpeg")

    def test_failure_is_none(self):
        self.assertIsNone(self.run_grab(rc=1)[0])
        self.assertIsNone(self.run_grab(out=b"")[0])


class StrayMacFiles(unittest.TestCase):
    """The card is built on a Mac: AppleDouble `._*` files and .DS_Store land in ROCKNIX's tree and, from there, in our copy of nand/sdmc."""

    def run_state(self, tree):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            src, data, u = t / "src", t / "data", t / "u"
            for rel in tree:
                p = src / "azahar" / rel; p.parent.mkdir(parents=True, exist_ok=True); p.write_text("x")
            fake = t / "bin"; fake.mkdir()
            for n in ("mount", "umount", "chown"): (fake / n).write_text("#!/bin/sh\nexit 0\n"); (fake / n).chmod(0o755)
            s = (ROOT / "devices/rgds/boot/eternalos-state.sh").read_text()
            s = s.replace("U=/home/kiosk/.local/share/azahar-emu", "U=%s" % u).replace("D=/data/azahar", "D=%s" % data).replace("SRC=/storage/.config/azahar", "SRC=%s" % (src / "azahar"))
            s = s.replace("/storage/games-internal/roms", "/nonexistent-roms").replace("/etc/eternalos/clear-shader-flag.sh", "/nonexistent-clear.sh")
            (t / "run.sh").write_text(s)
            env = dict(os.environ, PATH=str(fake) + ":" + os.environ["PATH"])
            subprocess.run(["sh", str(t / "run.sh")], env=env, capture_output=True)   # the script ends on a test that is false here
            return sorted(str(p.relative_to(data)) for p in data.rglob("*") if p.is_file()), [str(p.relative_to(src / "azahar")) for p in (src / "azahar").rglob("*") if p.is_file()]

    def test_copy_has_no_appledouble_or_ds_store_and_keeps_real_files(self):
        got, rocknix = self.run_state(["nand/dbs/ticket.db", "nand/dbs/._ticket.db", "sdmc/Nintendo 3DS/a/._b", "sdmc/Nintendo 3DS/a/b", "sdmc/.DS_Store", "sdmc/keep._x"])
        self.assertEqual(got, ["nand/dbs/ticket.db", "sdmc/Nintendo 3DS/a/b", "sdmc/keep._x"])
        self.assertIn("nand/dbs/._ticket.db", rocknix)   # ROCKNIX's own tree is never touched

    def test_empty_source_copies_nothing_and_deletes_nothing(self):
        got, _ = self.run_state([])
        self.assertEqual(got, [])

    def test_image_and_mac_staging_exclude_them(self):
        self.assertIn("--exclude '._*' --exclude .DS_Store", (ROOT / "image/build-system.sh").read_text())
        m = (ROOT / "host/mac/build.sh").read_text()
        self.assertIn("export COPYFILE_DISABLE=1", m); self.assertIn('-name "._*" -type f -delete', m)

    def test_provision_and_card_tars_do_not_emit_appledouble(self):
        p = (ROOT / "devices/rgds/provision.sh").read_text()
        self.assertIn("COPYFILE_DISABLE=1", p)
        creates = [ln for ln in p.splitlines() if " -cf - " in ln]
        self.assertTrue(creates)
        for ln in creates: self.assertIn("--exclude='._*'", ln)


if __name__ == "__main__":
    unittest.main()
