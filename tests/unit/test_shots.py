"""Only the showcase vocabulary and checked bytes may enter the release manifest."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import shots_privacy as privacy
from shots_vm import VM, Skip, tiles_match

import shots as runner


class Shots(unittest.TestCase):
    def setUp(self):
        self.catalog = runner.catalog()
        self.shot = self.catalog[0]
        self.name = privacy.filename(self.shot)
        self.row = {k: self.shot[k] for k in ("id", "surface", "home", "theme", "screens")}
        self.row.update(
            file=self.name,
            backend="vm",
            profile="showcase",
            privacy="offline",
            captured_at="2026-12-17T10:00:00+00:00",
            version="dev-abc",
            sha256="a" * 64,
        )

    def test_home_sets_and_stable_names(self):
        self.assertEqual(
            [s["home"] for s in self.catalog if s["surface"] == "home"], ["3ds", "dsi", "ds", "3ds-apps"]
        )
        self.assertEqual(self.name, "home-3ds@light.png")
        privacy.validate([self.row], self.catalog)

    def test_filters_intersect(self):
        args = SimpleNamespace(only="switch,home-ds", tag="docs")
        self.assertEqual([s["id"] for s in runner.selected(args, self.catalog)], ["home-ds"])
        args.only = "invented"
        with self.assertRaises(ValueError):
            runner.selected(args, self.catalog)

    def test_never_publish_ids_or_paths(self):
        # Reject *all* title IDs including new installs, without enumerating any library.
        for field in ("id", "file", "home", "version", "notes"):
            for value in ("00040000DEADBEEF", "00040000-deadbeef", "/storage/private", "../x", r"C:\Users\a"):
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    privacy.validate([{**self.row, field: value}], self.catalog)

    def test_actual_manifest_and_names_if_present(self):
        out = runner.OUT
        if (out / "manifest.json").exists():
            rows = json.loads((out / "manifest.json").read_text())
            privacy.validate(rows, self.catalog)
            self.assertEqual({p.name for p in out.iterdir()}, {"manifest.json"} | {r["file"] for r in rows})

    def test_ocr_disallows_personal_data(self):
        privacy.scan_text("EternalOS Settings", ["Example"])
        for text in (
            "Exa mple",
            "192.168.5.2",
            "mail@example.com",
            "AB123456789",
            "AA:bb:cc:dd:ee:ff",
            "00040000DEADBEEF",
            "/storage/user",
        ):
            with self.assertRaises(ValueError):
                privacy.scan_text(text, ["example"])

    def test_audit_fails_closed_on_changed_file_or_unexpected_name(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / self.name
            Image.new("RGB", (40, 40)).save(path)
            with self.assertRaises(ValueError):
                privacy.audit(path.parent, [self.row], self.catalog, [])
            self.row["sha256"] = privacy.digest(path)
            (path.parent / "00040000deadbeef.png").touch()
            with self.assertRaises(ValueError):
                privacy.audit(path.parent, [self.row], self.catalog, [])

    def test_ocr_status_requires_deny_list_and_engine(self):
        with patch.object(privacy.shutil, "which", return_value=None):
            self.assertEqual(privacy.inspect(Path("foo.png"), ["a"]), "no-ocr")
        with (
            tempfile.TemporaryDirectory() as d,
            patch.object(privacy.shutil, "which", return_value="tesseract"),
            patch.object(privacy, "ocr", return_value="EternalOS"),
        ):
            path = Path(d) / "ok.png"
            Image.new("RGB", (10, 10)).save(path)
            self.assertEqual(privacy.inspect(path, None), "offline")
            self.assertEqual(privacy.inspect(path, ["fixture"]), "passed")

    def test_composition(self):
        pair = Image.new("RGB", (400, 240), "red"), Image.new("RGB", (320, 240), "blue")
        for idx, name in enumerate(("top", "bottom")):
            self.assertIs(runner.compose(pair, name), pair[idx])
        im = runner.compose(pair, "both")
        self.assertEqual(im.size, (720, 240))
        self.assertEqual(im.getpixel((400, 0)), (0, 0, 255))
        self.assertGreater(runner.compose(pair, "device").height, 480)

    def test_home_row_requires_three_expected_icons(self):
        im = Image.new("RGB", (640, 480), "gray")
        row = [(0.24, 0.65, "settings"), (0.5, 0.65, "camera"), (0.77, 0.65, "sound")]
        for (x, y, _), color in zip(row, [(105, 61, 201), (254, 218, 143), (124, 194, 252)]):
            cx, cy = round(x * im.width), round(y * im.height)
            im.paste(color, (cx - 30, cy - 30, cx + 30, cy + 30))
        self.assertTrue(tiles_match(im, row))
        im.paste((223, 222, 222), (290, 282, 350, 342))
        self.assertFalse(tiles_match(im, row))
        im.paste((215, 206, 134), (290, 282, 350, 342))
        self.assertFalse(tiles_match(im, row))

    def test_dsi_firmware_only_neutralizes_copy(self):
        with patch.object(sys, "path", [str(ROOT / "modes/common"), *sys.path]):
            import guestcfg
            import showcase_profile

        fw = bytearray(b"X" * 0x20000)
        offset = len(fw) - 0x200
        fw[0x20:0x22] = (offset // 8).to_bytes(2, "little")
        fw[offset:] = guestcfg.fw_user_make("Original") * 2
        with tempfile.TemporaryDirectory() as d:
            source = Path(d) / "original"
            copy = Path(d) / "copy"
            source.write_bytes(fw)
            showcase_profile.firmware(source, copy, dsi=True)
            result = copy.read_bytes()
            self.assertEqual(source.read_bytes(), fw)
            self.assertEqual(result[offset - 0xA00 : offset], bytes(0xA00))
            self.assertEqual(guestcfg.fw_read(result)["nickname"], "EternalOS")

    def test_home_layout_failure_prevents_further_taps(self):
        vm = VM(Path("/tmp"))
        with (
            patch.object(vm, "panel", return_value=None),
            patch.object(vm, "arrange_home", side_effect=Skip("unknown grid")) as arrange,
            patch("shots_vm.ocr", return_value="EternalOS Settings Open"),
        ):
            for _ in range(2):
                with self.assertRaises(Skip):
                    vm.unwrap()
            arrange.assert_called_once()

    def test_dsi_only_taps_recognized_system_tiles_and_checks_profile(self):
        vm = VM(Path("/tmp"))
        labels = ["Warning – Health and Safety", "Game Card", "DSi Camera", "DSi Sound"]
        for nickname in ("EternalOS", "Other"):
            with (
                patch.object(vm, "panel", return_value=None),
                patch.object(vm, "tap") as tap,
                patch("shots_vm.ocr", side_effect=labels + [nickname, "DSi Sound"]),
            ):
                if nickname == "EternalOS":
                    self.assertEqual(vm.dsi_menu(), (None, None))
                else:
                    with self.assertRaises(Skip):
                        vm.dsi_menu()
                self.assertEqual(tap.call_count, 3)

    def test_nickname_check_is_separate_from_hardware_actions(self):
        rgds = runner.shots_rgds
        with patch.object(
            rgds.subprocess, "run", return_value=SimpleNamespace(returncode=0, stdout=b'"fixture"')
        ) as run:
            self.assertEqual(rgds.denylist(), ["fixture"])
        self.assertEqual(run.call_args.kwargs["input"], rgds.NICKNAME.encode())
        self.assertNotIn("write", rgds.NICKNAME)
        self.assertNotIn("sbclient", rgds.NICKNAME)
        self.assertIn("python3 -B -", run.call_args.args[0])

    def test_games_cart_launches_from_the_image_applet_folder(self):
        # SR-05: melonDS forwards a guest's sysbridge requests only for the carts in the image's applet folder
        # (melonds/eternalos/mailbox_gate.h). A cart started from any other path reads "Cannot reach the system".
        for system in ("ds", "dsi"):
            vm = VM(Path("/tmp"))
            vm.mode = None
            with patch.object(vm, "guest", return_value="yes") as guest, patch.object(vm, "bridge"), patch.object(vm, "wait"):
                vm.switch(system + " games", "dark")
            launch = [c.args[0] for c in guest.call_args_list if "eternalos-mode" in c.args[0]][-1]
            self.assertIn(f"--game /usr/share/eternalos/applets/eternalos-games-{system}.nds", launch)
            self.assertNotIn("/data/cart", launch)

    def test_dsi_needs_verified_image_before_switch(self):
        vm = VM(Path("/tmp"))
        with patch.object(vm, "guest", return_value="") as guest, self.assertRaises(Skip):
            vm.switch("dsi", "light")
        self.assertEqual(guest.call_count, 1)

    def test_use_grim_only_after_binds_and_profile_check(self):
        remote = runner.shots_rgds.REMOTE
        self.assertLess(remote.index("os.path.samefile"), remote.index('["grim"'))
        self.assertLess(remote.index('get("user.nickname")'), remote.index('["grim"'))
        compile(remote, "<kiosk>", "exec")

    def test_fallback_clip_preserves_length_and_sample_order(self):
        import io
        import struct

        from shots_rgds import timed_frames

        payload = bytearray()
        for t, color in ((0.25, "red"), (1.1, "blue")):
            out = io.BytesIO()
            Image.new("RGB", (8, 8), color).save(out, format="PNG")
            payload.extend(struct.pack("!dI", t, out.tell()) + out.getvalue())
        frames = list(timed_frames(payload, 4, 1))
        self.assertEqual([f.getpixel((1, 1)) for f in frames], [(255, 0, 0)] + [(0, 0, 255)] * 3)
        with self.assertRaises(ValueError):
            list(timed_frames(payload, 4, 2))
