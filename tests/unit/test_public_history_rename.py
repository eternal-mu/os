"""tools/public-repo-build.sh: old product / identifier names are rewritten in every blob, path and commit message of the
history (the table comes from tools/rename-ids.py), and the build refuses when any old name is left.
Each case builds a small fixture repo through both rewrite paths (git filter-repo, and the filter-branch fallback).
The old names are assembled from pieces so this file does not spell them."""
import os, re, shutil, subprocess, tempfile, unittest

REPO = os.path.realpath(os.path.join(os.path.dirname(__file__), "..", ".."))
BUILD = os.path.join(REPO, "tools", "public-repo-build.sh")
O1 = "Du" + "et" + "OS"
O2 = "du" + "et" + "os"
O3 = "ds" + "os"
O4 = "DS" + "OS"
OLD = re.compile(r"(?i)due" + "tos|ds" + "os|due" + "t")


def git(d, *a, env=None, inp=None):
    e = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="1+t@users.noreply.github.com",
             GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="1+t@users.noreply.github.com")
    e.update(env or {})
    return subprocess.run(["git", "-C", d, *a], check=True, capture_output=True, env=e, input=inp).stdout.decode("utf-8", "replace")


class Fixture:
    def __init__(self, test, no_filter_repo=False):
        self.t = tempfile.mkdtemp(prefix="phr-")
        test.addCleanup(shutil.rmtree, self.t, True)
        self.home = os.path.join(self.t, "home")
        sec = os.path.join(self.home, ".config", "eternalos-secrets")
        os.makedirs(sec)
        with open(os.path.join(sec, "history-replace.txt"), "w") as f:
            f.write("SYNTHETIC-DEVICE-SERIAL-416==>DEVICE-SERIAL\n/srv/eternalos-private==>/srv/public\n"
                    "zorblax bot==>Public Author\n1+zorblax-bot@users.noreply.github.com==>1+t@users.noreply.github.com\n")
        with open(os.path.join(sec, "history-drop-paths.txt"), "w") as f:
            f.write("dropdir\n")
        self.sec = sec
        with open(os.path.join(sec, "process-terms.txt"), "w") as f:   # synthetic: the real list is private
            f.write("# process terms\n\\bzorblax\n\\bquuxify\\b\n(?m)^Merge .*\\bgizmo/\n")
        with open(os.path.join(sec, "process-replace.txt"), "w") as f:
            f.write("zorblax decisions==>decisions\n")
        self.src = os.path.join(self.t, "src")
        git(self.t, "init", "-q", "-b", "main", self.src)
        self.origin = os.path.join(self.t, "origin.git")
        self.caller = os.path.join(self.t, "caller")
        self.env = dict(os.environ, HOME=self.home, TMPDIR=self.t)
        if no_filter_repo:
            bindir = os.path.join(self.t, "bin")
            os.mkdir(bindir)
            shim = os.path.join(bindir, "git")
            with open(shim, "w") as f:
                f.write('#!/usr/bin/env bash\n[[ ${1-} == filter-repo ]] && exit 1\nexec %s "$@"\n' % shutil.which("git"))
            os.chmod(shim, 0o755)
            self.env["PATH"] = bindir + os.pathsep + os.environ["PATH"]

    def commit(self, files, msg, remove=(), author=None):
        for p, c in files.items():
            full = os.path.join(self.src, p)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "wb") as f:
                f.write(c if isinstance(c, bytes) else c.encode())
        for p in remove:
            os.remove(os.path.join(self.src, p))
        git(self.src, "add", "-A")
        env = {}
        if author:
            env = {"GIT_AUTHOR_NAME": author[0], "GIT_AUTHOR_EMAIL": author[1], "GIT_COMMITTER_NAME": author[0], "GIT_COMMITTER_EMAIL": author[1]}
        git(self.src, "commit", "-q", "-m", msg, env=env)

    def build(self, **extra):
        if not os.path.isdir(self.origin):
            git(self.t, "clone", "-q", "--bare", self.src, self.origin)
            git(self.t, "init", "-q", self.caller)
            git(self.caller, "remote", "add", "origin", self.origin)
        out = os.path.join(self.t, "out.git")
        env = dict(self.env, **extra)
        p = subprocess.run(["bash", BUILD, out], cwd=self.caller, env=env, capture_output=True, text=True)
        return p, out


