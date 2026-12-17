"""ci/github workflows: drift checks between the workflow files and tools/rc-build.sh (a build step nobody runs would ship an image without its part)."""
import glob, os, re, unittest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
GH = os.path.join(REPO, "ci", "github")


def read(*p):
    with open(os.path.join(REPO, *p)) as f:
        return f.read()


def rc_steps():
    return re.search(r'^STEPS_ALL="([^"]+)"', read("tools", "rc-build.sh"), re.M).group(1).split()


class WorkflowDrift(unittest.TestCase):
    def test_every_build_step_runs_in_exactly_one_job(self):
        parts = re.findall(r'steps: "([^"]+)"', read("ci", "github", "parts.yml"))
        image = re.search(r'--steps "([^"]+)"', read("ci", "github", "release.yml")).group(1).split()
        ran = [s for p in parts for s in p.split()] + image
        for step in rc_steps():
            if step == "clean":
                continue    # the part jobs start on an empty work dir; `clean` would wipe the restored parts in the image job
            self.assertEqual(ran.count(step), 1, f"rc-build step '{step}' must run in exactly one CI job (ran {ran.count(step)}x)")
        self.assertEqual(set(ran) - set(rc_steps()), set(), "a CI job names a step rc-build does not have")

    def test_each_part_packs_the_directories_its_steps_make(self):
        dirs = {"azahar": "azahar-out", "melonds": "melonds-out", "retroarch": "retroarch/out", "mupen64plus": "mupen64plus/out", "ctrapp": "app", "ndsapps": "applets",
                "forwarder": "fwd", "firstboot": "firstboot", "ewdb": "ewdb", "twilight": "twilight"}
        packed = " ".join(re.findall(r'dirs: "([^"]+)"', read("ci", "github", "parts.yml"))).split()
        self.assertEqual(sorted(packed), sorted(dirs.values()))
        rb = read("tools", "rc-build.sh")   # the release image check in rc-build names the same outputs
        for d in packed:
            self.assertIn(d.split("/")[0], rb)

    def test_the_image_job_unpacks_every_part_the_parts_job_uploads(self):
        names = [m.group(1) for m in re.finditer(r'part: (\w+),', read("ci", "github", "parts.yml"))]
        loop = re.search(r'for p in ([a-z ]+); do\n\s+\[ -f "\$RUNNER_TEMP/parts/part-', read("ci", "github", "release.yml")).group(1).split()
        self.assertEqual(sorted(names), sorted(loop))

    def test_every_action_is_pinned_to_a_commit(self):
        for f in glob.glob(os.path.join(GH, "*.yml")):
            for m in re.finditer(r'uses:\s+(\S+)', read("ci", "github", os.path.basename(f))):
                if m.group(1).startswith("./"):
                    continue
                self.assertRegex(m.group(1), r'@[0-9a-f]{40}$', f"{os.path.basename(f)}: {m.group(1)}")

    def test_sync_installs_every_workflow_the_staging_repo_needs(self):
        sync = read("ci", "github", "sync.sh")
        for f in ("release.yml", "parts.yml", "warm.yml"):
            self.assertIn(f, re.search(r'^files=\(([^)]*)\)', sync, re.M).group(1))
        self.assertTrue(os.path.exists(os.path.join(GH, "ci.yml")))

    def test_jobs_after_the_skippable_parts_job_still_run_in_a_fixture_build(self):
        rel = read("ci", "github", "release.yml")
        for job, needs in (("build", ("parts",)), ("source", ("build",)), ("sign", ("build", "source")), ("publish", ("build", "source", "sign"))):
            block = rel[rel.index(f"\n  {job}:\n"):]
            cond = re.search(r"\n    if: (.*)", block).group(1)
            self.assertIn("!cancelled()", cond, f"{job}: a skipped `parts` job (fixture tag) would skip it")
            for n in needs:
                self.assertIn(f"needs.{n}.result", cond, f"{job} must check the result of {n}")

    def test_every_workflow_is_valid_yaml(self):
        try:
            import yaml
        except ImportError:
            self.skipTest("no PyYAML")
        for f in glob.glob(os.path.join(GH, "*.yml")):
            yaml.safe_load(read("ci", "github", os.path.basename(f)))   # a colon in an unquoted description broke parts.yml once, and GitHub says so only after the push

    def test_only_the_sign_job_sees_the_key(self):
        for f in glob.glob(os.path.join(GH, "*.yml")):
            body = read("ci", "github", os.path.basename(f))
            if os.path.basename(f) != "release.yml":
                self.assertNotIn("OTA_SIGNING_KEY", body.replace("OTA_SIGNING_KEY is not", ""), os.path.basename(f))



class FetchResilience(unittest.TestCase):
    def test_cleanup_keeps_the_artifacts_when_a_build_job_failed(self):
        job = re.search(r"^  cleanup:\n(.*?)(?=^  \w+:\n|\Z)", read("ci", "github", "release.yml"), re.M | re.S).group(1)
        cond = re.search(r"^    if: (.+)$", job, re.M).group(1)
        for j in ("parts", "build", "source"):
            self.assertIn(f"needs.{j}.result", cond, f"cleanup must not delete the artifacts when {j} failed (Re-run failed jobs needs them)")
        self.assertRegex(job, r"needs: \[[^\]]*\bparts\b")

    def test_every_pinned_download_goes_through_the_shared_helper(self):
        for rel in (("devices", "rgds", "card", "fetch.sh"), ("melonds", "fetch-rcheevos.sh"), ("image", "fetch-twilight.sh")):
            src = read(*rel)
            self.assertIn("fetch_pinned.py", src, "/".join(rel)); self.assertNotRegex(src, r"\bcurl\b[^\n]*(-o|-O)\b", "/".join(rel) + " downloads with bare curl")

    def test_firmware_mirrors_cover_every_firmware_pin_at_the_same_commit(self):
        pins = {l.split("|")[0]: l.split("|") for l in read("devices", "rgds", "card", "pins.txt").splitlines() if l and not l.startswith("#")}
        mirrors = {}
        for l in read("devices", "rgds", "card", "mirrors.txt").splitlines():
            if l and not l.startswith("#"): i, u = l.split("|"); mirrors[i] = u
        self.assertEqual(sorted(mirrors), sorted(i for i in pins if i.startswith("fw-")))
        commit = re.search(r"\?id=([0-9a-f]{40})", pins["fw-whence"][3]).group(1)
        for i, u in mirrors.items():
            self.assertTrue(u.startswith("https://gitlab.com/kernel-firmware/linux-firmware/-/raw/" + commit + "/"), i)
            self.assertEqual(u.rsplit("/", 1)[1].split("?")[0], pins[i][3].split("?")[0].rsplit("/", 1)[1], i)


if __name__ == "__main__":
    unittest.main()
