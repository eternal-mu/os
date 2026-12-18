# AGENTS.md

Notes for anyone, or any coding assistant, changing EternalOS. Read the README first; this file is the short list of what to run and what not to break.

## What this is

EternalOS is a free, open source operating system for dual-screen handhelds (first target: the Anbernic RG DS). It boots into the
DS menu, the DSi Menu or the 3DS HOME Menu and runs the user's own games on melonDS, Azahar and RetroArch cores. The system image is
Debian 13 with a small session of our own: `sysbridge` (system service), `modes` (home and game switching), `settings-app`
(settings applets for 3DS, DS and DSi), and patches to the emulators.

## Layout

- `sysbridge/`, `modes/`, `usbbridge/`, `games/`, `saves/`, `themes/`, `ota/`, `music/`: the Python services and logic on the device.
- `settings-app/`, `gamescart/`, `forwarder/`, `firstboot/`: the C/C++ apps (3DS and DS/DSi builds plus shared portable code).
- `azahar/`, `melonds/`, `other/`, `ppsspp/`, `vita3k/`, `retroarch/`, `mupen64plus/`: pins, build scripts and our patches for each emulator.
- `image/`, `stage/`, `devices/`, `profiles/`: the system image, boot pieces and per-device files (`devices/rgds/` is the RG DS).
- `installer/`, `connect/`, `ci/`: the browser installer, the Connect page and the GitHub workflows.
- `licences/`: the table of every third-party component, its licence text and source.
- `tools/`: build, release and check scripts. `tests/`: unit tests, host tests and VM suites. `docs/`: design notes and user docs (`docs/user/`).

## Build and test

Run what covers the files you touched, then the unit suite before you push.

```
python3 -m unittest discover -s tests/unit            # main suite; one module: python3 -m unittest tests.unit.test_report
python3 -m unittest discover -s modes/tests           # modes and sleep logic
python3 -m unittest discover -s sysbridge/tests
python3 tools/check_user_strings.py                   # user-visible text rules
bash tests/settings-app/run.sh                        # settings app: codec, page model, generated pages, layout
bash tests/melonds/run.sh                             # melonDS patch headers, host-built
bash tests/rc-build.sh                                # the release build script, against fakes
bash tools/rc-build.sh                                # real release build of the card image and update pieces (docs/release-rgds.md)
```

VM suites (`tests/*-vm.sh`, `tests/home-cycle.sh`, `tests/e2e/virtual-handheld.sh`) boot the system image in QEMU. Set them up with
`tools/vm-ready.sh` as described in `docs/mac.md` and `docs/testing-virtual-handheld.md`. Device checks are in `devices/rgds.md`.
Regenerate generated files with their tool (`tools/gen-pages.py`), never by hand.

## Hard rules

1. No console vendor code, firmware, BIOS, keys, system titles, ROMs or dumps in the repo, in tests or in fixtures. Use homebrew we
   wrote or generated stand-ins. `python3 tools/public-repo-check.py <repo>` flags most of it.
2. Never name a commercial game, in code, tests, docs, screenshots or commit messages. Say "a DS game" or use a fixture.
3. No keys, tokens, passwords, serial numbers, addresses of private machines or personal data. Secrets come from the environment.
4. User-visible text (screens, errors, docs under `docs/user/`) is American English, short and plain, and names the whole DS family
   equally: 3DS HOME Menu, DSi Menu, DS menu. `tools/check_user_strings.py` enforces the product-name part; keep it green.
5. The product name is EternalOS, one word, everywhere a person reads it.
6. Patches to emulators keep the upstream licence of the file they touch (Azahar GPL-2.0+, melonDS GPL-3.0, and so on). Every
   third-party component gets an entry in `licences/components.toml` with its licence text, or the image build fails.
7. Tests ship in the same commit as the change. For a bug, write the failing test first and watch it fail.
8. Destructive code (delete, overwrite, cleanup, sync) gets its tests first and must fail safe on empty or unexpected input. In shell,
   guard every path variable in `rm` or `find ... -delete` (`"${dir:?}"`).
9. Do not weaken a check to make it pass. Fix the code or say why the check is wrong.
10. Commit subjects are sentence case and imperative ("Fix the lid sleep check"). One change per commit or pull request.

## Conventions

- Keep one fact in one place. If you copy a block twice, extract it.
- Logic goes out of UI code into modules with interfaces that tests can fake (time, network, files).
- Docs describe what the code does and how to build and test it. No status diaries, no names of who or what wrote a change.
- Keep scripts quiet on success and exact on failure: print the failing check and its input.
