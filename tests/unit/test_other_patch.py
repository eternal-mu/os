"""other/patches/0006 (EternalOS control and heartbeat): shape of the patch, and the pure control header built and run on the host. The full tree
applies strictly through tools/apply-patches.sh in other/build.sh (verified on the Deck, docs/spikes/other-other-menu.md)."""
import json, os, re, shutil, subprocess, sys, tempfile, time, unittest
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..", "..")
PATCH = os.path.join(ROOT, "other", "patches", "0006-eternalos-control-and-heartbeat.patch")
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
        self.assertEqual([n[:4] for n in names], ["0001", "0002", "0003", "0004", "0005", "0006"])


@unittest.skipUnless(CXX, "no C++ compiler on this host")
class Header(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.t = tempfile.mkdtemp(prefix="otherctl-")
        d = os.path.join(cls.t, "src"); os.makedirs(d)
        with open(PATCH) as f: hdr = files_of(f.read())["src/eternalos/ctl.h"]
        with open(os.path.join(d, "ctl.h"), "w") as f: f.write(hdr)
        cls.exe = os.path.join(cls.t, "ctl_test")
        r = subprocess.run([CXX, "-std=c++20", "-Wall", "-Wextra", "-Werror", "-I" + d, os.path.join(ROOT, "tests", "other", "ctl_test.cpp"), "-o", cls.exe],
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
        self.assertEqual((j["ok"], j["v"], j["pid"], j["title_id"], j["caps"]), (True, 1, 42, "0005001010040100", ["status", "ping", "quit"]))

    def test_python_reader_accepts_the_status_object(self):
        sys.path.insert(0, os.path.join(ROOT, "modes", "common"))
        import otherhome
        j = json.loads(subprocess.run([self.exe, "print"], capture_output=True, text=True).stdout)
        p = os.path.join(self.t, "other-status.json")
        with open(p, "w") as f: json.dump(dict(j, ts=int(time.time() * 1000)), f)
        self.assertEqual(otherhome.read_status(p, pids=lambda: [42])["title_id"], "0005001010040100")


if __name__ == "__main__":
    unittest.main()
