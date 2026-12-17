"""other/patches/0008 (the HOME overlay and suspend for the Other home on Other): the shape of the patch, the pure overlay model built and run on the host
(tests/other/overlay_test.cpp), and that its look and strings are the ones the other overlays use. The full tree applies strictly through tools/apply-patches.sh
in other/build.sh (verified on the Deck, docs/spikes/other-other-menu.md)."""
import os, re, shutil, subprocess, sys, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..", "..")
sys.path.insert(0, HERE)
from test_other_patch import PATCH, PATCH7, PATCH8, files_of, patched_files  # noqa: E402
CXX = os.environ.get("CXX") or shutil.which("c++") or shutil.which("g++")
STYLE = os.path.join(ROOT, "azahar", "overlay", "src", "core", "eternalos", "overlay_style.h")
PSP_CTL = os.path.join(ROOT, "ppsspp", "eternalos", "ctl.h")


def read(p):
    with open(p) as f: return f.read()


class Shape(unittest.TestCase):
    def setUp(self):
        self.text = read(PATCH8)
        self.files = files_of(self.text)

    def test_files(self):
        self.assertEqual(set(self.files), {
            "src/eternalos/overlay.h", "src/eternalos/ctl.h", "src/eternalos/eternalos.cpp", "src/eternalos/eternalos.h", "src/eternalos/CMakeLists.txt",
            "src/gui/wxgui/EternalOsOverlay.cpp", "src/gui/wxgui/EternalOsOverlay.h", "src/gui/wxgui/CMakeLists.txt", "src/gui/wxgui/MainWindow.cpp", "src/gui/wxgui/MainWindow.h",
            "src/Cafe/OS/libs/coreinit/coreinit_Thread.cpp", "src/Cafe/HW/Espresso/PPCTimer.cpp", "src/Cafe/HW/Espresso/PPCState.h"})

    def test_stays_out_of_the_launch_path(self):
        # guest launch, first-run prompt and saves are another slice's: no coreinit_Misc, no LaunchSettings, no FileLoad/PrepareForegroundTitle/OSLaunch edits
        for p in self.files: self.assertNotIn("coreinit_Misc", p); self.assertNotIn("LaunchSettings", p)
        added = "\n".join(l for l in self.text.splitlines() if l.startswith("+") and not l.startswith("+++"))
        for word in ("FileLoad(", "PrepareForegroundTitle", "OSLaunchTitle", "ShowLaunchError", "GetLoadFile", "usr/save"): self.assertNotIn(word, added)

    def test_suspend_hook_is_between_timeslices_and_never_under_the_scheduler_lock(self):
        c = self.files["src/Cafe/OS/libs/coreinit/coreinit_Thread.cpp"]
        self.assertIn("EternalOS::IsSuspended() && OSIsSchedulerActive()", c)    # a stopping emulation always gets out
        self.assertLess(self.text.index("IsSuspended() && OSIsSchedulerActive()"), self.text.index("__OSLockScheduler();", self.text.index("IsSuspended() && OSIsSchedulerActive()")))

    def test_the_guest_clock_stands_still_while_suspended(self):
        t = self.files["src/Cafe/HW/Espresso/PPCTimer.cpp"]
        self.assertIn("PPCTimer_setFrozen", t)
        self.assertRegex(t, r"if \(!frozen && s_timerFrozen\)\s*_rdtscLastMeasure = __rdtsc\(\)")

    def test_quit_and_close_release_the_cores(self):
        e = patched_files(PATCH, PATCH7, PATCH8)["src/eternalos/eternalos.cpp"]
        self.assertTrue(re.search(r"case CtlCmd::T::Quit:\s*suspended = false;", e))
        m = self.files["src/gui/wxgui/MainWindow.cpp"]
        self.assertEqual(m.count("EternalOS::SetSuspended(false); // parked cores could never finish the emulation"), 2)    # destructor and OnClose

    def test_a_suspended_guest_keeps_its_heartbeat(self):
        self.assertIn("!p.titleRunning || suspended ||", self.files["src/eternalos/eternalos.cpp"])

    def test_the_owner_thread_overlay_tick_does_no_io(self):
        body = patched_files(PATCH, PATCH7, PATCH8)["src/eternalos/eternalos.cpp"]
        tick = body[body.index("uint32_t OverlayTick(const PadKeys&"):body.index("void CtlLoop()")]
        stripped = re.sub(r"Post\(\[[^\n]*\n(?:.*\n)*?\s*\}\);", "", tick)   # the lambdas handed to the jobs thread may talk to sysbridge
        for io in ("::connect", "::write", "ofstream", "::bind", "SbRoundTrip", "sleep"): self.assertNotIn(io, stripped)
        self.assertIn("SbRoundTrip(ReturnRequest()", tick)
        self.assertIn("SbRoundTrip(SwitchRequest(mode)", tick)

    def test_close_game_goes_back_to_the_menu_in_this_process(self):
        m = self.files["src/gui/wxgui/MainWindow.cpp"]
        self.assertRegex(m, r"if \(w & EternalOS::kOvlCloseGame\)\s*TryReturnToMenu\(\);")
        # the Close row of a title never asks sysbridge to leave the home: that is only the menu's own Close
        e = self.files["src/eternalos/overlay.h"]
        self.assertIn('inMenu ? Row{Act::CloseHome, "Close"', e)

    def test_overlay_only_opens_while_a_title_runs(self):
        self.assertIn("want && !model.open && titleRunning", self.files["src/eternalos/eternalos.cpp"])


