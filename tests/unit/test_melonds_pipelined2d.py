"""melonDS patch 0010: both engines of the soft 2D renderer render on helper threads, up to Worker2D::Depth scanlines behind the emulation thread
(DSi Menu heavy scene, RG DS, docs/performance.md section 8). Pinned here: what must be snapshotted per line, what must join the helpers, which lines stay
serial, and the helper ring's own behaviour (built and run natively from Worker2D.h as the two patches leave it; needs git and g++, skipped without)."""
import os, re, shutil, subprocess, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.join(HERE, "..", "..")
PATCHDIR = os.path.join(ROOT, "melonds", "patches")
P9 = os.path.join(PATCHDIR, "0009-eternalos-parallel-2d.patch")
P10 = os.path.join(PATCHDIR, "0010-eternalos-pipelined-2d.patch")
PATCH = open(P10).read()


def file_diff(name):
    m = re.search(r"^diff --git a/%s b/%s\n(.*?)(?=^diff --git|\Z)" % ((re.escape(name),) * 2), PATCH, re.M | re.S)
    return m.group(1)


class Wiring(unittest.TestCase):
    def test_env_switch_and_core_count_guard(self):
        self.assertIn('getenv("ETERNALOS_MELONDS_2D_THREAD")', PATCH)
        self.assertRegex(PATCH, r"hardware_concurrency\(\) >= 4")     # emulation thread + two helpers + the frontend

    def test_capture_and_live_state_display_modes_stay_serial(self):
        self.assertRegex(PATCH, r"Parallel2D && line < 192 && !GPU\.CaptureEnable &&\n\+\s+\(\(\(GPU\.GPU2D_A\.DispCnt >> 16\) & 3\) < 2\) && \(GPU\.GPU2D_B\.DispCnt & \(1<<16\)\)")

    def test_every_line_is_snapshotted_for_both_engines_before_the_post(self):
        s = file_diff("src/GPU_Soft.cpp")
        self.assertRegex(s, r"Helper2D\[e\]\.Reserve\(\);")
        self.assertRegex(s, r"SyncVRAM\(&SoftRenderer::DrainHelpers, this\);\n\+\s+Soft2D\[e\]->Take\(j\.Snap\);")
        self.assertRegex(s, r"Helper2D\[e\]\.Post\(&SoftRenderer::RunJob, &j\);")
        self.assertIn("e->Load(j->Snap);", s)                # the helper draws from the snapshot, never the live registers

    def test_job_carries_the_state_that_changes_between_lines(self):
        h = file_diff("src/GPU_Soft.h")
        for field in ("u32\\* Dst;", "u32 DispCnt;", "u16 Bright;", "bool ScreensOn;", "SoftRenderer2D::Snapshot Snap;", "u32 SpriteLine;"):
            self.assertRegex(h, r"\+\s+" + field)

    def test_helpers_are_joined_where_shared_state_is_reused(self):
        s = file_diff("src/GPU_Soft.cpp")
        for fn in ("Reset", "Stop", "PreSavestate"):
            self.assertRegex(s, r"void SoftRenderer::%s\(\)\n \{\n-    JoinHelper\(\);\n\+    JoinHelpers\(\);" % fn)
        self.assertIn("+    Helper2D[0].Stop();\n+    Helper2D[1].Stop();", s)    # the destructor
        h = file_diff("src/GPU_Soft.h")
        for fn in ("Start3DRendering", "Finish3DRendering", "Restart3DRendering", "SwapBuffers"):
            self.assertRegex(h, r"\+\s+void %s\(\) override \{ JoinHelpers\(\);" % fn)

    def test_serial_paths_join_first_and_prepare_the_snapshot(self):
        s = file_diff("src/GPU_Soft.cpp")
        self.assertRegex(s, r"JoinHelpers\(\);\n\+\s+SpritesPostedLine = ~0u;")
        self.assertRegex(s, r"JoinHelpers\(\);\n\+\s+Rend2D_A->Prepare\(\);\n\+\s+Rend2D_A->DrawSprites\(line\);")
        self.assertRegex(s, r"\+\s+Rend2D_A->Prepare\(\);\n\s+Rend2D_A->DrawScanline\(line\);")

    def test_vram_copies_drain_the_helpers_when_they_change(self):
        c = file_diff("src/GPU2D_Soft.cpp")
        self.assertRegex(c, r"if \(drain && \(objDirty\.Begin\(\) != objDirty\.End\(\)")
        self.assertIn("drain(ctx);", c)
        # the flat copies are made on the emulation thread only, never from DrawScanline/DrawSprites
        body = "\n".join(l[1:] for l in c.splitlines() if l.startswith("-"))
        self.assertIn("MakeVRAMFlat_ABGCoherent", body)
        self.assertNotRegex("\n".join(l for l in c.splitlines() if l.startswith(" ")), r"MakeVRAMFlat_")

    def test_register_run_must_fit_the_snapshot(self):
        self.assertIn("if (gpu2D.RegsSize() > GPU2D::RegsMax) abort();", PATCH)
        self.assertIn("RegsMax = 256", PATCH)

    def test_only_the_engines_own_palette_and_oam_half_is_copied(self):
        c = file_diff("src/GPU2D_Soft.cpp")
        self.assertIn("memcpy(s.Pal + off, (const u8*)GPU.Palette + off, 0x400);", c)
        self.assertIn("memcpy(s.OAM + off, (const u8*)GPU.OAM + off, 0x400);", c)

    def test_renderer_reads_no_live_palette_oam_or_registers(self):
        c = file_diff("src/GPU2D_Soft.cpp")
        kept = "\n".join(l[1:] for l in c.splitlines() if l.startswith("+") or l.startswith(" "))
        body = kept[kept.index("void SoftRenderer2D::DrawScanline(u32 line)"):]
        self.assertNotRegex(body, r"GPU2D\.")
        self.assertNotRegex(body, r"GPU\.(Palette|OAM)\b")

    def test_readme_lists_it(self):
        self.assertIn("0010-eternalos-pipelined-2d", open(os.path.join(PATCHDIR, "README")).read())

    def test_applies_on_the_pinned_tree_with_the_series(self):
        src = os.environ.get("MELONDS_SRC")
        if not src or not os.path.isdir(os.path.join(src, ".git")): self.skipTest("no MELONDS_SRC melonDS checkout")
        pin = re.search(r"^commit=(\w+)", open(os.path.join(ROOT, "melonds", "PIN")).read(), re.M).group(1)
        r = subprocess.run([os.path.join(ROOT, "tools", "apply-patches.sh"), src, PATCHDIR, pin], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("applied: 0010-eternalos-pipelined-2d.patch", r.stdout)


HARNESS = r'''
#include <cstdio>
#include <atomic>
#include <vector>
#include <chrono>
#include <thread>
#include "Worker2D.h"
using namespace melonDS;
#define CHECK(c) do { if (!(c)) { printf("FAIL %s line %d\n", #c, __LINE__); return 1; } } while (0)

struct Payload { u32 Seq; };
static Payload Slots[Worker2D::Depth];
static std::vector<u32> Seen;
static std::atomic<bool> Gate {true};
static void job(void*) {}
static void run(void* ctx) { while (!Gate.load()) std::this_thread::yield(); Seen.push_back(((Payload*)ctx)->Seq); }

static void post(Worker2D& w, u32 seq)
{
    u32 s = w.Reserve(); Slots[s].Seq = seq; w.Post(&run, &Slots[s]);
}

int main()
{
    Worker2D w;
    CHECK(!w.Running()); w.Start(); CHECK(w.Running());
    // many jobs queued without waiting run in post order, and Wait returns with all of them done and visible
    for (u32 i = 1; i <= 20000; i++) post(w, i);
    w.Wait(); CHECK(!w.Pending());
    CHECK(Seen.size() == 20000); for (u32 i = 0; i < 20000; i++) CHECK(Seen[i] == i + 1);

    // the ring holds Depth jobs: filling it does not block, the next Reserve does until a job finishes
    Seen.clear(); Gate = false;
    for (u32 i = 1; i <= Worker2D::Depth; i++) post(w, i);
    std::atomic<bool> got {false};
    std::thread t([&] { u32 s = w.Reserve(); Slots[s].Seq = 99; w.Post(&run, &Slots[s]); got = true; });
    std::this_thread::sleep_for(std::chrono::milliseconds(80));
    CHECK(!got.load());                                    // full ring: the producer waits
    CHECK(w.Pending());
    Gate = true; t.join(); w.Wait();
    CHECK(got.load()); CHECK(Seen.size() == Worker2D::Depth + 1);
    for (u32 i = 0; i < Worker2D::Depth; i++) CHECK(Seen[i] == i + 1);
    CHECK(Seen.back() == 99);

    // the helper goes to sleep when idle, and a post wakes it
    std::this_thread::sleep_for(std::chrono::milliseconds(50));
    Seen.clear();
    for (u32 i = 0; i < 50; i++) { post(w, i); w.Wait(); std::this_thread::sleep_for(std::chrono::milliseconds(1)); }
    CHECK(Seen.size() == 50);
    w.Stop(); CHECK(!w.Running());
    w.Stop();                       // twice is fine
    Seen.clear(); w.Start(); post(w, 7); w.Wait(); CHECK(Seen.size() == 1);
    return 0;                       // the destructor stops it
}
'''


@unittest.skipUnless(shutil.which("g++") and shutil.which("git"), "no g++ or git")
class WorkerBehaviour(unittest.TestCase):
    def test_worker2d_ring_orders_jobs_blocks_when_full_wakes_from_sleep_and_stops(self):
        with tempfile.TemporaryDirectory() as t:
            for p in (P9, P10):
                r = subprocess.run(["git", "apply", "--include=src/Worker2D.h", p], cwd=t, capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, r.stderr)
            open(os.path.join(t, "types.h"), "w").write("#include <cstdint>\nnamespace melonDS { typedef uint32_t u32; }\n")
            open(os.path.join(t, "h.cpp"), "w").write(HARNESS)
            b = subprocess.run(["g++", "-std=c++17", "-O1", "-pthread", "-I", os.path.join(t, "src"), "-I", t, os.path.join(t, "h.cpp"), "-o", os.path.join(t, "h")], capture_output=True, text=True)
            self.assertEqual(b.returncode, 0, b.stderr)
            r = subprocess.run([os.path.join(t, "h")], capture_output=True, text=True, timeout=60)
            self.assertEqual((r.returncode, r.stdout), (0, ""), r.stdout)


if __name__ == "__main__":
    unittest.main()
