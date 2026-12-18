"""other/patches/0006 (EternalOS control and heartbeat): shape of the patch, and the pure control header built and run on the host. The full tree
applies strictly through tools/apply-patches.sh in other/build.sh (verified on the Deck, docs/spikes/other-other-menu.md)."""
import json, os, re, shutil, subprocess, sys, tempfile, time, unittest
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..", "..")
PATCH = os.path.join(ROOT, "other", "patches", "0006-eternalos-control-and-heartbeat.patch")
PATCH7 = os.path.join(ROOT, "other", "patches", "0007-eternalos-tile-refresh-and-serialized-close.patch")
PATCH8 = os.path.join(ROOT, "other", "patches", "0008-eternalos-home-overlay-and-suspend.patch")
PATCH9 = os.path.join(ROOT, "other", "patches", "0009-eternalos-pad-input-and-first-run.patch")
PATCH10 = os.path.join(ROOT, "other", "patches", "0010-eternalos-menu-no-account-prompt.patch")
CXX = os.environ.get("CXX") or shutil.which("c++") or shutil.which("g++")


def files_of(text):
    """{path: added text} for every file in the patch."""
    out, cur = {}, None
    for line in text.splitlines():
        m = re.match(r"\+\+\+ b/(.+)", line)
        if m: cur = m.group(1); out[cur] = []; continue
        if cur and line.startswith("+") and not line.startswith("+++"): out[cur].append(line[1:])
    return {k: "\n".join(v) + "\n" for k, v in out.items()}


class Shape(unittest.TestCase):
    def setUp(self):
        with open(PATCH) as f: self.text = f.read()
        self.files = files_of(self.text)

    def test_new_code_lives_in_src_eternalos(self):
        new = {p for p in self.files if p.startswith("src/eternalos/")}
        self.assertEqual(new, {"src/eternalos/CMakeLists.txt", "src/eternalos/ctl.h", "src/eternalos/eternalos.cpp", "src/eternalos/eternalos.h"})

    def test_only_the_wiring_files_are_touched_elsewhere(self):
        self.assertEqual({p for p in self.files if not p.startswith("src/eternalos/")},
                         {"src/CMakeLists.txt", "src/gui/wxgui/CMakeLists.txt", "src/gui/wxgui/MainWindow.cpp"})

    def test_off_unless_the_run_dir_is_set(self):
        self.assertRegex(self.files["src/eternalos/eternalos.cpp"], r'getenv\("ETERNALOS_RUN"\)')

    def test_the_owner_thread_does_no_io(self):
        # Impl::Tick (owner thread) only stores atomics and queues a job; sockets, files and sysbridge run on the helper threads
        body = self.files["src/eternalos/eternalos.cpp"]
        tick = body[body.index("void Tick(const Probe& p)"):body.index("Impl* g_impl")]
        queued = tick[tick.index("Post([this]"):tick.index("});", tick.index("Post([this]"))]
        outside = tick.replace(queued, "")
        for io in ("::connect", "::write", "ofstream", "::bind", "SbRoundTrip", "sleep"): self.assertNotIn(io, outside)

    def test_patches_are_numbered_in_order_with_no_gap(self):
        names = sorted(n for n in os.listdir(os.path.dirname(PATCH)) if n.endswith(".patch"))
        self.assertEqual([n[:4] for n in names], ["0001", "0002", "0003", "0004", "0005", "0006", "0007", "0008", "0009", "0010"])


def patched_files(*patches):
    """{path: text} of the files of other/patches/0006 (new files) with the later patches applied on top: `git apply` in a scratch directory, only the files
    named src/eternalos/*. A later patch that does not apply on the earlier ones fails the test."""
    t = tempfile.mkdtemp(prefix="otherpatch-")
    with open(patches[0]) as f: base = files_of(f.read())
    for p, body in base.items():
        if p.startswith("src/eternalos/"):
            os.makedirs(os.path.dirname(os.path.join(t, p)), exist_ok=True)
            with open(os.path.join(t, p), "w") as f: f.write(body)
    for later in patches[1:]:
        r = subprocess.run(["git", "apply", "--include=src/eternalos/*", later], cwd=t, capture_output=True, text=True)
        assert r.returncode == 0, "%s does not apply on 0006: %s" % (os.path.basename(later), r.stderr)
    out = {}
    for dp, _, fs in os.walk(t):
        for n in fs:
            full = os.path.join(dp, n)
            with open(full) as f: out[os.path.relpath(full, t)] = f.read()
            os.unlink(full)
    for dp, ds, _ in sorted(os.walk(t), reverse=True): os.rmdir(dp)
    return out


