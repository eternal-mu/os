"""Puts modes/common on sys.path so sysbridge modules can `import safeio` (the one set of safe file helpers, SR-16 and SR-19 in docs/security-review.md),
from the repo, from /opt/eternalos/sysbridge and from the tests alike. Importing this module is all it does."""
import os
import sys

for _d in (os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "modes", "common"), "/opt/eternalos/modes/common"):
    if os.path.isdir(_d) and _d not in sys.path:
        sys.path.append(_d)
