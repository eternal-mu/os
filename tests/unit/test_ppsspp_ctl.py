"""The PPSSPP control line (ppsspp/eternalos/ctl.h): its host test builds and passes, and the patch series is the shape the build expects.   python3 -m unittest tests.unit.test_ppsspp_ctl"""
import os, re, shutil, subprocess, tempfile, unittest

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))


class Ctl(unittest.TestCase):
    @unittest.skipUnless(shutil.which("g++") or shutil.which("c++"), "no C++ compiler")
    def test_host_test_passes(self):
        cxx = shutil.which("g++") or shutil.which("c++")
        with tempfile.TemporaryDirectory() as t:
            exe = os.path.join(t, "ctl_test")
            subprocess.run([cxx, "-std=c++17", "-Wall", "-Werror", "-I", os.path.join(ROOT, "ppsspp", "eternalos"), os.path.join(ROOT, "tests", "ppsspp", "ctl_test.cpp"), "-o", exe], check=True)
            r = subprocess.run([exe], capture_output=True, text=True)
            self.assertEqual((r.returncode, r.stdout.strip()), (0, "ok"), r.stdout)


    @unittest.skipUnless(shutil.which("g++") or shutil.which("c++"), "no C++ compiler")
    def test_tile_host_test_passes(self):
        cxx = shutil.which("g++") or shutil.which("c++")
        with tempfile.TemporaryDirectory() as t:
            exe = os.path.join(t, "tile_test")
            subprocess.run([cxx, "-std=c++17", "-Wall", "-Werror", "-I", os.path.join(ROOT, "ppsspp", "eternalos"), os.path.join(ROOT, "tests", "ppsspp", "tile_test.cpp"), "-o", exe], check=True)
            r = subprocess.run([exe], capture_output=True, text=True)
            self.assertEqual((r.returncode, r.stdout.strip()), (0, "ok"), r.stdout)


    @unittest.skipUnless(shutil.which("g++") or shutil.which("c++"), "no C++ compiler")
    def test_sleep_host_test_passes(self):
        cxx = shutil.which("g++") or shutil.which("c++")
        with tempfile.TemporaryDirectory() as t:
            exe = os.path.join(t, "sleep_test")
            subprocess.run([cxx, "-std=c++17", "-Wall", "-Werror", "-I", os.path.join(ROOT, "ppsspp", "eternalos"), os.path.join(ROOT, "tests", "ppsspp", "sleep_test.cpp"), "-o", exe], check=True)
            r = subprocess.run([exe], capture_output=True, text=True)
            self.assertEqual((r.returncode, r.stdout.strip()), (0, "ok"), r.stdout)


    @unittest.skipUnless(shutil.which("g++") or shutil.which("c++"), "no C++ compiler")
    def test_net_host_test_passes(self):
        cxx = shutil.which("g++") or shutil.which("c++")
        with tempfile.TemporaryDirectory() as t:
            exe = os.path.join(t, "net_test")
            subprocess.run([cxx, "-std=c++17", "-Wall", "-Werror", "-I", os.path.join(ROOT, "ppsspp", "eternalos"), os.path.join(ROOT, "tests", "ppsspp", "net_test.cpp"), "-o", exe], check=True)
            r = subprocess.run([exe], capture_output=True, text=True)
            self.assertEqual((r.returncode, r.stdout.strip()), (0, "ok"), r.stdout)

    @unittest.skipUnless(shutil.which("g++") or shutil.which("c++"), "no C++ compiler")
    def test_display_host_test_passes(self):
        cxx = shutil.which("g++") or shutil.which("c++")
        with tempfile.TemporaryDirectory() as t:
            exe = os.path.join(t, "display_test")
            subprocess.run([cxx, "-std=c++17", "-Wall", "-Werror", "-I", os.path.join(ROOT, "ppsspp", "eternalos"), os.path.join(ROOT, "tests", "ppsspp", "display_test.cpp"), "-o", exe], check=True)
            r = subprocess.run([exe], capture_output=True, text=True)
            self.assertEqual((r.returncode, r.stdout.strip()), (0, "ok"), r.stdout)


class Series(unittest.TestCase):
    def test_pin_is_a_full_commit_and_a_tag(self):
        pin = dict(l.strip().split("=", 1) for l in open(os.path.join(ROOT, "ppsspp", "PIN")) if "=" in l and not l.startswith("#"))
        self.assertRegex(pin["commit"], r"^[0-9a-f]{40}$"); self.assertRegex(pin["tag"], r"^v\d+\.\d+")
        self.assertTrue(pin["repo"].startswith("https://github.com/"))

    def test_patches_are_numbered_and_every_new_source_is_in_the_build_list(self):
        names = sorted(os.listdir(os.path.join(ROOT, "ppsspp", "patches")))
        self.assertTrue(names and all(re.fullmatch(r"\d{4}-[a-z0-9-]+\.patch", n) for n in names), names)
        body = "".join(open(os.path.join(ROOT, "ppsspp", "patches", n)).read() for n in names)
        for f in os.listdir(os.path.join(ROOT, "ppsspp", "eternalos")):
            self.assertIn("eternalos/" + f, body, f)     # a source file the patch does not add to UI/CMakeLists.txt would never be built

    def test_no_key_tooling_or_sony_files_in_the_series(self):
        for r, _, fs in os.walk(os.path.join(ROOT, "ppsspp")):
            for f in fs:
                self.assertNotRegex(f.lower(), r"\.(prx|pbp|bin|iso|cso)$", f)
        body = open(os.path.join(ROOT, "ppsspp", "build.sh")).read() + open(os.path.join(ROOT, "ppsspp", "container-build.sh")).read()
        self.assertNotRegex(body.lower(), r"psp.?(extract|decrypt)|pspdecrypt|kirk|\bidstorage\b")

    def test_the_build_script_pins_and_runs_patches_strictly(self):
        sh = open(os.path.join(ROOT, "ppsspp", "build.sh")).read()
        self.assertIn("apply-patches.sh", sh); self.assertIn("rev-parse HEAD", sh)
        self.assertNotIn("rm" + " -rf", sh)       # deletes go through guarded find -delete


if __name__ == "__main__":
    unittest.main()
