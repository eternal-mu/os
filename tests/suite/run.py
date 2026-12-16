#!/usr/bin/env python3
"""DS OS integration suite. usage: tests/suite/run.py --backend vm|device|host [--area A ...] [--id PREFIX ...] [--soak] [--list] [--no-write]
Writes results/<backend>-<date>.json + .md and prints a one-line total. Exit 0 always when the run completed (red tests are the benchmark);
exit 2 only on a harness-level error. --fail-on-red makes failing tests exit 1."""
import argparse, os, sys, time
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
from tests.suite import core  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--backend", required=True); ap.add_argument("--area", action="append"); ap.add_argument("--id", action="append")
    ap.add_argument("--soak", action="store_true", help="include the 2-hour soak (ETERNALOS_SOAK_SECONDS shortens it)")
    ap.add_argument("--list", action="store_true"); ap.add_argument("--no-write", action="store_true"); ap.add_argument("--fail-on-red", action="store_true")
    a = ap.parse_args()
    from tests.suite import cases  # noqa: F401
    if a.list:
        for c in core.TESTS:
            print("%-9s %-34s %s%s" % (c["area"], c["id"], c["title"], "  [opt-in --%s]" % c["opt_in"] if c["opt_in"] else ""))
        return 0
    t = core.get_target(a.backend); t0 = time.time()
    try:
        rows = core.run_all(t, a.area, a.id, ["soak"] if a.soak else [])
    finally:
        try:
            t.shutdown()
        except Exception as e:
            print("shutdown: %s" % e, file=sys.stderr)
    wall = time.time() - t0
    if not a.no_write:
        print("results:", core.write_results(a.backend, rows, wall))
    print("%s: %s in %ds" % (a.backend, core.total(rows), wall))
    return 1 if a.fail_on_red and any(r["status"] == "fail" for r in rows) else 0


if __name__ == "__main__":
    sys.exit(main())
