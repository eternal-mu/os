"""tools/apply-patches.sh: the patch step of the Azahar and melonDS builds starts from a clean checkout of the pinned commit and stops
with an error when any patch does not apply (a half-patched tree once compiled into a binary that crashed on the RG DS), and the
checked-in patch series applies in order."""
import os, re, subprocess, tempfile, unittest

REPO = os.path.realpath(os.path.join(os.path.dirname(__file__), "..", ".."))
TOOL = os.path.join(REPO, "tools", "apply-patches.sh")
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]


def run(cmd, cwd=None, **kw):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, **kw)


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, "w").write(text)


class Scratch(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(); self.addCleanup(self.td.cleanup)
        self.src = os.path.join(self.td.name, "src"); self.pd = os.path.join(self.td.name, "patches")
        os.makedirs(self.src); os.makedirs(self.pd)
        run(GIT + ["init", "-q"], self.src)
        write(self.src + "/a.txt", "one\ntwo\nthree\n")
        run(GIT + ["add", "-A"], self.src); run(GIT + ["commit", "-qm", "pin"], self.src)
        self.pin = run(["git", "rev-parse", "HEAD"], self.src).stdout.strip()

    def patch(self, name, edit):
        """Write a patch made by `edit(src_dir)` on a throwaway copy of the pinned tree (patches build on each other: edit sees earlier ones)."""
        edit(self.src)
        run(["git", "add", "-A"], self.src); d = run(["git", "diff", "--cached", "--binary"], self.src).stdout
        run(["git", "reset", "-q", "--hard", self.pin], self.src); run(["git", "clean", "-qfd"], self.src)
        open(os.path.join(self.pd, name), "w").write(d)

    def apply(self, *extra, env=None):
        return run(["bash", TOOL, self.src, self.pd, *extra], env={**os.environ, **(env or {})})


class ApplyPatches(Scratch):
    def test_applies_every_patch_in_order(self):
        self.patch("0001-x.patch", lambda s: write(s + "/a.txt", "ONE\ntwo\nthree\n"))
        r = self.apply(self.pin)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(open(self.src + "/a.txt").read(), "ONE\ntwo\nthree\n")

    def test_a_dirty_tree_starts_clean(self):
        self.patch("0001-x.patch", lambda s: write(s + "/a.txt", "ONE\ntwo\nthree\n"))
        self.assertEqual(self.apply(self.pin).returncode, 0)
        # a second run on the already patched tree, plus stray edits and files
        write(self.src + "/a.txt", "junk\n"); write(self.src + "/stray.txt", "x")
        r = self.apply(self.pin)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(open(self.src + "/a.txt").read(), "ONE\ntwo\nthree\n")
        self.assertFalse(os.path.exists(self.src + "/stray.txt"))

    def test_a_patch_that_does_not_apply_stops_the_build(self):
        self.patch("0001-x.patch", lambda s: write(s + "/a.txt", "ONE\ntwo\nthree\n"))
        self.patch("0002-y.patch", lambda s: write(s + "/a.txt", "one\nTWO\nthree\n"))   # made against the pinned tree: collides with 0001
        r = self.apply(self.pin)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("0002-y.patch", r.stderr)
        self.assertIn("does not apply", r.stderr)

    def test_a_later_patch_is_not_applied_after_a_failure(self):
        self.patch("0001-x.patch", lambda s: write(s + "/a.txt", "ONE\ntwo\nthree\n"))
        self.patch("0002-y.patch", lambda s: write(s + "/a.txt", "one\nTWO\nthree\n"))
        self.patch("0003-z.patch", lambda s: write(s + "/b.txt", "b\n"))
        self.assertNotEqual(self.apply(self.pin).returncode, 0)
        self.assertFalse(os.path.exists(self.src + "/b.txt"))

    def test_a_moved_head_is_put_back_on_the_pin(self):
        write(self.src + "/a.txt", "other\n"); run(GIT + ["commit", "-qam", "moved on"], self.src)
        r = self.apply(self.pin)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(open(self.src + "/a.txt").read(), "one\ntwo\nthree\n")

    def test_a_pin_the_checkout_lacks_is_refused(self):
        r = self.apply("0" * 40)
        self.assertNotEqual(r.returncode, 0); self.assertIn("pinned", r.stderr)

    def test_a_missing_patch_dir_or_source_is_an_error_not_a_pass(self):
        r = run(["bash", TOOL, os.path.join(self.td.name, "nope"), self.pd, self.pin]); self.assertNotEqual(r.returncode, 0)
        r = run(["bash", TOOL, self.src, os.path.join(self.td.name, "nope"), self.pin]); self.assertNotEqual(r.returncode, 0)

    def test_keep_mode_leaves_a_dev_tree_alone_but_is_still_strict(self):
        """azahar/build.sh builds a private tree a patch is being developed in: no reset there, patches already in count as applied."""
        self.patch("0001-x.patch", lambda s: write(s + "/a.txt", "ONE\ntwo\nthree\n"))
        self.assertEqual(self.apply(self.pin).returncode, 0)
        write(self.src + "/dev.txt", "my work\n")
        r = self.apply(self.pin, env={"APPLY_PATCHES_RESET": "0"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(open(self.src + "/dev.txt").read(), "my work\n")
        self.assertIn("already applied", r.stdout)
        write(self.pd + "/0002-y.patch", "diff --git a/a.txt b/a.txt\n--- a/a.txt\n+++ b/a.txt\n@@ -1,3 +1,3 @@\n one\n-two\n+TWO\n three\n")
        r = self.apply(self.pin, env={"APPLY_PATCHES_RESET": "0"})
        self.assertNotEqual(r.returncode, 0); self.assertIn("0002-y.patch", r.stderr)
        self.assertEqual(open(self.src + "/dev.txt").read(), "my work\n")

    def test_before_hook_runs_after_the_clean(self):
        write(self.src + "/keep.txt", "x")   # untracked: the clean removes it, the hook puts its own file back
        r = self.apply(self.pin, env={"APPLY_PATCHES_BEFORE": "echo hooked > hook.txt"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(os.path.exists(self.src + "/hook.txt")); self.assertFalse(os.path.exists(self.src + "/keep.txt"))


def series(dirname):
    d = os.path.join(REPO, dirname, "patches")
    return d, sorted(f for f in os.listdir(d) if f.endswith(".patch"))


class CheckedInSeries(unittest.TestCase):
    """The patches build on each other (0003 edits a file 0001 creates). A later patch regenerated against a stale earlier one only fails
    on a fresh tree, so replay every patch's hunks on files that patches create, in order, in an empty repo."""

    def replay(self, dirname):
        d, names = series(dirname)
        created = set()
        for n in names:
            with open(os.path.join(d, n)) as f:
                created |= set(re.findall(r"^diff --git a/(\S+) b/\S+\nnew file mode", f.read(), re.M))
        if not created: return
        with tempfile.TemporaryDirectory() as td:
            run(GIT + ["init", "-q"], td)
            for n in names:
                p = os.path.join(d, n)
                args = ["git", "apply"] + ["--include=" + c for c in sorted(created)] + [p]
                r = run(args, td)
                self.assertEqual(r.returncode, 0, "%s/%s does not apply on the files the earlier patches create:\n%s" % (dirname, n, r.stderr))

    def test_azahar_patches_apply_in_order(self): self.replay("azahar")
    def test_melonds_patches_apply_in_order(self): self.replay("melonds")

    def test_builds_use_the_strict_helper(self):
        for f in ("host/mac/azahar-build.sh", "melonds/container-build.sh", "azahar/build.sh"):
            s = open(os.path.join(REPO, f)).read()
            self.assertIn("apply-patches.sh", s, f)
            self.assertNotRegex(s, r"git -C \S+ apply\b(?! --reverse)", f)   # no hand-rolled, error-swallowing apply loop


if __name__ == "__main__":
    unittest.main()
