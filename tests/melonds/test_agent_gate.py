"""The keeper (modes/common/agent.py) leaves beats and app.poll to the patched melonDS and only stands in for a stock one.
python3 -m unittest discover -s tests/melonds"""
import json, os, sys, tempfile, time, unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "modes", "common"))
import agent, runtime


class Gate(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(); self.old = runtime.RUN; runtime.RUN = self.d
        self.p = mock.patch.object(runtime, "pids", return_value=[4242]); self.p.start()
    def tearDown(self):
        self.p.stop(); runtime.RUN = self.old
        for f in os.listdir(self.d): os.unlink(os.path.join(self.d, f))
        os.rmdir(self.d)
    def status(self, **kw):
        with open(os.path.join(self.d, "melonds-status.json"), "w") as f: json.dump(dict({"pid": 4242, "ts": time.time() * 1000}, **kw), f)

    def test_no_file_means_stock_melonds(self): self.assertIsNone(agent.patched())
    def test_fresh_file_of_a_running_melonds(self): self.status(); self.assertEqual(agent.patched()["pid"], 4242)
    def test_stale_file(self): self.status(ts=time.time() * 1000 - 9000); self.assertIsNone(agent.patched())
    def test_other_pid(self): self.status(pid=1); self.assertIsNone(agent.patched())
    def test_corrupt_file(self):
        open(os.path.join(self.d, "melonds-status.json"), "w").write("{"); self.assertIsNone(agent.patched())

    def test_beat_standin_only_for_stock(self):
        a = agent.Agent(storage=self.d)
        with mock.patch.object(runtime, "alive", return_value=True), mock.patch.object(agent.sbclient, "call") as call:
            a.beat(); self.assertEqual(call.call_count, 1)             # stock: the stand-in beats
            a.last_beat = 0; self.status(); a.beat(); self.assertEqual(call.call_count, 1)   # patched: silent, the emulator beats
    def test_sleep_poll_off_when_patched(self):
        a = agent.Agent(storage=self.d)
        with mock.patch.object(agent.sbclient, "call") as call:
            self.status(); a.sleep_poll(); call.assert_not_called()


if __name__ == "__main__": unittest.main()
