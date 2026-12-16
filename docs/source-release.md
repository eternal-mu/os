# GPL source release tooling

Checklist row 8 of `docs/release-rgds.md`; the plan and the legal reasoning are `docs/rgds-card-boot.md` section 3. Status: **tooling done,
publish pending.** Nothing is uploaded and no repo or release is created by this tool.

## Run

```
tools/source-release.py build --version 0.1.0-beta1 --out DIR [--cache DIR] [--offline] [--dry-run] [--strict]
```

- `--dry-run` lists every source with its pin and fetches or writes nothing (`--out` not needed).
- `--cache DIR` keeps downloads between runs (keep it outside the repo); with `--offline` the build runs from the cache only and fails on a
  missing file or a sha256 mismatch. Without `--cache` a temp dir is used and deleted.
- `--strict` also fails on sources with no sha256 (today the Debian packages, see below).
- Refuses an existing `DIR/eternalos-source-<version>/` (never overwrites).

Output `DIR/eternalos-source-<version>/`: `upstream/` (pinned tarballs, sha256 verified; Azahar, melonDS and ewdb as `tar.gz` of the git commit),
`ours/` (our patches, configs and build scripts at their repo paths), `debian/` (package lists + `fetch.sh`), `SOURCES.md` (what, where, how
to rebuild), `sha256sums` (`sha256sum -c`), `manifest.json`.

## Where the pins come from (one fact, one place)

| Source | Read from |
|---|---|
| kernel, mali_kbase, U-Boot tarballs; ROCKNIX text files | `devices/rgds/card/pins.txt`, `rocknix-files.txt` (the `pins` of the component in `licences/components.toml`) |
| Azahar, melonDS, ewdb | `azahar/PIN`, `melonds/PIN`, `third_party/ewdb/PIN` (git commit) |
| Our patches, configs, scripts | repo paths listed in `licences/source-pins.toml` |
| Debian GPL/LGPL packages | the packages `image/packages.txt` and `licences/runtime-packages.txt` that a `debian = true` GPL component claims |

`licences/source-pins.toml` only adds what the tables above lack. **Adding a GPL/LGPL component to `components.toml` without a source fails
`tests/unit/test_source_release.py`** and the tool. Non-GPL components are not required; proprietary pins (libmali, the Rockchip blob, Realtek
firmware) are never bundled.

## Guards

Every file under `ours/` goes through the release guards of `ota/publish.py` (forbidden Nintendo/key file names, private key material); a hit
fails the build and no bundle is written. Upstream trees are as published and not scanned by name (the kernel has a `nand` directory).

## Known gaps

- **Debian sources have no sha256**: the bundle lists the packages and `debian/fetch.sh` runs `apt-get source` for the release's suite.
  Pinning needs a snapshot.debian.org date recorded at image build time (`image/build-system.sh`); not done.
- `kernel.config.card` (the final `.config`) is produced by the card build, not in the repo; its recipe is `kernel.sh` plus the pinned files.
- Azahar's tag is pinned in `azahar/PIN` and again in `host/mac/build.sh` (`--branch 2127.1.1`); change both.

## On release (not decided)

Where the bundle goes (a GitHub release asset next to the image, or the R2 layout of section 3) is Kyle's later call. Until then the tool only
writes a local directory.
