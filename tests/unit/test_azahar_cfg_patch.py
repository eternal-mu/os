"""Patch 0011 hooks the live CFG answer (azahar/overlay/.../eternalos/cfg_live.h, host-tested by tests/azahar/cfg_live_test.cpp) into Azahar's CFG service.
The patch only applies on a pinned tree (tools/apply-patches.sh does that in the build); this guards the wiring that a header-only test cannot see."""
import os, unittest

ROOT = os.path.join(os.path.dirname(__file__), "..", "..")
PATCH = os.path.join(ROOT, "azahar", "patches", "0011-cfg-live.patch")


class CfgLivePatch(unittest.TestCase):
    def setUp(self):
        self.p = open(PATCH).read()

    def test_touches_only_the_cfg_service(self):
        self.assertEqual([l for l in self.p.splitlines() if l.startswith("diff --git")], ["diff --git a/src/core/hle/service/cfg/cfg.cpp b/src/core/hle/service/cfg/cfg.cpp"])

    def test_reads_are_overlaid_on_the_one_read_path_and_writes_go_back(self):
        for needle in ('+#include "core/eternalos/cfg_live.h"', "+        ApplyLiveCfg(block_id, size, output);", "+        const std::string line = EternalOS::CfgPutLine(", '"cmd":"homes.cfg"',
                       "+            g_cfg_live.Invalidate();"):
            self.assertIn(needle, self.p)

    def test_block_ids_and_size_are_checked_against_azahars_own(self):
        for needle in ("EternalOS::kCfgUsernameBlock == UsernameBlockID", "EternalOS::kCfgBirthdayBlock == BirthdayBlockID", "EternalOS::kCfgLanguageBlock == LanguageBlockID",
                       "EternalOS::kCfgUsernameSize == sizeof(UsernameBlock)"):
            self.assertIn(needle, self.p)

    def test_the_internal_setters_do_not_send_only_a_titles_write_does(self):
        self.assertEqual(self.p.count("CfgPutLine("), 1)      # SetSystemConfig (a title's IPC), not Module::SetConfigBlock (Azahar's own start-up writes)

    def test_the_run_script_builds_the_host_test(self):
        self.assertIn("cfg_live_test.cpp", open(os.path.join(ROOT, "tests", "azahar", "run.sh")).read())


if __name__ == "__main__":
    unittest.main()
