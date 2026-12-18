#!/usr/bin/env python3
"""The device gate for the PSP and Other homes and for DSperate (the DSi home's second backend). Which homes an image offers is decided by the device: devices/<dev>/device.json `capabilities` lists `psp-home`
and `other-home` for a device that has the speed for them. The RG DS lists `psp-home` (one line in its file, the switch) and not `other-home` (too slow): its image has the PSP home and PPSSPP and no Other home, origin, section or Other.
A top-level section with its own `requires` (`dsperate`: `dsperate-dsi`, the RG DS lists it) is dropped the same way, and the staged file then has no DSperate at all.

    tools/home_gate.py MODES_JSON DEVICE_JSON   rewrite a staged modes.json without every home whose `requires` the device does not list, its origins and its
                                                emulator section (the one no other home uses), then print the sections of gated homes that stay on one line
                                                (`ppsspp`, `other`, `dsperate`): image/build-system.sh installs PPSSPP, Other and DSperate only for those. A missing or unreadable DEVICE_JSON
                                                offers nothing. The repo's modes.json keeps everything, for the tests and the devices that list the homes.
Importable: capabilities(path) -> set, strip(doc, caps) -> doc, gated_sections(doc) -> [name]."""
import json
import sys


def capabilities(path):
    try:
        caps = json.load(open(path)).get("capabilities")
    except (OSError, ValueError, AttributeError):
        return set()
    return {c for c in caps if isinstance(c, str)} if isinstance(caps, list) else set()


def _offered(m, caps):
    req = m.get("requires") if isinstance(m, dict) else None
    return all(c in caps for c in req) if isinstance(req, list) else True


def strip(doc, caps):
    out = dict(doc)
    modes = doc.get("modes", {})
    gone = {k for k, m in modes.items() if not _offered(m, caps)}
    out["modes"] = {k: m for k, m in modes.items() if k not in gone}
    out["origins"] = {k: o for k, o in doc.get("origins", {}).items() if k not in gone and not (isinstance(o, dict) and o.get("mode") in gone)}
    used = {m.get("emulator") for m in out["modes"].values() if isinstance(m, dict)}
    for k in gone:
        e = modes[k].get("emulator") if isinstance(modes[k], dict) else None
        if e and e not in used:
            out.pop(e, None)
    for k, v in doc.items():     # a section gated on its own (`dsperate`), not through a home
        if k != "modes" and isinstance(v, dict) and not _offered(v, caps):
            out.pop(k, None)
    return out


def gated_sections(doc):
    own = {k for k, v in doc.items() if k != "modes" and isinstance(v, dict) and v.get("requires")}
    return sorted({m["emulator"] for m in doc.get("modes", {}).values() if isinstance(m, dict) and m.get("requires") and m.get("emulator") in doc} | own)


if __name__ == "__main__":
    p = sys.argv[1]
    d = strip(json.load(open(p)), capabilities(sys.argv[2]))
    json.dump(d, open(p, "w"), indent=2)
    open(p, "a").write("\n")
    print(" ".join(gated_sections(d)))
