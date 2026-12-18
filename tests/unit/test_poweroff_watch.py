"""tools/poweroffwatch.py (the power-off screen's frame watcher): what each sampled frame counts as, and what the watcher does when QEMU goes away.
Found in the 2026-12-17 VM sweep: QEMU's own "Display output is not active." text counted as the logo (a run with no power-off screen at all passed),
a reboot's next UEFI boot counted as console text, and the watcher died with a broken pipe when QEMU exited at power-off, writing nothing."""
import importlib.util
import os
import sys
import tempfile
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
spec = importlib.util.spec_from_file_location("poweroffwatch", os.path.join(ROOT, "tools/poweroffwatch.py"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
pw = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pw)

W, H = 640, 480


def frame(fill=(12, 12, 16), boxes=()):
    """A P6 frame: a fill colour and (x0, y0, x1, y1, rgb) boxes."""
    px = bytearray(bytes(fill) * (W * H))
    for x0, y0, x1, y1, rgb in boxes:
        for y in range(y0, y1):
            px[(y * W + x0) * 3:(y * W + x1) * 3] = bytes(rgb) * (x1 - x0)
    return b"P6\n%d %d\n255\n" % (W, H) + bytes(px)


class Classify(unittest.TestCase):
    def test_centred_logo_is_logo(self):
        self.assertEqual(pw.classify(frame(boxes=[(290, 200, 350, 260, (150, 90, 255))])), "logo")

    def test_black_is_black(self):
        self.assertEqual(pw.classify(frame(fill=(0, 0, 0))), "black")

    def test_text_at_the_top_left_is_text(self):
        self.assertEqual(pw.classify(frame(boxes=[(5, 5, 200, 20, (220, 220, 220))])), "TEXT")

    def test_qemu_display_off_notice_is_not_the_logo(self):
        """QEMU draws "Display output is not active." in VGA grey (170,170,170), centred, when the guest turns a head off. It is not our logo."""
        self.assertEqual(pw.classify(frame(fill=(0, 0, 0), boxes=[(205, 230, 345, 238, (170, 170, 170))])), "off")

    def test_a_dimmed_logo_is_still_the_logo(self):
        self.assertEqual(pw.classify(frame(boxes=[(290, 200, 350, 260, (170, 168, 177))])), "logo")

    def test_desktop_is_desktop(self):
        self.assertEqual(pw.classify(frame(fill=(240, 240, 240))), "desktop")


class FakeQ:
    """QMP stand-in. Dump n writes frames[min(n, last)]. At dump `until` the real client would have read `event` (RESET, SHUTDOWN) off the socket;
    with no event, QEMU is gone by then (it exits at power-off) and the socket resets."""
    def __init__(self, frames, until, event=None):
        self.frames, self.until, self.event, self.n = frames, until, event, 0
        self.events = []

    def cmd(self, name, **args):
        if self.n == self.until:
            if not self.event:
                raise ConnectionResetError(104, "Connection reset by peer")
            self.events.append({"event": self.event})
        with open(args["filename"], "wb") as f:
            f.write(self.frames[min(self.n, len(self.frames) - 1)])
        self.n += 1
        return {"return": {}}


class Watch(unittest.TestCase):
    def run_watch(self, q, **kw):
        with tempfile.TemporaryDirectory() as out:
            rc = pw.watch(q, out, dur=kw.get("dur", 2), step=0, clock=kw.get("clock"), sleep=lambda s: None)
            return rc, open(os.path.join(out, "classes.txt")).read()

    def test_qemu_exiting_at_power_off_ends_the_run_and_still_reports(self):
        logo = frame(boxes=[(290, 200, 350, 260, (150, 90, 255))])
        ticks = iter(i * 0.01 for i in range(10000))
        rc, classes = self.run_watch(FakeQ([frame(fill=(240, 240, 240)), logo], until=6), clock=lambda: next(ticks))
        self.assertEqual(rc, 0)
        self.assertIn("logo", classes)

    def test_a_run_that_only_saw_the_off_notice_fails(self):
        off = frame(fill=(0, 0, 0), boxes=[(205, 230, 345, 238, (170, 170, 170))])
        ticks = iter(i * 0.01 for i in range(10000))
        rc, _ = self.run_watch(FakeQ([off], until=6), clock=lambda: next(ticks))
        self.assertEqual(rc, 1)

    def test_firmware_text_after_a_reset_is_not_ours(self):
        """After the guest resets (reboot) the next thing on screen is UEFI/GRUB: sampling stops at the RESET event."""
        logo = frame(boxes=[(290, 200, 350, 260, (150, 90, 255))])
        text = frame(boxes=[(5, 5, 200, 20, (220, 220, 220))])
        ticks = iter(i * 0.01 for i in range(10000))
        rc, classes = self.run_watch(FakeQ([logo, logo, logo, text, text], until=3, event="RESET"), clock=lambda: next(ticks))
        self.assertEqual(rc, 0)
        self.assertNotIn("TEXT", classes)


class FinalFrame(unittest.TestCase):
    def test_the_frame_after_a_shutdown_event_is_kept_and_is_the_last(self):
        """With QEMU kept after power-off (-no-shutdown) the last frame is what the panel holds until power is cut: sample it, then stop (the round the event arrived in finishes first)."""
        logo = frame(boxes=[(290, 200, 350, 260, (150, 90, 255))])
        black = frame(fill=(0, 0, 0))
        ticks = iter(i * 0.01 for i in range(10000))
        with tempfile.TemporaryDirectory() as out:
            rc = pw.watch(FakeQ([logo, logo, logo, black, black, black, logo, logo], until=3, event="SHUTDOWN"), out, dur=2, step=0, clock=lambda: next(ticks), sleep=lambda s: None)
            rows = [l.split()[2] for l in open(os.path.join(out, "classes.txt")).read().splitlines()]
        self.assertEqual(rc, 0)
        self.assertEqual(rows[-2:], ["black", "black"])           # both heads' last frame, taken after the event
        self.assertEqual(len(rows), 6)                           # the round the event came in, then one more round of both heads


if __name__ == "__main__":
    unittest.main()
