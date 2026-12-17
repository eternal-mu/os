# Contributing

EternalOS is licensed GPL-3.0-or-later (see `LICENSE`). By sending a change you agree it can be distributed under that licence.

## Before you start

For anything bigger than a small fix, open an issue first so we can agree on the approach.

## Never include

- Nintendo files of any kind: BIOS, firmware, keys, system titles, ROMs, or dumps.
- Game names, in code, tests, docs, screenshots or commit messages. Use "a 3DS game", "a DS game", or a test fixture.
- Keys, tokens or personal data.

`python3 tools/public-repo-check.py <repo>` flags most of this (`docs/history-audit.md`).

## Build

See the [README](README.md#build-and-develop) for where everything lives. The card image and update pieces build with `tools/rc-build.sh` (`docs/release-rgds.md`, `docs/ci.md`). Device notes are in `docs/dev.md` and `devices/rgds.md`.

## Test

Run the unit tests before you push:

```
python3 -m unittest discover -s tests/unit
python3 tools/check_user_strings.py
```

Write the failing test first for a bug fix or a new piece of logic, and put the test in the same commit as the change.

## Commits and pull requests

- Commit subjects are sentence case and imperative: "Fix the lid sleep check", not "fixed lid sleep" or "Fix: Lid Sleep".
- One change per pull request, with a few lines on what and why.
- Words users see (menus, errors, docs) are American English. Name the whole DS family equally: 3DS HOME Menu, DSi Menu, DS menu.