class Look(unittest.TestCase):
    """One overlay look: the colors and sizes of the model are the EternalOS style's, the words are the PSP overlay's."""
    def setUp(self):
        self.h = patched_files(PATCH, PATCH7, PATCH8)["src/eternalos/overlay.h"]
        self.style = read(STYLE)

    def test_dark_palette_is_the_shared_one(self):
        d = re.search(r"static const Palette d\{(.*?)\};", self.style, re.S).group(1)
        hexes = [int(x, 16) for x in re.findall(r"Rgb\(0x([0-9A-Fa-f]{6})", d)]
        # shade bg surface surface2 surface3 | line ink inkSoft inkDim | icon accentInk violet onViolet | ...
        shade, bg, surface, surface2, surface3, _line, ink, soft, dim, icon, _accent, violet, on_violet = hexes[:13]
        mine = {k: int(v, 16) for k, v in re.findall(r"\bk(\w+) = 0x([0-9A-Fa-f]{6})", self.h)}
        self.assertEqual((mine["Shade"], mine["Bg"], mine["Surface"], mine["Surface2"], mine["Surface3"]), (shade, bg, surface, surface2, surface3))
        self.assertEqual((mine["Ink"], mine["InkSoft"], mine["InkDim"], mine["Icon"], mine["Violet"], mine["OnViolet"]), (ink, soft, dim, icon, violet, on_violet))
        self.assertEqual(int(re.search(r"kShadeAlpha = (\d+)", self.h).group(1)), int(re.search(r"Rgb\(0x0C0C12, (\d+)\)", d).group(1)))

    def test_sizes_are_the_3ds_style_s_design_pixels(self):
        v = [int(x) for x in re.search(r"Style3ds\(\).*?static const Style s\{.*?\n(.*?)\};", self.style, re.S).group(1).replace('"', " ").replace(",", " ").split() if x.isdigit()]
        # topW topH botW botH | cardL cardR cardT cardB cardRadius | titleSize bodySize hintSize hintH hintBottom | sheetInset sheetRadius dotSize dotsY | rowX rowW rowsY | primaryH primaryRadius primaryGap
        self.assertEqual(v[2:4], [320, 240])
        sheet_inset, sheet_radius = v[14], v[15]
        row_x, row_w = v[18], v[19]
        primary_h, primary_radius, primary_gap = v[21], v[22], v[23]
        for name, want in (("kDesignW", 320), ("kDesignH", 240), ("kSheetInset", sheet_inset), ("kSheetRadius", sheet_radius), ("kRowX", row_x), ("kRowW", row_w),
                           ("kRowH", primary_h), ("kRowRadius", primary_radius), ("kRowGap", primary_gap)):
            self.assertEqual(int(re.search(name + r" = (\d+)", self.h).group(1)), want, name)

    def test_strings_are_the_psp_overlays(self):
        psp = read(PSP_CTL)
        for name in ("kSwitchConfirmBody", "kMissingHomeHelp"):
            self.assertEqual(re.search(name + r' = "([^"]*)"', self.h).group(1), re.search(name + r' = "([^"]*)"', psp).group(1))
        self.assertIn('return "Switch to " + label + "?";', self.h); self.assertIn('return "Switch to " + label + "?";', psp)
        self.assertEqual(re.search(r"kSwitchTimeoutMs = (\d+)", self.h).group(1), re.search(r"kSwitchTimeoutMs = (\d+)", psp).group(1))
        for line in ('{"id":1,"cmd":"mode.switch","mode":"', '{"id":1,"cmd":"mode.return"}'): self.assertIn(line, self.h); self.assertIn(line, psp)


@unittest.skipUnless(CXX, "no C++ compiler on this host")
class Model(unittest.TestCase):
    def test_overlay_model_on_the_host(self):
        t = tempfile.mkdtemp(prefix="otherovl-")
        try:
            d = os.path.join(t, "src"); os.makedirs(d)
            with open(os.path.join(d, "overlay.h"), "w") as f: f.write(patched_files(PATCH, PATCH7, PATCH8)["src/eternalos/overlay.h"])
            exe = os.path.join(t, "overlay_test")
            r = subprocess.run([CXX, "-std=c++20", "-Wall", "-Wextra", "-Werror", "-I" + d, os.path.join(ROOT, "tests", "other", "overlay_test.cpp"), "-o", exe], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            r = subprocess.run([exe], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn('"fails":0', r.stdout)
        finally:
            shutil.rmtree(t, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
