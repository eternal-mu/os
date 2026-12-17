"""A full card (ENOSPC) in the middle of an atomic write leaves the old file whole and no .tmp behind to eat the space that is left."""
import errno, os, shutil, sys, tempfile, unittest
from unittest import mock
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "common"))
import twilight as tw, wfc  # noqa: E402


def full(*a, **k):
    raise OSError(errno.ENOSPC, "No space left on device")


class FullCard(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def left(self):
        return sorted(os.listdir(self.d))

    def test_twilight_atomic_copy_leaves_no_tmp(self):
        src, dst = self.d + "/src", self.d + "/dst"
        open(src, "wb").write(b"new"); open(dst, "wb").write(b"old")
        def partial(s, t, **k):
            open(t, "wb").write(b"ne"); full()
        with mock.patch.object(tw.shutil, "copyfile", partial):
            with self.assertRaises(OSError): tw._atomic_copy(src, dst)
        self.assertEqual(open(dst, "rb").read(), b"old")
        self.assertEqual(self.left(), ["dst", "src"])

    def test_wfc_write_leaves_no_tmp(self):
        p = self.d + "/w.bin"; open(p, "wb").write(b"old")
        with mock.patch.object(wfc.os, "replace", full):
            with self.assertRaises(OSError): wfc._write(p, b"new")
        self.assertEqual(open(p, "rb").read(), b"old")
        self.assertEqual(self.left(), ["w.bin"])


if __name__ == "__main__":
    unittest.main()
