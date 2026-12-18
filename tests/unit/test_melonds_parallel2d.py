"""melonDS patch 0009: engine B of the soft 2D renderer runs on a helper thread while the emulation thread does engine A (DSi Menu heavy scene, RG DS,
docs/performance.md section 8). Pinned here: the shape of the wiring (what must be joined where), and the helper's own behaviour, built and run natively
from the header the patch adds (needs g++; skipped without)."""
import os, re, shutil, subprocess, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.join(HERE, "..", "..")
PATCHDIR = os.path.join(ROOT, "melonds", "patches")
PATCH = open(os.path.join(PATCHDIR, "0009-eternalos-parallel-2d.patch")).read()


def added_file(name):
    m = re.search(r"^diff --git a/%s b/%s\nnew file mode[^\n]*\nindex[^\n]*\n--- /dev/null\n\+\+\+ b/%s\n@@[^\n]*\n(.*?)(?=^diff --git|\Z)" % ((re.escape(name),) * 3), PATCH, re.M | re.S)
    return "\n".join(l[1:] for l in m.group(1).splitlines()) + "\n"


class Wiring(unittest.TestCase):
    def test_env_switch_and_core_count_guard(self):
        self.assertIn('getenv("ETERNALOS_MELONDS_2D_THREAD")', PATCH)
        self.assertRegex(PATCH, r"hardware_concurrency\(\) >= 3")

    def test_display_capture_stays_serial(self):
        self.assertRegex(PATCH, r"Parallel2D && line < 192 && !GPU\.CaptureEnable")

    def test_every_state_change_entry_joins_the_helper(self):
        for fn in ("Reset", "Stop", "PreSavestate"):
            self.assertRegex(PATCH, r" void SoftRenderer::%s\(\)\n \{\n\+    JoinHelper\(\);" % fn)
        self.assertIn("+    Helper2D.Stop();", PATCH)    # the destructor

    def test_last_line_joins_because_no_sprite_call_follows(self):
        self.assertRegex(PATCH, r"if \(BSpritesLine == ~0u\)\n\+\s+Helper2D\.Wait\(\);")

    def test_sprites_of_b_ride_in_the_scanline_job(self):
        self.assertIn("Rend2D_B->DrawSprites(r->BSpritesLine)", PATCH)
        self.assertIn("if (BSpritesLine == line)", PATCH)

    def test_readme_lists_it(self):
        self.assertIn("0009-eternalos-parallel-2d", open(os.path.join(PATCHDIR, "README")).read())

    def test_applies_on_the_pinned_tree_with_the_series(self):
        src = os.environ.get("MELONDS_SRC")
        if not src or not os.path.isdir(os.path.join(src, ".git")): self.skipTest("no MELONDS_SRC melonDS checkout")
        pin = re.search(r"^commit=(\w+)", open(os.path.join(ROOT, "melonds", "PIN")).read(), re.M).group(1)
        r = subprocess.run([os.path.join(ROOT, "tools", "apply-patches.sh"), src, PATCHDIR, pin], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(os.path.isfile(os.path.join(src, "src", "Worker2D.h")))


HARNESS = r'''
#include <cstdio>
#include <cstdlib>
#include <vector>
#include <chrono>
#include <thread>
#include "Worker2D.h"
using namespace melonDS;
struct Ctx { std::vector<u32> seen; u32 sum = 0; };
static void job(void* c, u32 a, u32* b) { Ctx* x = (Ctx*)c; x->seen.push_back(a); x->sum += a; if (b) *b = a * 2; }
#define CHECK(c) do { if (!(c)) { printf("FAIL %s line %d\n", #c, __LINE__); return 1; } } while (0)
int main()
{
    Ctx c; u32 out = 0; Worker2D w;
    CHECK(!w.Running()); w.Start(); CHECK(w.Running());
    // jobs run in post order, each finished when Wait returns, its writes visible
    for (u32 i = 1; i <= 20000; i++) { w.Wait(); w.Post(job, &c, i, &out); if (i % 3 == 0) { w.Wait(); CHECK(out == i * 2); CHECK(!w.Pending()); } }
    w.Wait();
    CHECK(c.seen.size() == 20000); for (u32 i = 0; i < 20000; i++) CHECK(c.seen[i] == i + 1);
    // the helper goes to sleep when idle, and a post wakes it
    std::this_thread::sleep_for(std::chrono::milliseconds(50));
    for (u32 i = 0; i < 50; i++) { w.Post(job, &c, 7, nullptr); w.Wait(); std::this_thread::sleep_for(std::chrono::milliseconds(1)); }
    CHECK(c.seen.size() == 20050);
    w.Stop(); CHECK(!w.Running());
    w.Stop();                       // twice is fine
    w.Start(); w.Post(job, &c, 1, nullptr); w.Wait(); CHECK(c.seen.size() == 20051);
    return 0;                       // the destructor stops it
}
'''


@unittest.skipUnless(shutil.which("g++"), "no g++")
class WorkerBehaviour(unittest.TestCase):
    def test_worker2d_orders_jobs_wakes_from_sleep_and_stops(self):
        with tempfile.TemporaryDirectory() as t:
            open(os.path.join(t, "Worker2D.h"), "w").write(added_file("src/Worker2D.h"))
            open(os.path.join(t, "types.h"), "w").write("#include <cstdint>\nnamespace melonDS { typedef uint32_t u32; }\n")
            open(os.path.join(t, "h.cpp"), "w").write(HARNESS)
            b = subprocess.run(["g++", "-std=c++17", "-O1", "-pthread", "-I", t, os.path.join(t, "h.cpp"), "-o", os.path.join(t, "h")], capture_output=True, text=True)
            self.assertEqual(b.returncode, 0, b.stderr)
            r = subprocess.run([os.path.join(t, "h")], capture_output=True, text=True, timeout=60)
            self.assertEqual((r.returncode, r.stdout), (0, ""), r.stdout)


if __name__ == "__main__":
    unittest.main()
