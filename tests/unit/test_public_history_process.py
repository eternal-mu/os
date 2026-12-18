"""tools/public-repo-build.sh: the process scrub. Commit trailers go, merge subjects lose the remote and host prefix, process
terms (a private regex list) are rewritten in blobs and messages, and the build refuses when one is left (a path) or the list
is missing. The terms here are synthetic. Each case runs through both rewrite paths (git filter-repo and the filter-branch fallback)."""
import os, subprocess, unittest

from test_public_history_rename import Fixture, git

TRAILER = "Co-" + "Authored-By: Some Tool <noreply@example.invalid>"


class Both(unittest.TestCase):
    no_filter_repo = False

    def fx(self):
        return Fixture(self, self.no_filter_repo)

    def build_ok(self, f):
        p, out = f.build()
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        return out

    def test_trailers_are_stripped_and_signoff_stays(self):
        f = self.fx()
        f.commit({"a.txt": "a\n"}, "Add a\n\nBody line.\n\n%s\nSigned-off-by: A <a@users.noreply.github.com>\n%s" % (TRAILER, "Generated-by: x"))
        f.commit({"a.txt": "b\n"}, "Plain\n\n" + TRAILER)
        out = self.build_ok(f)
        self.assertEqual(git(out, "log", "--format=%B%x00", "main").split("\0")[:2],
                         ["Plain\n", "\nAdd a\n\nBody line.\n\nSigned-off-by: A <a@users.noreply.github.com>\n"])

    def test_merge_subjects_lose_remote_and_host_prefix(self):
        f = self.fx()
        for i, subject in enumerate([
                "Merge remote-tracking branch 'origin/gizmo/topic-one' into HEAD",
                "Merge remote-tracking branch 'origin/topic-two' into HEAD",
                "Merge branch 'gizmo/topic-three' into release-x",
                "Merge commit '598cf51' into HEAD",
                "Merge origin/main into gizmo/topic-four",
                "Merge main; keep the docs"]):
            f.commit({"f%d.txt" % i: "x\n"}, subject)
        out = self.build_ok(f)
        self.assertEqual(git(out, "log", "--format=%s", "main").splitlines()[::-1],
                         ["Merge topic-one", "Merge topic-two", "Merge topic-three into release-x", "Merge changes",
                          "Merge main into topic-four", "Merge main; keep the docs"])

    def test_terms_are_rewritten_in_blobs_and_messages_and_nothing_else_changes(self):
        f = self.fx()
        f.commit({"docs/n.md": "the Zorblax team and zorblax decisions today\nkeep this\n", "bin.dat": b"\0zorblax\0"}, "zorblax decisions on x")
        f.commit({"docs/n.md": "quuxify it\n"}, "second")
        out = self.build_ok(f)
        first = git(out, "rev-list", "--max-parents=0", "main").strip()
        self.assertEqual(git(out, "show", first + ":docs/n.md"), "the  team and decisions today\nkeep this\n")
        self.assertEqual(git(out, "show", "main:docs/n.md"), " it\n")
        self.assertEqual(git(out, "log", "--format=%s", "main").splitlines(), ["second", "decisions on x"])

    def test_author_and_committer_names_are_rewritten(self):
        f = self.fx()
        f.commit({"a.txt": "a\n"}, "by a bot", author=("zorblax bot", "1+zorblax-bot@users.noreply.github.com"))
        f.commit({"a.txt": "b\n"}, "by a person")
        out = self.build_ok(f)
        self.assertEqual(git(out, "log", "--format=%an <%ae> | %cn <%ce>", "main").splitlines(),
                         ["t <1+t@users.noreply.github.com> | t <1+t@users.noreply.github.com>", "Public Author <1+t@users.noreply.github.com> | Public Author <1+t@users.noreply.github.com>"])

    def test_refuses_a_term_left_in_a_path(self):
        f = self.fx()
        f.commit({"zorblax/a.md": "x\n"}, "first")
        p, out = f.build()
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("process", p.stdout + p.stderr)
        self.assertFalse(os.path.exists(out))

    def test_refuses_without_a_usable_term_list(self):
        for body, why in [(None, "missing"), ("", "empty"), ("(unclosed\n", "bad regex")]:
            f = self.fx()
            f.commit({"a.txt": "x\n"}, "first")
            path = os.path.join(f.sec, "process-terms.txt")
            os.remove(path) if body is None else open(path, "w").write(body)
            p, out = f.build()
            self.assertNotEqual(p.returncode, 0, why)
            self.assertIn("process", p.stderr, why)
            self.assertFalse(os.path.exists(out), why)

    def test_the_rewrite_file_is_optional(self):
        f = self.fx()
        os.remove(os.path.join(f.sec, "process-replace.txt"))
        f.commit({"a.md": "zorblax decisions\n"}, "first")
        out = self.build_ok(f)
        self.assertEqual(git(out, "show", "main:a.md"), " decisions\n")


class BothFilterRepo(Both):
    pass


class BothFallback(Both):
    no_filter_repo = True


del Both

if __name__ == "__main__":
    unittest.main()
