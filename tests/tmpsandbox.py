"""One private temp root per test process, removed at exit, so no test leaves dirs in /tmp.
Every tempfile call (mkdtemp, mkstemp, NamedTemporaryFile) and every child process (TMPDIR) lands inside it.
Imported by test_000_tmp_sandbox.py in each test tree (discovery loads it first)."""
import atexit
import os
import shutil
import tempfile

ROOT = None


def install():
    global ROOT
    if ROOT is None:
        ROOT = tempfile.mkdtemp(prefix="eternalos-test-")
        os.environ["TMPDIR"] = ROOT
        tempfile.tempdir = ROOT
        atexit.register(shutil.rmtree, ROOT, ignore_errors=True)
    return ROOT
