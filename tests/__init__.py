import os
import tempfile

# no test may write crash events into the real spool (a test run as root on a device image would)
os.environ.setdefault("ETERNALOS_CRASH_SPOOL", tempfile.mkdtemp(prefix="eternalos-spool-"))
