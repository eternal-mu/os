"""Every keyword sysbridge.main() passes to Bridge(...) must be a Bridge.__init__ parameter.

main() is not run by the unit suite, so a stale keyword only shows on the device: sysbridge
crashes at start and restarts every 3 s (RG DS bench 2026-12-16, games_storage=)."""
import ast
import os
import unittest

SRC = os.path.join(os.path.dirname(__file__), "..", "..", "sysbridge", "sysbridge.py")


class MainWiringTest(unittest.TestCase):
    def test_bridge_call_keywords_exist(self):
        tree = ast.parse(open(SRC).read())
        params = None
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef) and node.name == "Bridge":
                for f in node.body:
                    if isinstance(f, ast.FunctionDef) and f.name == "__init__":
                        params = {a.arg for a in f.args.args + f.args.kwonlyargs}
        self.assertIsNotNone(params, "Bridge.__init__ not found")
        calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)
                 and isinstance(n.func, ast.Name) and n.func.id == "Bridge"]
        self.assertTrue(calls, "no Bridge(...) call found")
        for c in calls:
            unknown = sorted(k.arg for k in c.keywords if k.arg and k.arg not in params)
            self.assertEqual(unknown, [], f"Bridge(...) at line {c.lineno} passes unknown keywords")


if __name__ == "__main__":
    unittest.main()
