"""tools/public-repo-check.py: scans every commit of a repo for secrets, console files, personal data and big blobs; non-zero exit on a hit."""
import importlib.util, json, os, subprocess, sys, tempfile, unittest

TOOL = os.path.join(os.path.dirname(__file__), "..", "..", "tools", "public-repo-check.py")
spec = importlib.util.spec_from_file_location("public_repo_check", TOOL)
prc = importlib.util.module_from_spec(spec); spec.loader.exec_module(prc)


class Repo:
    def __init__(self):
        self.d = tempfile.mkdtemp()
        self.git("init", "-q", "-b", "main")
    def git(self, *a):
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="1+t@users.noreply.github.com",
                   GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="1+t@users.noreply.github.com")
        return subprocess.run(["git", "-C", self.d, *a], check=True, capture_output=True, text=True, env=env).stdout
    def commit(self, files, msg="c", remove=()):
        for p, c in files.items():
            os.makedirs(os.path.dirname(os.path.join(self.d, p)) or self.d, exist_ok=True)
            with open(os.path.join(self.d, p), "wb") as f:
                f.write(c if isinstance(c, bytes) else c.encode())
        for p in remove:
            os.remove(os.path.join(self.d, p))
        self.git("add", "-A"); self.git("commit", "-q", "-m", msg)


def kinds(hits):
    return sorted({h.kind for h in hits})


class Scan(unittest.TestCase):
    def test_clean_repo_has_no_hits(self):
        r = Repo(); r.commit({"a.py": "print('hi')\n", "README.md": "hello\n"})
        self.assertEqual(prc.scan_repo(r.d), [])

    def test_secret_removed_later_is_still_a_hit_not_in_tree(self):
        r = Repo(); r.commit({"cfg.txt": "token=ghp_" + "a" * 36 + "\n"})
        r.commit({}, remove=["cfg.txt"])
        hits = prc.scan_repo(r.d)
        self.assertEqual(kinds(hits), ["secret"])
        self.assertEqual(hits[0].path, "cfg.txt"); self.assertFalse(hits[0].in_tree)

    def test_secret_patterns(self):
        for body in ["-----BEGIN RSA PRIVATE KEY-----\nxx\n", "k = sk_live_" + "b" * 24, "AKIA" + "A" * 16,
                     "jwt eyJ" + "a" * 20 + "." + "b" * 20 + "." + "c" * 20, 'password = "hunter2hunter2"']:
            r = Repo(); r.commit({"f.txt": body + "\n"})
            self.assertEqual(kinds(prc.scan_repo(r.d)), ["secret"], body)

    def test_console_files_by_extension_even_when_empty(self):
        for name in ["g.cia", "g.3ds", "g.nds", "x/boot9.bin", "x/nand.bin", "t.cxi", "t.cci", "g.nsp", "g.xci"]:
            r = Repo(); r.commit({name: b"\0\0"})
            self.assertEqual(kinds(prc.scan_repo(r.d)), ["nintendo-file"], name)

    def test_a_bad_path_renamed_away_is_history_but_a_bad_path_still_there_is_tree(self):
        bad = "g" + ".nds"
        r = Repo(); r.commit({bad: b"\0\0", "keep" + bad: b"\0\0"})
        r.git("mv", bad, "ok.txt"); r.git("commit", "-q", "-m", "rename")
        got = {h.path: h.in_tree for h in prc.scan_repo(r.d)}
        self.assertEqual(got, {bad: False, "keep" + bad: True})

    def test_large_blob_threshold(self):
        r = Repo(); r.commit({"big.dat": os.urandom(2048)})
        self.assertEqual(kinds(prc.scan_repo(r.d, max_blob=1024)), ["large-blob"])
        self.assertEqual(prc.scan_repo(r.d, max_blob=4096), [])

    def test_personal_data(self):
        cases = ["ip 192.168.1.18:5555", "host 100.79.233.4", "box.tail1234.ts.net", "/home/alice/x", "by Ky" "le Eichlin"]
        for body in cases:
            r = Repo(); r.commit({"n.md": body + "\n"})
            self.assertEqual(kinds(prc.scan_repo(r.d)), ["personal"], body)

    def test_owner_home_and_public_noreply_are_allowed(self):
        r = Repo(); r.commit({"n.md": "/home/ky" "le/x and 8.8.8.8 and 10 apples\n"})
        self.assertEqual(prc.scan_repo(r.d), [])

    def test_image_users_and_unit_names_are_not_personal(self):
        r = Repo(); r.commit({"n.md": "/home/kiosk/x /home/duo/y After=getty@tty1.service\n"})
        self.assertEqual(prc.scan_repo(r.d), [])

    def test_allowlist_by_rule_and_path_glob(self):
        r = Repo(); r.commit({"tests/a.py": "ip 192.168.1.5\n", "docs/b.md": "ip 192.168.1.6\n"})
        hits = prc.scan_repo(r.d, allow=[{"rule": "lan-ip", "path": "tests/*"}])
        self.assertEqual([h.path for h in hits], ["docs/b.md"])
        self.assertEqual(prc.scan_repo(r.d, allow=[{"rule": "*", "path": "*"}]), [])

    def test_a_jwt_can_never_be_allowlisted(self):
        jwt = "eyJ" + "a" * 20 + "." + "b" * 20 + "." + "c" * 20
        r = Repo(); r.commit({"cfg/report.json": jwt})
        self.assertEqual(kinds(prc.scan_repo(r.d, allow=[{"rule": "*", "path": "*"}, {"rule": "jwt", "path": "cfg/*"}])), ["secret"])

    def test_shipped_allowlist_has_no_jwt_entry(self):
        allow = json.load(open(os.path.join(os.path.dirname(TOOL), "public-repo-allow.json")))
        self.assertEqual([a for a in allow if "jwt" in a.get("rule", "") or a.get("rule") == "*"], [])

    def test_extra_terms_serials_and_games(self):
        r = Repo(); r.commit({"t.json": '{"s": "0123456789abcdef", "g": "Example Game"}'})
        self.assertEqual(prc.scan_repo(r.d), [])
        hits = prc.scan_repo(r.d, terms={"personal": ["0123456789abcdef"], "game-name": ["Example Game"]})
        self.assertEqual(kinds(hits), ["game-name", "personal"])

    def test_commit_message_and_author_email_scanned(self):
        r = Repo(); r.commit({"a": "x"}, msg="oops ghp_" + "c" * 36)
        self.assertEqual(kinds(prc.scan_repo(r.d)), ["secret"])
        r = Repo(); r.git("commit", "-q", "--allow-empty", "-m", "e", "--author=Bob <bob@example.com>")
        self.assertEqual(kinds(prc.scan_repo(r.d)), ["personal"])

    def test_every_branch_is_scanned(self):
        r = Repo(); r.commit({"a": "x"}); r.git("checkout", "-q", "-b", "side")
        r.commit({"s.txt": "ghp_" + "d" * 36}); r.git("checkout", "-q", "main")
        self.assertEqual(kinds(prc.scan_repo(r.d)), ["secret"])

    def test_hit_names_first_commit(self):
        r = Repo(); r.commit({"a": "x"}); r.commit({"s.txt": "ghp_" + "e" * 36})
        h = prc.scan_repo(r.d)[0]
        self.assertEqual(h.commit, r.git("rev-parse", "HEAD").strip()); self.assertTrue(h.in_tree)


