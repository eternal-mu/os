#!/usr/bin/env python3
"""Write /etc/eternalos/report.json (the bug-report endpoint) for the image build. The project URL and its anon key are public client config but
not repo content: they come from the environment (CI: Actions variables) or ~/.config/eternalos-secrets/report.env.

  ETERNALOS_REPORT_URL=https://<project>.supabase.co  ETERNALOS_REPORT_ANON_KEY=<anon key>
  gen-report-config.py OUT_FILE [--require]

Missing values: warn and write {"url": "", "key": ""} (the client then refuses to upload); --require exits 3 and writes nothing (release builds)."""
import json, os, sys

NAMES = ("ETERNALOS_REPORT_URL", "ETERNALOS_REPORT_ANON_KEY")


def private_file():
    out = {}
    try:
        for line in open(os.path.expanduser("~/.config/eternalos-secrets/report.env")):
            k, sep, v = line.strip().partition("=")
            if sep and not k.startswith("#"):
                out[k.strip()] = v.strip().strip("'\"")
    except OSError:
        pass
    return out


def main(argv):
    args = [a for a in argv if not a.startswith("--")]
    if len(args) != 1:
        print(__doc__, file=sys.stderr); return 2
    f = private_file()
    url, key = (os.environ.get(n) or f.get(n) or "" for n in NAMES)
    if url and not url.startswith("https://"):
        print("gen-report-config: ETERNALOS_REPORT_URL must be https://", file=sys.stderr); return 3
    if not (url and key):
        print("gen-report-config: ETERNALOS_REPORT_URL / ETERNALOS_REPORT_ANON_KEY not set: bug reports will not upload from this image", file=sys.stderr)
        if "--require" in argv:
            return 3
        url = key = ""
    os.makedirs(os.path.dirname(os.path.abspath(args[0])), exist_ok=True)
    with open(args[0], "w") as o:
        json.dump({"url": url, "key": key}, o)
        o.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
