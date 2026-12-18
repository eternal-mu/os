"""The Other home's emulator on the image and CI path: Other goes into an image only for an amd64 build for a device that lists `other-home` (never the RG DS,
never arm64), its runtime packages and licence ride with it, and its CI build is its own x86-64 workflow that the arm64 release does not call."""
import json, os, re, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
BUILD = os.path.join(ROOT, "image", "build-system.sh")
sys.path.insert(0, os.path.join(ROOT, "tools"))
import tomllib  # noqa: E402


def read(*p):
    with open(os.path.join(ROOT, *p), encoding="utf-8") as f:
        return f.read()


def other_dir_after_gate(arch, device):
    """OTHER_DIR after the image build's own gate lines, for `ARCH=<arch> IMAGE_DEVICE=<device>`."""
    lines = read("image", "build-system.sh").splitlines()
    pick = [l for l in lines if l.startswith(("MS=", "IMAGE_DEVICE=", "GATED=", "case \" $GATED"))]
    assert len(pick) == 4, pick
    with tempfile.TemporaryDirectory() as t:
        env = dict(os.environ, HERE=ROOT, T=t, ARCH=arch, IMAGE_DEVICE=device, PPSSPP_DIR="/x/ppsspp", OTHER_DIR="/x/other", DSPERATE_DIR="/x/dsp")
        r = subprocess.run(["bash", "-euc", "\n".join(pick) + '\necho "OTHER=${OTHER_DIR:-}"'], env=env, check=True, capture_output=True, text=True)
        return r.stdout.strip().splitlines()[-1]


class Image(unittest.TestCase):
    def test_other_is_installed_for_an_amd64_device_with_the_capability_only(self):
        self.assertEqual(other_dir_after_gate("amd64", "deck"), "OTHER=/x/other")
        self.assertEqual(other_dir_after_gate("amd64", "rgds"), "OTHER=")      # the RG DS is too slow for it
        self.assertEqual(other_dir_after_gate("arm64", "deck"), "OTHER=")      # the pinned Other is x86-64 only: never an x86 binary in an arm64 image
        self.assertEqual(other_dir_after_gate("arm64", "rgds"), "OTHER=")
        self.assertEqual(other_dir_after_gate("amd64", "nonexistent-device"), "OTHER=")

    def test_its_runtime_packages_reach_the_image_and_the_licence_check_and_stay_out_of_opt(self):
        src = read("image", "build-system.sh")
        self.assertEqual(len(re.findall(r'--packages "\$OTHER_DIR/runtime-packages\.txt"', src)), 1)       # the licence table covers them
        self.assertIn('cat "$OTHER_DIR/runtime-packages.txt"', src)                                         # the debootstrap package list
        self.assertIn('rm -f \\"\\$1/opt/other/runtime-packages.txt\\"', src)

    def test_the_component_has_a_licence_text_and_its_source_is_bundled(self):
        comp = {c["id"]: c for c in tomllib.loads(read("licences", "components.toml"))["component"]}
        self.assertEqual(comp["other"]["licence"], "MPL-2.0")
        for t in comp["other"]["texts"]:
            self.assertTrue(os.path.getsize(os.path.join(ROOT, "licences", "texts", t)) > 1000, t)
        mine = [s for s in tomllib.loads(read("licences", "source-pins.toml"))["source"] if s["component"] == "other"]
        self.assertEqual(sorted(s["kind"] for s in mine), ["git", "repo"])
        self.assertEqual(next(s for s in mine if s["kind"] == "git")["pinfile"], "other/PIN")


class Workflow(unittest.TestCase):
    def test_other_has_its_own_x86_64_workflow_the_arm64_release_does_not_call(self):
        wf = read("ci", "github", "other.yml")
        self.assertRegex(wf, r"runs-on: ubuntu-24\.04\n")
        self.assertNotIn("-arm", wf)
        self.assertIn("other/container-build.sh", wf)
        self.assertIn("name: other-x86_64", wf)
        self.assertNotIn("other.yml", read("ci", "github", "release.yml"))
        self.assertNotIn("other", read("ci", "github", "parts.yml").lower())
        self.assertIn("other.yml", re.search(r"^files=\(([^)]*)\)", read("ci", "github", "sync.sh"), re.M).group(1))

    def test_the_build_script_is_x86_only_and_writes_the_image_input_folder(self):
        sh = read("other", "container-build.sh")
        self.assertRegex(sh, r"x86_64\|amd64\) ;; \*\) echo .*exit 1")
        for want in ("dist/", "runtime-packages.txt", "other/build.sh", "other/install.sh"):
            self.assertIn(want, sh)
        self.assertEqual(subprocess.run(["bash", "-n", os.path.join(ROOT, "other", "container-build.sh")]).returncode, 0)

    @unittest.skipUnless(os.uname().machine == "x86_64", "the script refuses another host")
    def test_the_script_mounts_the_repo_read_only_and_the_work_dir(self):
        with tempfile.TemporaryDirectory() as t:
            fake = os.path.join(t, "ct"); log = os.path.join(t, "log")
            open(fake, "w").write('#!/bin/bash\necho "$@" >> "%s"\n[ "$1" = build ] && echo img\nexit 0\n' % log); os.chmod(fake, 0o755)
            r = subprocess.run([os.path.join(ROOT, "other", "container-build.sh"), "--jobs", "3"], env=dict(os.environ, CONTAINER=fake, OTHER_WORK=os.path.join(t, "w")),
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            lines = open(log).read().splitlines()
            self.assertTrue(lines[0].startswith("build -q -f "), lines[0])
            run = lines[1]
            self.assertIn("-v %s:/repo:ro" % ROOT, run); self.assertIn("%s:/work" % os.path.join(t, "w"), run)
            self.assertIn("OTHER_JOBS=3", run); self.assertIn("OTHER_BUILD_DIR=/work", run)
        r = subprocess.run([os.path.join(ROOT, "other", "container-build.sh"), "--bogus"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)


if __name__ == "__main__":
    unittest.main()
