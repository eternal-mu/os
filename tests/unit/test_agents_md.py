"""AGENTS.md is the short guide for anyone changing the repo: it exists, stays short, points at commands that exist, and no
assistant-specific instruction file sits beside it."""
import os, re, unittest

ROOT = os.path.realpath(os.path.join(os.path.dirname(__file__), "..", ".."))
AGENTS = os.path.join(ROOT, "AGENTS.md")


class AgentsMd(unittest.TestCase):
    def text(self):
        with open(AGENTS, encoding="utf-8") as f:
            return f.read()

    def test_exists_and_is_short(self):
        lines = self.text().splitlines()
        self.assertLessEqual(len(lines), 80)
        self.assertGreater(len(lines), 20)

    def test_every_command_and_path_it_names_exists(self):
        for path in sorted(set(re.findall(r"`((?:tools|tests|docs|devices|licences)/[\w./-]+?)`", self.text()))):
            if "*" in path or path.endswith("/"):
                continue
            self.assertTrue(os.path.exists(os.path.join(ROOT, path)), path)
        for cmd in re.findall(r"^(?:python3|bash) ((?:tools|tests)/[\w./-]+)", self.text(), re.M):
            self.assertTrue(os.path.isfile(os.path.join(ROOT, cmd)), cmd)

    def test_no_assistant_specific_instruction_files(self):
        name = "CLA" + "UDE.md"
        for dirpath, dirs, files in os.walk(ROOT):
            dirs[:] = [d for d in dirs if d not in (".git", "node_modules", "__pycache__")]
            self.assertNotIn(name, files, dirpath)
        self.assertFalse(os.path.exists(os.path.join(ROOT, "." + "cla" + "ude")))


if __name__ == "__main__":
    unittest.main()
