import atexit
import os
import shutil
import tempfile

# no test may write crash events into the real spool (a test run as root on a device image would)
if "ETERNALOS_CRASH_SPOOL" not in os.environ:
    _spool = tempfile.mkdtemp(prefix="eternalos-spool-")
    os.environ["ETERNALOS_CRASH_SPOOL"] = _spool
    atexit.register(shutil.rmtree, _spool, ignore_errors=True)
