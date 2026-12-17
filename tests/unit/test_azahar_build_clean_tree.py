"""azahar/build.sh starts every run from the clean pinned tree (a stale or dirty $R/azahar-src once built a binary with only patch 0001 applied),
stops loudly on a patch that does not apply, and serialises builds on one tree with a lock. docker is a stub; SRC is a throwaway git repo."""
import os, shutil, subprocess, tempfile, unittest

REPO = os.path.realpath(os.path.join(os.path.dirname(__file__), "..", ".."))
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]


def run(cmd, cwd=None, env=None):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, env={**os.environ, **(env or {})})


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, "w").write(text)


class AzaharBuild(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory(); self.addCleanup(td.cleanup); self.td = td.name
        self.h = self.td + "/repo"; self.r = self.td + "/R"; self.src = self.r + "/azahar-src"; self.bin = self.td + "/bin"
        for f in ("azahar/build.sh", "azahar/image.sh", "azahar/container-build.sh", "tools/apply-patches.sh"):
            os.makedirs(os.path.dirname(os.path.join(self.h, f)), exist_ok=True); shutil.copy(os.path.join(REPO, f), os.path.join(self.h, f))
        os.makedirs(self.h + "/azahar/overlay"); os.makedirs(self.h + "/azahar/patches"); write(self.h + "/azahar/overlay/eternalos.txt", "overlay\n")
        os.makedirs(self.src); run(GIT + ["init", "-q"], self.src)
        write(self.src + "/a.txt", "one\n" + "x\n" * 9 + "three\n")
        run(GIT + ["add", "-A"], self.src); run(GIT + ["commit", "-qm", "pin"], self.src)
        self.pin = run(["git", "rev-parse", "HEAD"], self.src).stdout.strip()
        write(self.h + "/azahar/PIN", "repo=x\ncommit=%s\n" % self.pin)
        # docker stub: records its call and the tree it was given, and fakes the build output
        write(self.bin + "/docker", '#!/bin/bash\nfor a in "$@"; do case $a in *:/src) s=${a%%:/src};; *:/build) b=${a%%:/build};; esac; done\n'
              'cp "$s/a.txt" "$b/seen-a.txt"; ls "$s" > "$b/seen-ls.txt"; touch "$b/azahar.stripped"\n')
        os.chmod(self.bin + "/docker", 0o755)

    def patch(self, name, old, new):
        run(["sed", "-i", "s/%s/%s/" % (old, new), self.src + "/a.txt"]); run(["git", "add", "-A"], self.src)
        d = run(["git", "diff", "--cached", "--binary"], self.src).stdout
        run(["git", "reset", "-q", "--hard", self.pin], self.src); run(["git", "clean", "-qfd"], self.src)
        write(self.h + "/azahar/patches/" + name, d)

    def build(self, **env):
        return run(["bash", self.h + "/azahar/build.sh", "2"], env={"R": self.r, "IMGNAME": "img", "PATH": self.bin + ":" + os.environ["PATH"], **env})

    def seen(self, f): return open(self.r + "/azahar-build/" + f).read()

    def test_a_stale_dirty_tree_is_reset_and_the_whole_series_applied(self):
        self.patch("0001-a.patch", "one", "ONE"); self.patch("0002-b.patch", "three", "THREE")
        write(self.src + "/a.txt", "stale edit\n")   # a half-patched leftover of an older run
        write(self.src + "/untracked.txt", "junk\n")
        p = self.build()
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.seen("seen-a.txt"), "ONE\n" + "x\n" * 9 + "THREE\n")
        self.assertNotIn("untracked.txt", self.seen("seen-ls.txt"))
        self.assertIn("eternalos.txt", self.seen("seen-ls.txt"))            # the overlay is copied on top of the clean tree

    def test_a_patch_that_does_not_apply_stops_before_docker(self):
        self.patch("0001-a.patch", "one", "ONE")
        write(self.h + "/azahar/patches/0002-bad.patch", "diff --git a/a.txt b/a.txt\n--- a/a.txt\n+++ b/a.txt\n@@ -1 +1 @@\n-nope\n+yes\n")
        p = self.build()
        self.assertNotEqual(p.returncode, 0)
        self.assertFalse(os.path.exists(self.r + "/azahar-build/azahar.stripped"))

    def test_skip_patches_leaves_a_private_dev_tree_alone(self):
        self.patch("0001-a.patch", "one", "ONE")
        write(self.src + "/a.txt", "dev\ntree\n")
        p = self.build(SKIP_PATCHES="1")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.seen("seen-a.txt"), "dev\ntree\n")

    def test_the_tree_is_locked_while_it_is_reset_and_built(self):
        self.assertIn("azahar-src.lock", open(REPO + "/azahar/build.sh").read())
        self.patch("0001-a.patch", "one", "ONE")
        self.assertEqual(self.build().returncode, 0)
        self.assertTrue(os.path.exists(self.r + "/azahar-src.lock"))


if __name__ == "__main__":
    unittest.main()
