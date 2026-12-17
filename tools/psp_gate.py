#!/usr/bin/env python3
"""The PSP home is not in a default image. PPSSPP and the `psp` home (docs/spikes/psp-home.md) are built in only when ETERNALOS_PSP=1.

    tools/psp_gate.py MODES_JSON   rewrite a staged modes.json without the `psp` home, its origin and the `ppsspp` section (image/build-system.sh does this
                                   to the copy it installs, unless ETERNALOS_PSP=1). The repo's modes.json keeps them, for the tests and for a flagged build.
Importable: strip(doc) -> doc."""
import json
import sys

HOME = "psp"
SECTION = "ppsspp"


def strip(doc):
    out = dict(doc)
    def field(v, k):
        return v.get(k) if isinstance(v, dict) else None   # a `_note` is a string
    out["modes"] = {k: v for k, v in doc.get("modes", {}).items() if k != HOME and field(v, "emulator") != SECTION}
    out["origins"] = {k: v for k, v in doc.get("origins", {}).items() if k != HOME and field(v, "mode") != HOME}
    out.pop(SECTION, None)
    return out


if __name__ == "__main__":
    p = sys.argv[1]
    d = json.load(open(p))
    json.dump(strip(d), open(p, "w"), indent=2)
    open(p, "a").write("\n")