class Both(unittest.TestCase):
    """Every case runs once per rewrite path."""
    no_filter_repo = False

    def fx(self):
        return Fixture(self, self.no_filter_repo)

    def old_history(self):
        f = self.fx()
        f.commit({"docs/%s-notes.txt" % O1: "%s lives in /storage/%s\nWORK=%s_WORK\nSYNTHETIC-DEVICE-SERIAL-416\n" % (O1, O2, O4),
                  "keep.txt": "nothing here\n",
                  "dropdir/x.txt": "dropped\n"}, "%s: first" % O1)
        f.commit({"mid.txt": "/srv/%s-private\n" % O2}, "mid /srv/%s-private" % O2)
        f.commit({"src/%s_core.c" % O3: "int %s_init(void);\n" % O3, "keep.txt": "still nothing\n"}, "%s-mode follow up" % O2)
        f.commit({}, "remove the note", remove=["docs/%s-notes.txt" % O1])
        return f

    def test_old_name_in_blob_path_and_message_is_rewritten(self):
        f = self.old_history()
        p, out = f.build()
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(git(out, "rev-list", "--count", "main").strip(), "4")
        everything = git(out, "log", "--all", "-p", "--raw", "--format=%H%n%B")
        self.assertIsNone(OLD.search(everything), "an old name is still in history")
        first = git(out, "rev-list", "--max-parents=0", "main").strip()
        self.assertEqual(git(out, "show", "%s:docs/EternalOS-notes.txt" % first),
                         "EternalOS lives in /storage/eternalos\nWORK=ETERNALOS_WORK\nDEVICE-SERIAL\n")
        self.assertEqual(git(out, "log", "--format=%s", "main").splitlines(),
                         ["remove the note", "eternalos-mode follow up", "mid /srv/public", "EternalOS: first"])
        # a literal rule whose text only exists after the rename still applies (blob and message)
        self.assertEqual(git(out, "show", "main:mid.txt"), "/srv/public\n")
        self.assertEqual(git(out, "show", "main:src/eternalos_core.c"), "int eternalos_init(void);\n")
        self.assertIn("dropdir", git(f.src, "ls-tree", "-r", "--name-only", git(f.src, "rev-list", "--max-parents=0", "main").strip()))
        self.assertNotIn("dropdir", git(out, "ls-tree", "-r", "--name-only", first))

    def test_clean_history_is_unchanged(self):
        f = self.fx()
        f.commit({"a.txt": "hello\n", "sub/b.txt": "world\n"}, "first")
        f.commit({"a.txt": "hello again\n"}, "second")
        p, out = f.build()
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        for rev in git(f.src, "rev-list", "main").split():
            n = git(f.src, "rev-list", "--count", rev).strip()
            ours = git(out, "rev-list", "--reverse", "main").split()[int(n) - 1]
            self.assertEqual(git(out, "rev-parse", ours + "^{tree}"), git(f.src, "rev-parse", rev + "^{tree}"))
        self.assertEqual(git(out, "log", "--format=%s", "main"), git(f.src, "log", "--format=%s", "main"))

    def test_binary_blob_is_left_alone_and_listed(self):
        f = self.fx()
        blob = b"\x00\x01%s\x00\xff" % O1.encode()
        f.commit({"asset.bin": blob, "t.txt": "plain\n"}, "add a binary")
        p, out = f.build()
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(subprocess.run(["git", "-C", out, "show", "main:asset.bin"], capture_output=True).stdout, blob)
        self.assertRegex(p.stdout, r"(?m)^Binary with old name: asset\.bin$")

    def test_refuses_when_the_rename_leaves_an_old_name(self):
        f = self.old_history()
        noop = os.path.join(f.t, "noop-rename.py")
        with open(noop, "w") as w:
            w.write("import re\nOLD = re.compile(r'(?i)due' + 'tos|ds' + 'os')\n"
                    "def rename_text(s): return s\n"
                    "def rename_name(p): return p\n"
                    "def is_binary(d): return b'\\0' in d\n")
        p, out = f.build(ETERNALOS_RENAME_IDS=noop)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("old name", p.stderr)
        self.assertFalse(os.path.exists(out))

    def test_refuses_without_the_rename_table(self):
        f = self.old_history()
        p, out = f.build(ETERNALOS_RENAME_IDS=os.path.join(f.t, "missing.py"))
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("rename table", p.stderr)
        self.assertFalse(os.path.exists(out))


class BothFilterRepo(Both):
    pass


class BothFallback(Both):
    no_filter_repo = True


del Both


if __name__ == "__main__":
    unittest.main()