E = "eter" + "nal"   # the terms are built from pieces so this file does not spell them


class PrivateRefs(unittest.TestCase):
    """The private app, library and service are named nowhere: content, paths, commit messages. EternalOS and eternal.mu pass."""

    def hits(self, files=None, msg="c"):
        r = Repo(); r.commit(files or {"a.md": "x\n"}, msg=msg)
        return prc.scan_repo(r.d)

    def test_allowed_names_pass(self):
        ok = ["EternalOS and ETERNALOS", "see eternal.mu/os", "https://github.com/eternal-mu/os", "staging eternal-mu/docs", "the private eternal-mu/os repo", "updates.eternal.mu", "mkfs.vfat -n ETERNALESP", "label ETERNALBOOT", "eternalos_sb"]
        for body in ok:
            self.assertEqual(self.hits({"n.md": body + "\n"}), [], body)

    def test_each_term_is_refused_in_content(self):
        bad = [E.title() + " app", "by " + E.title(), E.title() + "'s core", E + "-lock.json", "Made by " + E.title(), E.title() + " Core", E.title() + " Service",
               "koda" + "ma", "libkoda" + "ma", "Console " + "Emu" + "lator", "core-" + "lock", "cores." + "lock.json", "site/" + E + "/web"]
        for body in bad:
            self.assertEqual(kinds(self.hits({"n.md": body + "\n"})), ["private-ref"], body)

    def test_path_and_commit_message_are_checked(self):
        self.assertEqual(kinds(self.hits({"assets/" + E + "-mark.svg": "x\n"})), ["private-ref"])
        self.assertEqual(kinds(self.hits(msg="rename " + E.title() + " Core")), ["private-ref"])
        self.assertEqual(self.hits(msg="EternalOS rename"), [])

    def test_a_hit_removed_later_is_history_only(self):
        r = Repo(); r.commit({"n.md": E.title() + " app\n"}); r.commit({"n.md": "clean\n"})
        h = prc.scan_repo(r.d)
        self.assertEqual([(x.rule, x.in_tree) for x in h], [("private-ref", False)])


