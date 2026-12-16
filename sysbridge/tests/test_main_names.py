"""main() must not shadow the imported modules it uses (`report = {...}` made `report.read_config` blow up at boot: sysbridge never started)."""
import ast, os, unittest

SRC = os.path.join(os.path.dirname(__file__), "..", "sysbridge.py")


class MainShadowTest(unittest.TestCase):
    def test_main_does_not_assign_module_names(self):
        tree = ast.parse(open(SRC).read())
        mods = {n.names[0].asname or n.names[0].name for n in tree.body if isinstance(n, ast.Import)}
        main = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "main")
        assigned = {t.id for n in ast.walk(main) if isinstance(n, ast.Assign) for t in n.targets if isinstance(t, ast.Name)}
        self.assertEqual(mods & assigned, set())

    def test_main_bridge_call_uses_real_parameters(self):
        """main() builds Bridge(...) with keywords; one that __init__ does not take (games_storage) kills sysbridge at boot with a TypeError."""
        tree = ast.parse(open(SRC).read())
        cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Bridge")
        init = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "__init__")
        params = {a.arg for a in init.args.args + init.args.kwonlyargs}
        main = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "main")
        calls = [n for n in ast.walk(main) if isinstance(n, ast.Call) and getattr(n.func, "id", None) == "Bridge"]
        self.assertTrue(calls)
        for c in calls:
            self.assertEqual({k.arg for k in c.keywords if k.arg} - params, set())


if __name__ == "__main__":
    unittest.main()
