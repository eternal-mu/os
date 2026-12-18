# Naming

The product is **EternalOS** (one word), published at eternal.mu.
One name everywhere: user-visible text, and also env vars (`ETERNALOS_*`), units, binaries, paths, namespaces, file and directory
names, test names and CI files. Nothing older is kept: no aliases, no migration, no fallback reads of an earlier name.

| thing | name |
|---|---|
| public repo | `eternal-mu/os` |
| site | `eternal.mu/os`, `/os/connect`, `/os/install`, `/os/manage`, `/os/start`, `/os/docs` |
| games drive (exFAT label) | `ETERNALOS` |
| ESP / boot FAT labels | `ETERNALESP`, `ETERNALBOOT` (FAT labels are 11 characters at most) |
| units, scripts, binaries | `eternalos-*` |
| runtime and config paths | `/run/eternalos`, `/etc/eternalos`, `/opt/eternalos`, `/usr/share/eternalos`, `/storage/eternalos` |
| env vars | `ETERNALOS_*` |
| release assets | `eternalos-source-*`, `eternalos-rgds-*` |

Fixed-width spellings (cannot hold the long name): the DS mailbox magic `ETOSMBX1` (8 bytes in guest RAM), the 3DS product code
`CTR-P-ETOS`, and the cart-title fixtures `ETERNLTEST` / `ETERNLTESTRA`.

**Guards:** `tools/rename-ids.py --check` (private tree only; the public repo is built without it and its test) fails if any earlier name is left in a file's contents or a file name (it is also the tool
that did the rename: one mapping table, contents and names, idempotent). `tools/check_user_strings.py` lists the user-visible
sources (screens, SMDH/banner titles, USB descriptors, logs, bug-report names, installer page, labels, hostname, os-release,
release asset names) and fails on a leftover earlier name there; it runs in `python3 -m unittest discover tests/unit`
(`test_user_strings.py`). Exceptions: `tools/user_strings_allow.txt` (glob, regex, reason), kept tiny.

Out of this repo: the private source repo keeps the name it has on GitHub (named only by the repo variable `SOURCE_REPO`), and
`~/.config/eternalos-secrets/` holds the release machine's private files.