class ProcessRule(unittest.TestCase):
    """kind "process": how the project is built (assistants, workflow, hosts) is named nowhere. The word list lives outside the
    tree (--process-terms), so these tests use synthetic terms; the trailer rule is built in."""
    TERMS = [r"\bzorblax\b", r"(?m)^Merge .*\bgizmo/"]

    def hits(self, files=None, msg="c", **kw):
        r = Repo(); r.commit(files or {"a.md": "x\n"}, msg=msg)
        return prc.scan_repo(r.d, process=self.TERMS, **kw)

    def test_no_terms_means_no_process_rule(self):
        r = Repo(); r.commit({"a.md": "zorblax\n"}, msg="zorblax")
        self.assertEqual(prc.scan_repo(r.d), [])

    def test_content_path_and_message(self):
        self.assertEqual(kinds(self.hits({"a.md": "the Zorblax way\n"})), ["process"])
        self.assertEqual(kinds(self.hits({"zorblax/a.md": "x\n"})), ["process"])
        self.assertEqual(kinds(self.hits(msg="tidy zorblax notes")), ["process"])
        self.assertEqual(self.hits({"a.md": "zorblaxes\n"}, msg="plain"), [])

    def test_commit_trailers_are_refused_but_signoff_passes(self):
        for t in ["Co-" + "Authored-By: Someone <a@users.noreply.github.com>", "Generated-by: tool", "Reviewed-By: x", "Assisted-by: x"]:
            self.assertEqual(kinds(self.hits(msg="fix\n\n" + t)), ["process"], t)
        self.assertEqual(self.hits(msg="fix\n\nSigned-off-by: A <a@users.noreply.github.com>"), [])

    def test_host_prefixed_merge_subject(self):
        self.assertEqual(kinds(self.hits(msg="Merge remote-tracking branch 'origin/gizmo/topic' into HEAD")), ["process"])
        self.assertEqual(self.hits(msg="Merge topic"), [])

    def test_author_and_committer_names(self):
        r = Repo()
        r.git("commit", "-q", "--allow-empty", "-m", "e", "--author=zorblax bot <1+x@users.noreply.github.com>")
        self.assertEqual(kinds(prc.scan_repo(r.d, process=self.TERMS)), ["process"])

    def test_history_only_when_removed_later(self):
        r = Repo(); r.commit({"n.md": "zorblax\n"}); r.commit({"n.md": "clean\n"})
        h = prc.scan_repo(r.d, process=self.TERMS)
        self.assertEqual([(x.kind, x.in_tree) for x in h], [("process", False)])

    def test_allowlist_never_waives_process(self):
        r = Repo(); r.commit({"tests/a.md": "zorblax\n"})
        self.assertEqual(kinds(prc.scan_repo(r.d, process=self.TERMS, allow=[{"rule": "*", "path": "*"}])), ["process"])

    def test_cli_terms_file(self):
        r = Repo(); r.commit({"a.md": "zorblax\n"})
        f = os.path.join(r.d, "..", "terms-%d.txt" % os.getpid())
        open(f, "w").write("# comment\n\n\\bzorblax\\b\n")
        p = subprocess.run([sys.executable, TOOL, r.d, "--process-terms", f, "--json"], capture_output=True, text=True)
        self.assertEqual(p.returncode, 1); self.assertEqual(json.loads(p.stdout)[0]["kind"], "process")
        p = subprocess.run([sys.executable, TOOL, r.d, "--process-terms", f + ".missing"], capture_output=True, text=True)
        self.assertEqual(p.returncode, 2)

    def test_bad_regex_in_terms_is_refused(self):
        r = Repo(); r.commit({"a.md": "x\n"})
        f = os.path.join(r.d, "..", "bad-%d.txt" % os.getpid()); open(f, "w").write("(unclosed\n")
        p = subprocess.run([sys.executable, TOOL, r.d, "--process-terms", f], capture_output=True, text=True)
        self.assertEqual(p.returncode, 2)


class Cli(unittest.TestCase):
    def run_cli(self, path, *a):
        return subprocess.run([sys.executable, TOOL, path, *a], capture_output=True, text=True)

    def test_exit_codes(self):
        r = Repo(); r.commit({"a": "x"})
        self.assertEqual(self.run_cli(r.d).returncode, 0)
        r.commit({"s": "ghp_" + "f" * 36})
        p = self.run_cli(r.d)
        self.assertEqual(p.returncode, 1); self.assertIn("secret", p.stdout)

    def test_allow_file_flag(self):
        r = Repo(); r.commit({"t/a.py": "ip 192.168.1.5\n"})
        f = os.path.join(r.d, "..", "allow-%d.json" % os.getpid()); json.dump([{"rule": "lan-ip", "path": "t/*"}], open(f, "w"))
        self.assertEqual(self.run_cli(r.d, "--allow", f).returncode, 0)

    def test_json_and_bad_path(self):
        r = Repo(); r.commit({"s": "ghp_" + "f" * 36})
        out = json.loads(self.run_cli(r.d, "--json").stdout)
        self.assertEqual(out[0]["kind"], "secret")
        self.assertEqual(self.run_cli("/nonexistent/zzz").returncode, 2)


if __name__ == "__main__":
    unittest.main()
