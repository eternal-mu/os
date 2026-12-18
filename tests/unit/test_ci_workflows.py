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
        image = [x for m in re.findall(r'--steps "([^"]+)"', read("ci", "github", "release.yml")) for x in m.split()]   # the image job runs its steps in two halves
        ran = [s for p in parts for s in p.split()] + image
        for step in rc_steps():
            if step == "clean":
                continue    # the part jobs start on an empty work dir; `clean` would wipe the restored parts in the image job
            self.assertEqual(ran.count(step), 1, f"rc-build step '{step}' must run in exactly one CI job (ran {ran.count(step)}x)")
        self.assertEqual(set(ran) - set(rc_steps()), set(), "a CI job names a step rc-build does not have")

    def test_each_part_packs_the_directories_its_steps_make(self):
        dirs = {"azahar": "azahar-out", "melonds": "melonds-out", "retroarch": "retroarch/out", "mupen64plus": "mupen64plus/out", "ppsspp": "ppsspp/out", "ctrapp": "app", "ndsapps": "applets",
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

    def test_the_ppsspp_part_builds_the_psp_home_s_emulator(self):
        """The RG DS offers the PSP home, so a release image needs PPSSPP: its own part, its cache keyed on the pin and the patches, the image job refuses without it."""
        parts, rel, rb = read("ci", "github", "parts.yml"), read("ci", "github", "release.yml"), read("tools", "rc-build.sh")
        row = re.search(r'\{part: ppsspp,[^}]*\}', parts)
        self.assertTrue(row, "parts.yml has no ppsspp part")
        self.assertIn('steps: "ppsspp"', row.group(0))
        self.assertIn('dirs: "ppsspp/out"', row.group(0))
        for key in re.findall(r"key: ccache-[^\n]*hashFiles\(([^)]*)\)", parts):
            self.assertIn("ppsspp/PIN", key); self.assertIn("ppsspp/patches/*", key)   # a new pin or patch is a new exact key
        self.assertIn("PSP_CCACHE", parts)           # the build's ccache directory is the one actions/cache saves
        self.assertRegex(rel, r"for p in [a-z ]*\bppsspp\b[a-z ]*; do")
        self.assertIn("ppsspp/out/PPSSPPSDL", rb)    # the release image check names the staged binary
        self.assertRegex(rb, r"PPSSPP_DIR=\$W/ppsspp/out")
        self.assertRegex(rb, r"ppsspp\) .*ppsspp/build\.sh")

    def test_ppsspp_build_applies_every_patch_strictly_from_the_pinned_commit(self):
        b = read("ppsspp", "build.sh")
        self.assertRegex(b, r"apply-patches\.sh[^\n]*patches[^\n]*\$commit")   # strict, in order, at the PIN commit (tools/apply-patches.sh dies on a reject)
        self.assertIn("PSP_CCACHE", b)

    def test_the_source_bundle_carries_ppsspp_and_its_patches(self):
        import tomllib
        pins = tomllib.load(open(os.path.join(REPO, "licences", "source-pins.toml"), "rb"))["source"]
        mine = [e for e in pins if e["component"] == "ppsspp"]
        self.assertEqual(sorted(e["kind"] for e in mine), ["git", "repo"])
        git = next(e for e in mine if e["kind"] == "git")
        self.assertEqual(git["pinfile"], "ppsspp/PIN"); self.assertTrue(git.get("submodules"))
        self.assertIn("ppsspp", next(e for e in mine if e["kind"] == "repo")["paths"])
        self.assertIn("ppsspp/PIN", read("ci", "github", "release.yml"))   # the upstream cache is keyed by the pin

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
        for job, needs in (("build", ("parts",)), ("source", ("parts",)), ("sign", ("build", "source")), ("publish", ("build", "source", "sign"))):
            block = rel[rel.index(f"\n  {job}:\n"):]
            cond = re.search(r"\n    if: (.*)", block).group(1)
            self.assertIn("!cancelled()", cond, f"{job}: a skipped `parts` job (fixture tag) would skip it")
            for n in needs:
                self.assertIn(f"needs.{n}.result", cond, f"{job} must check the result of {n}")

    def test_the_source_job_starts_with_the_image_job_and_gets_its_inputs_before_the_card_is_assembled(self):
        """source-inputs is uploaded between the image job's two halves (before the card's xz), the source job does not need `build` but waits for that artifact, and sign/publish still need both."""
        rel = read("ci", "github", "release.yml")
        def job(name): return rel[rel.index(f"\n  {name}:\n"):].split("\n\n  ")[0]
        build, source = job("build"), job("source")
        self.assertNotRegex(re.search(r"\n    needs: (.*)", source).group(1), r"\bbuild\b", "source must not wait for the whole image job")
        up = build.index("name: source-inputs")
        self.assertLess(build.index('--steps "system card"'), up, "source-inputs is uploaded after the system image and the card's kernel/SOURCES half")
        self.assertLess(up, build.index('--steps "cardimg stage"'), "source-inputs must be up before the card is assembled and compressed")
        self.assertIn("artifacts?name=source-inputs", source, "the source job polls for the artifact")
        self.assertLess(source.index("artifacts?name=source-inputs"), source.index("name: source-inputs"), "it downloads only after the poll saw it")
        self.assertLess(source.index("artifacts?name=source-inputs"), source.index("name: GPL source bundle"))
        self.assertIn("--strict", source); self.assertIn("system-arm64.img.dpkg-status", source); self.assertIn("kernel.config.card", source)   # the strict rule is unchanged
        self.assertRegex(source, r"actions: read")
        for j, need in (("sign", ("build", "source")), ("publish", ("build", "source", "sign"))):
            for n in need: self.assertRegex(re.search(r"\n    needs: (.*)", job(j)).group(1), rf"\b{n}\b", f"{j} needs {n}")

    def test_the_card_is_compressed_with_every_core_in_ci_and_three_threads_by_default(self):
        self.assertIn("XZ_THREADS=$(nproc)", read("ci", "github", "release.yml"))
        self.assertIn('XZ_THREADS:-3', read("devices", "rgds", "card", "assemble.sh"))
        self.assertIn('XZ_THREADS', read("devices", "rgds", "card", "build.sh"), "the variable must reach the builder container")

    def test_ci_runs_every_host_test_script_of_the_system_apps(self):
        ci = read("ci", "github", "ci.yml")
        for script in ("tests/settings-app/run.sh", "tests/settings-app/nds/run.sh", "tests/gamescart/run.sh", "tests/firstboot/run.sh",
                       "tests/azahar/run.sh", "tests/melonds/run.sh"):
            self.assertTrue(os.path.isfile(os.path.join(REPO, script)), script + " is missing")
            self.assertIn("bash " + script, ci, script + " is not run by ci.yml: the first-start wizard's model test ran only by hand")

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
