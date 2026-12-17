"""Puts every temp dir this run makes in one private root that is removed at exit (tests/tmpsandbox.py)."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from tests import tmpsandbox  # noqa: E402

tmpsandbox.install()


class Sandbox(unittest.TestCase):
    def test_temp_files_land_in_the_sandbox(self):
        self.assertTrue(tempfile.mkdtemp().startswith(tmpsandbox.ROOT + os.sep))
