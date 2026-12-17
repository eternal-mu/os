"""tools/launch/go-public.sh: step order, refusal on red, the publish gate, and that the signing key path never reaches the output.
A fake `gh`, `git`-free build/check stubs and a fake curl on PATH-style overrides; nothing touches the network or GitHub."""
import os, re, stat, subprocess, tempfile, unittest

REPO = os.path.realpath(os.path.join(os.path.dirname(__file__), "..", ".."))
SCRIPT = os.path.join(REPO, "tools", "launch", "go-public.sh")
WANT = "https://github.com/eternal-mu/os/releases/download/ch-beta/manifest.json"


def exe(path, body):
    with open(path, "w") as f:
        f.write("#!/bin/bash\n" + body)
    os.chmod(path, 0o755)


class GoPublicTest(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp(prefix="gp-")
        self.addCleanup(subprocess.run, ["rm", "-rf", self.t])
        t = self.t
        self.log = os.path.join(t, "gh.log")
        self.timeline = os.path.join(t, "timeline.log")
        exe(os.path.join(t, "gh"), 'echo "gh $*" >> "%s"\necho "gh $*" >> "%s"\n[ "$1 $2" = "repo view" ] && exit 1\n'
            '[ "$1" = api ] && [ "$2" = users/likeich ] && echo 42\nexit 0\n' % (self.log, self.timeline))
        exe(os.path.join(t, "build"), 'mkdir -p "$1"; cd "$1" && git init -q --bare\n')
        self.gitlog = os.path.join(t, "git.log")
        exe(os.path.join(t, "git"), 'echo "git $*" >> "%s"\necho "git $*" >> "%s"\nexit 0\n' % (self.gitlog, self.timeline))
        exe(os.path.join(t, "sync"), "exit 0\n")
        exe(os.path.join(t, "check"), "exit ${CHECK_RC:-0}\n")
        exe(os.path.join(t, "curl"), 'echo -n "${CURL_OUT:-302 %s}"\n' % WANT)
        os.makedirs(os.path.join(t, "sec"))
        self.key = os.path.join(t, "sec", "ota-signing-key")
        with open(self.key, "w") as f:
            f.write("SEEDSEEDSEED\n")

    def run_gp(self, *args, **env):
        e = dict(os.environ, GP_OUT=os.path.join(self.t, "out.git"), GP_SECRETS=os.path.join(self.t, "sec"),
                 GP_GH=os.path.join(self.t, "gh"), GP_GIT=os.path.join(self.t, "git"), GP_SYNC=os.path.join(self.t, "sync"), GP_CURL=os.path.join(self.t, "curl"), GP_BUILD=os.path.join(self.t, "build"),
                 GP_CHECK=os.path.join(self.t, "check"), TMPDIR=self.t)
        e.update(env)
        p = subprocess.run(["bash", SCRIPT, *(args if any(a in ("--stage", "--publish") for a in args) else ("--stage", *args))], capture_output=True, text=True, env=e)
        return p, p.stdout + p.stderr

    @staticmethod
    def slurp(path):
        if not os.path.exists(path):
            return ""
        with open(path) as f:
            return f.read()

    def ghlog(self):
        return self.slurp(self.log)

    def test_dry_run_is_default_runs_no_gh_and_prints_steps_in_order(self):
        p, out = self.run_gp()
        self.assertEqual(p.returncode, 0, out)
        self.assertEqual(self.ghlog(), "")
        pos = [out.index("== step %d" % i) for i in range(1, 4)]
        self.assertEqual(pos, sorted(pos))
        self.assertIn("+ gh repo create eternal-mu/os --private", out)
        self.assertLess(out.index("repo create"), out.index("private-vulnerability-reporting"))
        self.assertLess(out.index("sync"), out.index("secret set"))

    def test_a_mode_is_required(self):
        p = subprocess.run(["bash", SCRIPT], capture_output=True, text=True)
        self.assertEqual(p.returncode, 2)

    def test_stage_never_flips_public_and_publish_does(self):
        for args in ((), ("--run",)):
            self.assertNotIn("visibility", self.run_gp("--stage", *args)[1] + self.ghlog())
        os.remove(self.log)
        p, out = self.run_gp("--publish", "--run")
        self.assertEqual(p.returncode, 0, out)
        self.assertIn("--visibility public", self.ghlog())
        self.assertNotIn("repo create", self.ghlog())
        self.assertLess(out.index("re-scan"), out.index("flip"))
        self.assertLess(out.index("flip"), out.index("redirects"))

    def test_publish_refuses_when_the_pushed_history_scan_is_red(self):
        p, out = self.run_gp("--publish", "--run", CHECK_RC="1")
        self.assertEqual(p.returncode, 1)
        self.assertNotIn("visibility", self.ghlog())

    def test_tag_is_pushed_after_environment_and_secret(self):
        p, out = self.run_gp("--stage", "--run")
        self.assertEqual(p.returncode, 0, out)
        # one shared timeline: every fake appends to the same log
        tl = self.slurp(self.timeline).splitlines()
        env = next(i for i, l in enumerate(tl) if "environments/release" in l)
        sec = next(i for i, l in enumerate(tl) if "secret set OTA_SIGNING_KEY" in l)
        tag = next(i for i, l in enumerate(tl) if "push origin v0.1.0-beta.1" in l)
        self.assertLess(max(env, sec), tag)
        # the dry run prints them in the same order
        out = self.run_gp("--stage")[1]
        self.assertLess(out.index("secret set"), out.index("push origin v0.1.0-beta.1"))
        self.assertLess(out.index("environments/release"), out.index("push origin v0.1.0-beta.1"))

    def test_no_tag_when_the_key_is_missing(self):
        os.remove(self.key)
        self.run_gp("--stage", "--run")
        self.assertNotIn("v0.1.0-beta.1", self.slurp(self.gitlog))

    def test_key_path_and_contents_never_printed(self):
        for args in ((), ("--run",), ("--run", "--publish")):
            p, out = self.run_gp(*args)
            self.assertNotIn(self.key, out)
            self.assertNotIn("ota-signing-key", out)
            self.assertNotIn("SEEDSEED", out)
            self.assertNotIn("ota-signing-key", self.ghlog())

    def test_run_executes_in_order_and_sets_secret_from_file(self):
        p, out = self.run_gp("--run")
        self.assertEqual(p.returncode, 0, out)
        log = self.ghlog().splitlines()
        want = ["repo create", "repo edit", "private-vulnerability-reporting", "environments/release", "secret set OTA_SIGNING_KEY"]
        idx = [next(i for i, l in enumerate(log) if w in l) for w in want]
        self.assertEqual(idx, sorted(idx))
        self.assertFalse(any("visibility" in l for l in log))
        git = open(self.gitlog).read().splitlines()
        self.assertLess(next(i for i, l in enumerate(git) if "push git@github.com:eternal-mu/os.git refs/heads/main" in l),
                        next(i for i, l in enumerate(git) if "push origin v0.1.0-beta.1" in l))

    def test_red_scan_refuses_before_anything_is_created(self):
        p, out = self.run_gp("--run", CHECK_RC="1")
        self.assertEqual(p.returncode, 1)
        self.assertIn("refusing to continue", out)
        self.assertEqual(self.ghlog(), "")

    def test_missing_key_refuses_before_secret_set_and_in_dry_run_exits_red(self):
        os.remove(self.key)
        p, out = self.run_gp("--run")
        self.assertEqual(p.returncode, 1)
        self.assertNotIn("secret set", self.ghlog())
        self.assertEqual(self.run_gp()[0].returncode, 1)

    def test_wrong_redirect_is_red(self):
        p, out = self.run_gp("--publish", CURL_OUT="404 ")
        self.assertEqual(p.returncode, 1)
        self.assertIn("RED: expected 302", out)
        p, out = self.run_gp("--publish", "--run", CURL_OUT="404 ")
        self.assertEqual(p.returncode, 1)
        self.assertNotIn("== step 4", out)

    def test_step5_lists_the_status_checks(self):
        out = self.run_gp("--publish")[1]
        for path in ("/os/install/", "/os/docs/", "/os/privacy/", "/approve/", "/emu/", "/config.json"):
            self.assertIn(path, out)


if __name__ == "__main__":
    unittest.main()
