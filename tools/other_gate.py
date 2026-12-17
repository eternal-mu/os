#!/usr/bin/env python3
"""The Other home is not in a default image. Other and the `other` home (docs/spikes/other-other-menu.md) are built in only when ETERNALOS_OTHER=1.

    tools/other_gate.py MODES_JSON   rewrite a staged modes.json without the `other` home, its origin and the `other` section (image/build-system.sh does this
                                    to the copy it installs, unless ETERNALOS_OTHER=1). The repo's modes.json keeps them: a device profile with the `other-home`
                                    capability (devices/deck) is the only thing that lists the home, and no image profile has it.
Importable: strip(doc) -> doc."""
import json
import sys

HOME = "other"
SECTION = "other"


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
