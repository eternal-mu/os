"""A deep-sleep resume loads a saved state, which hardcore forbids: the main-thread load must drop the
RetroAchievements session to softcore first (ppsspp/eternalos/ra_host.cpp RaResumeSoftcore)."""
import pathlib, re, unittest

SRC = pathlib.Path(__file__).resolve().parents[2] / "ppsspp" / "eternalos" / "eternalos.cpp"


class ResumeDropsHardcore(unittest.TestCase):
    def test_softcore_is_called_before_the_resume_load(self):
        s = SRC.read_text()
        load = s.index("SaveState::Load(Path(loadPath)")
        call = s.rfind("RaResumeSoftcore();", 0, load)
        self.assertNotEqual(call, -1, "no RaResumeSoftcore() before the resume load")
        self.assertNotIn("\n}\n", s[call:load], "the call must be in the same block as the load")
        self.assertIn('#include "ra_host.h"', s)


if __name__ == "__main__":
    unittest.main()