class Patch7(unittest.TestCase):
    """other/patches/0007: `refresh` on the control line, the status fields, one title switch at a time, a launch or menu failure that propagates."""
    def setUp(self):
        with open(PATCH7) as f: self.text = f.read()
        self.files = files_of(self.text)

    def test_touches_only_the_eternalos_code_and_the_four_seams(self):
        self.assertEqual(set(self.files), {"src/eternalos/ctl.h", "src/eternalos/eternalos.cpp", "src/eternalos/eternalos.h", "src/Cafe/CMakeLists.txt",
                                           "src/Cafe/OS/libs/coreinit/coreinit_Misc.cpp", "src/gui/wxgui/MainWindow.cpp", "src/gui/wxgui/MainWindow.h"})

    def test_the_guest_launch_checks_its_prepare_result_and_takes_the_gate(self):
        c = self.files["src/Cafe/OS/libs/coreinit/coreinit_Misc.cpp"]
        self.assertIn("EternalOS::", c)
        self.assertRegex(c, r"PREPARE_STATUS_CODE\S* \w+ = CafeSystem::PrepareForegroundTitle|const auto \w+ = CafeSystem::PrepareForegroundTitle")
        self.assertIn("SwitchGate::Guard", c)

    def test_the_menu_return_takes_the_same_gate_and_has_no_dialog_under_eternalos(self):
        m = self.files["src/gui/wxgui/MainWindow.cpp"]
        self.assertIn("SwitchGate::Guard", m)
        self.assertIn("EternalOS::Fail", m)
        self.assertIn("EternalOS::Active()", m)         # the message boxes of a failed launch are for the desktop: a kiosk has no one to press OK

    def test_the_owner_thread_still_does_no_io(self):
        body = patched_files(PATCH, PATCH7, PATCH8, PATCH9, PATCH10)["src/eternalos/eternalos.cpp"]
        tick = body[body.index("uint32_t Tick(const Probe& p)") if "uint32_t Tick(const Probe& p)" in body else body.index("void Tick(const Probe& p)"):body.index("Impl* g_impl")]
        queued = tick[tick.index("Post([this]"):tick.index("});", tick.index("Post([this]"))]
        for io in ("::connect", "::write", "ofstream", "::bind", "SbRoundTrip", "sleep"): self.assertNotIn(io, tick.replace(queued, ""))


class Patch10(unittest.TestCase):
    """other/patches/0010: the Other Menu's launch counter is set to "already asked" before the menu boots under the home (no Nintendo Network ID prompt)."""
    def setUp(self):
        with open(PATCH10) as f: self.files = files_of(f.read())

    def test_touches_only_the_eternalos_code_and_the_menu_prepare(self):
        self.assertEqual(set(self.files), {"src/eternalos/ctl.h", "src/eternalos/eternalos.cpp", "src/eternalos/eternalos.h", "src/Cafe/CafeSystem.cpp"})

    def test_only_the_menu_this_run_was_started_on_is_seeded_and_only_with_the_control_line_on(self):
        c = self.files["src/Cafe/CafeSystem.cpp"]
        self.assertIn("LaunchSettings::GetReturnMenuTitleId() == titleId", c)
        self.assertIn("EternalOS::SeedMenuState(", c)
        e = self.files["src/eternalos/eternalos.cpp"]
        self.assertRegex(e, r"void SeedMenuState\([^)]*\)\n\{\n\tif \(g_impl\)")

    def test_the_launch_path_and_the_first_run_code_are_not_touched(self):
        for p in self.files:
            for name in ("coreinit_Misc", "erreula", "LaunchSettings", "vpad"): self.assertNotIn(name, p)


@unittest.skipUnless(CXX, "no C++ compiler on this host")
class Header(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.t = tempfile.mkdtemp(prefix="otherctl-")
        d = os.path.join(cls.t, "src"); os.makedirs(d)
        for name, body in patched_files(PATCH, PATCH7, PATCH8, PATCH9, PATCH10).items():
            if name.endswith(".h") and name.startswith("src/eternalos/"):
                with open(os.path.join(d, os.path.basename(name)), "w") as f: f.write(body)
        cls.exe = os.path.join(cls.t, "ctl_test")
        r = subprocess.run([CXX, "-std=c++20", "-pthread", "-Wall", "-Wextra", "-Werror", "-I" + d, os.path.join(ROOT, "tests", "other", "ctl_test.cpp"), "-o", cls.exe],
                           capture_output=True, text=True)
        assert r.returncode == 0, r.stderr

    @classmethod
    def tearDownClass(cls):
        for r, ds, fs in os.walk(cls.t, topdown=False):
            for n in fs: os.unlink(os.path.join(r, n))
            for n in ds: os.rmdir(os.path.join(r, n))
        os.rmdir(cls.t)

    def test_parser_and_status_object(self):
        r = subprocess.run([self.exe, "print"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        j = json.loads(r.stdout)
        self.assertEqual((j["ok"], j["v"], j["pid"], j["title_id"], j["caps"]), (True, 1, 42, "0005001010040100", ["status", "ping", "quit", "refresh", "overlay", "key", "press", "tap"]))
        self.assertEqual((j["in_menu"], j["refreshes"], j["last_error"]), (False, 0, ""))

    def test_python_reader_accepts_the_status_object(self):
        sys.path.insert(0, os.path.join(ROOT, "modes", "common"))
        import otherhome
        j = json.loads(subprocess.run([self.exe, "print"], capture_output=True, text=True).stdout)
        p = os.path.join(self.t, "other-status.json")
        with open(p, "w") as f: json.dump(dict(j, ts=int(time.time() * 1000)), f)
        self.assertEqual(otherhome.read_status(p, pids=lambda: [42])["title_id"], "0005001010040100")


if __name__ == "__main__":
    unittest.main()
