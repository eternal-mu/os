"""DS mode's home is the EternalOS Games cart: `eternalos-mode ds` with no game boots it as the cart (direct boot) when installed. Run: python3 -m unittest discover -s modes/tests"""
import importlib.machinery, importlib.util, io, os, shutil, sys, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "common"))
import modelib, runtime, sbclient  # noqa: E402


def load_cli():
    path = os.path.join(HERE, "..", "eternalos-mode")
    loader = importlib.machinery.SourceFileLoader("eternalos_mode_cli", path)
    spec = importlib.util.spec_from_loader("eternalos_mode_cli", loader)
    mod = importlib.util.module_from_spec(spec); loader.exec_module(mod)
    return mod


class CartBoot(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.apps = self.d + "/applets"; os.makedirs(self.apps)
        self.cli, self.switched = load_cli(), []
        real = modelib.load_modes()
        self.modes = dict(real, applets=self.apps)
        self.saved = (modelib.load_modes, modelib.switch, modelib.home_missing, runtime.Real, sbclient.settings, sbclient.seed_start_home)
        modelib.load_modes = lambda *a, **k: self.modes
        modelib.switch = lambda mode, modes, ctl, game=None, missing=None: self.switched.append((mode, game))
        modelib.home_missing = lambda *a, **k: []   # every home is on (the eternalos-mode refusal of a home that is off: test_homes)
        runtime.Real = lambda *a, **k: type("R", (), {"arrange": lambda s: None, "current_running": lambda s: None})()
        sbclient.settings = lambda: {"session.mode": "ds"}
        os.environ["ETERNALOS_NO_TRANSITION"] = "1"

    def tearDown(self):
        modelib.load_modes, modelib.switch, modelib.home_missing, runtime.Real, sbclient.settings, sbclient.seed_start_home = self.saved
        os.environ.pop("ETERNALOS_NO_TRANSITION", None)
        shutil.rmtree(self.d)

    def run_cli(self, *argv):
        old, sys.stdout = sys.stdout, io.StringIO()
        try:
            rc = self.cli.main(list(argv) + ["--storage", self.d])
        finally:
            sys.stdout = old
        return rc

    def install(self, name="eternalos-games-ds.nds"):
        with open(os.path.join(self.apps, name), "wb") as f: f.write(b"x")

    def test_ds_with_no_game_boots_the_cart(self):
        self.install()
        self.assertEqual(self.run_cli("ds"), 0)
        self.assertEqual(self.switched, [("ds", self.apps + "/eternalos-games-ds.nds")])

    def test_session_start_in_ds_mode_boots_the_cart_too(self):
        self.install()
        self.assertEqual(self.run_cli("--boot"), 0)
        self.assertEqual(self.switched, [("ds", self.apps + "/eternalos-games-ds.nds")])

    def test_session_start_asks_sysbridge_to_apply_the_card_start_home_before_reading_the_mode(self):
        order = []
        sbclient.seed_start_home = lambda *a, **k: order.append("seed")
        sbclient.settings = lambda: (order.append("settings"), {"session.mode": "ds"})[1]
        self.run_cli("--boot")
        self.assertEqual(order[:2], ["seed", "settings"])

    def test_cart_not_installed_falls_back_to_the_firmware_menu(self):
        self.assertEqual(self.run_cli("ds"), 0)
        self.assertEqual(self.switched, [("ds", None)])

    def test_no_cart_flag_and_an_explicit_game_win(self):
        self.install()
        self.run_cli("ds", "--no-cart"); self.run_cli("ds", "--game", self.d + "/hb.nds")
        self.assertEqual(self.switched, [("ds", None), ("ds", self.d + "/hb.nds")])

    def test_applet_still_opens_the_settings_applet(self):
        self.install(); self.install("eternalos-settings-ds.nds")
        os.makedirs(self.d + "/eternalos")
        with open(self.d + "/eternalos/mode", "w") as f: f.write("ds\n")
        self.assertEqual(self.run_cli("applet"), 0)
        self.assertEqual(self.switched, [("ds", self.apps + "/eternalos-settings-ds.nds")])

    def test_dsi_and_3ds_have_no_cart_of_their_own(self):
        self.install("eternalos-games-dsi.nds")
        self.assertEqual(modelib.cart_path(self.modes, "ds"), self.apps + "/eternalos-games-ds.nds")
        self.assertIsNone(modelib.cart_path(self.modes, "dsi"))   # the DSi Menu is the home; the cart is its "All games" tile
        self.assertIsNone(modelib.cart_path(self.modes, "3ds"))
        self.run_cli("dsi")
        self.assertEqual(self.switched, [("dsi", None)])


if __name__ == "__main__":
    unittest.main()
