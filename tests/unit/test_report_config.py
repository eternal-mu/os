"""tools/gen-report-config.py: the bug-report endpoint (url + public anon key) is build config, never a file in the repo."""
import json, os, subprocess, sys, tempfile, unittest

TOOL = os.path.join(os.path.dirname(__file__), "..", "..", "tools", "gen-report-config.py")


class Gen(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.out = os.path.join(self.d, "etc", "eternalos", "report.json")
        self.home = os.path.join(self.d, "home")

    def run_tool(self, env=None, *args):
        e = {"PATH": os.environ["PATH"], "HOME": self.home}; e.update(env or {})
        return subprocess.run([sys.executable, TOOL, self.out, *args], capture_output=True, text=True, env=e)

    def test_env_vars_become_report_json(self):
        p = self.run_tool({"ETERNALOS_REPORT_URL": "https://p.example.co", "ETERNALOS_REPORT_ANON_KEY": "k"})
        self.assertEqual(p.returncode, 0)
        self.assertEqual(json.load(open(self.out)), {"url": "https://p.example.co", "key": "k"})

    def test_private_file_when_env_is_unset_and_env_wins(self):
        os.makedirs(os.path.join(self.home, ".config", "eternalos-secrets"))
        open(os.path.join(self.home, ".config", "eternalos-secrets", "report.env"), "w").write(
            "# c\nETERNALOS_REPORT_URL=https://f.example.co\nETERNALOS_REPORT_ANON_KEY='fk'\n")
        self.assertEqual(self.run_tool().returncode, 0)
        self.assertEqual(json.load(open(self.out)), {"url": "https://f.example.co", "key": "fk"})
        self.run_tool({"ETERNALOS_REPORT_URL": "https://e.example.co"})
        self.assertEqual(json.load(open(self.out))["url"], "https://e.example.co")

    def test_missing_writes_empty_config_with_a_warning(self):
        p = self.run_tool()
        self.assertEqual(p.returncode, 0); self.assertIn("ETERNALOS_REPORT_URL", p.stderr)
        self.assertEqual(json.load(open(self.out)), {"url": "", "key": ""})

    def test_require_fails_on_missing_and_writes_nothing(self):
        p = self.run_tool({"ETERNALOS_REPORT_URL": "https://p.example.co"}, "--require")
        self.assertEqual(p.returncode, 3); self.assertFalse(os.path.exists(self.out))

    def test_rejects_a_non_https_url_unless_empty(self):
        self.assertEqual(self.run_tool({"ETERNALOS_REPORT_URL": "http://x", "ETERNALOS_REPORT_ANON_KEY": "k"}).returncode, 3)


if __name__ == "__main__":
    unittest.main()
