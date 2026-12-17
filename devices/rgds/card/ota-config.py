#!/usr/bin/env python3
"""ota-config.py BASE.json BOOTCTL.json OUT.json: the standalone card's /etc/eternalos/ota.json = devices/rgds/ota.json (channels, keys, release file:
one copy for both RG DS builds) with its `bootctl` replaced by the card's A/B block (card/bootctl.json). Refuses anything that would leave a card
that cannot install: a bootctl that is not `uboot` with all four slot targets and the esp."""
import json
import sys

SLOT_KEYS = {f"{k}_{s}" for k in ("system", "boot") for s in "ab"}


def merge(base, bootctl):
    if bootctl.get("type") != "uboot" or set(bootctl.get("targets", {})) != SLOT_KEYS or not bootctl.get("esp"):
        raise SystemExit("ota-config: card bootctl must be type uboot with system_a/b, boot_a/b targets and an esp")
    out = {k: v for k, v in base.items() if not k.startswith("_")}
    out["bootctl"] = bootctl
    return out


if __name__ == "__main__":
    if len(sys.argv) != 4:
        raise SystemExit(__doc__)
    base, bc, dst = sys.argv[1:]
    with open(dst, "w") as f:
        json.dump(merge(json.load(open(base)), json.load(open(bc))), f, indent=2); f.write("\n")
