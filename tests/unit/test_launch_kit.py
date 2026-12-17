import os, re, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def read(*p):
    with open(os.path.join(ROOT, *p), encoding="utf-8") as f:
        return f.read()


# The terms that must not appear in public text, built from pieces so this file does not spell them out.
HIDDEN = r"(?i)due" + "t|duo3" + "ds|ds" + "os|" + "eter" + r"nal\s+" + "(?:emu|onl" + "ine)"   # an earlier name, or the other products


class CommunityFiles(unittest.TestCase):
    def test_blank_issues_are_off_and_the_forms_exist(self):
        self.assertIn("blank_issues_enabled: false", read(".github", "ISSUE_TEMPLATE", "config.yml"))
        for f in ("bug.yml", "feature.yml"):
            self.assertTrue(os.path.exists(os.path.join(ROOT, ".github", "ISSUE_TEMPLATE", f)))

    def test_every_form_asks_for_no_system_files(self):
        for f in ("bug.yml", "feature.yml"):
            body = read(".github", "ISSUE_TEMPLATE", f)
            self.assertIn("I have not attached system files, keys or game files.", body)
            self.assertRegex(body, r"required: true\s*$")

    def test_forms_are_valid_yaml(self):
        try:
            import yaml
        except ImportError:
            self.skipTest("no PyYAML")
        for f in ("bug.yml", "feature.yml", "config.yml"):
            yaml.safe_load(read(".github", "ISSUE_TEMPLATE", f))

    def test_security_and_contributing_point_at_the_right_things(self):
        self.assertIn("Report a vulnerability", read("SECURITY.md"))
        c = read("CONTRIBUTING.md")
        self.assertIn("GPL-3.0-or-later", c)
        self.assertNotRegex(read("SECURITY.md") + c + read("docs", "hotfix-runbook.md") + read("docs", "feedback-triage.toml"), HIDDEN)

    def test_triage_block_matches_the_brief(self):
        t = read("docs", "feedback-triage.toml")
        self.assertIn('repo = "eternal-mu/os"', t)
        self.assertIn('queue_heading = "## EternalOS feedback"', t)


if __name__ == "__main__":
    unittest.main()
