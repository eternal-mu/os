# GPL source release tooling

Checklist row 8 of `docs/release-rgds.md`; the plan and the legal reasoning are `docs/rgds-card-boot.md` section 3. Status: **tooling done (`--strict` passes), publish pending.** Nothing is uploaded and no repo or release is created by this tool.

## Run

```
tools/source-release.py build --version 0.1.0-beta1 --out DIR --image-packages out/system-arm64.img.dpkg-status --kernel-config out/rgds-card/kernel.config.card [--cache DIR] [--offline] [--dry-run] [--strict]
```

- `--dry-run` lists every source with its pin and fetches or writes nothing (`--out` not needed).
- `--cache DIR` keeps downloads between runs (keep it outside the repo); with `--offline` the build runs from the cache only and fails on a
  missing file or a sha256 mismatch. Without `--cache` a temp dir is used and deleted.
- `--image-packages` is the dpkg status of the system image (`image/build-system.sh` writes it beside the image as `system-ARCH.img.dpkg-status`); it pins the Debian sources (below).
- `--kernel-config` is the card build's final `.config` (`devices/rgds/card/sources.sh` copies it to `out/rgds-card/kernel.config.card`).
- `--strict` also fails on sources with no sha256 (the Debian packages when `--image-packages` is missing) and on a missing `--kernel-config`. The release pipeline runs with `--strict`.
- Refuses an existing `DIR/eternalos-source-<version>/` (never overwrites).

Output `DIR/eternalos-source-<version>/`: `upstream/` (pinned tarballs, sha256 verified; Azahar, melonDS and ewdb as `tar.gz` of the git commit),
`ours/` (our patches, configs and build scripts at their repo paths), `debian/` (package lists per component, `sources/` with every source package, `sources.txt`), `SOURCES.md` (what, where, how
to rebuild), `sha256sums` (`sha256sum -c`), `manifest.json`.

## Where the pins come from (one fact, one place)

| Source | Read from |
|---|---|
| kernel, mali_kbase, U-Boot tarballs; ROCKNIX text files | `devices/rgds/card/pins.txt`, `rocknix-files.txt` (the `pins` of the component in `licences/components.toml`) |
| Azahar, melonDS, ewdb | `azahar/PIN`, `melonds/PIN`, `third_party/ewdb/PIN` (git commit) |
| Our patches, configs, scripts | repo paths listed in `licences/source-pins.toml` |
| Debian sources (all of them, GPL or not) | the image's own dpkg status (`--image-packages`), resolved at the snapshot in `image/debian-snapshot` |
| Debian snapshot timestamp | `image/debian-snapshot` (`image/build-system.sh` installs from `snapshot.debian.org/archive/debian/<it>/`; the tool fetches sources there) |
| Azahar tag and commit | `azahar/PIN` only (`host/mac/build.sh` sources it) |
| `kernel.config.card` | the card build's output (`out/rgds-card/`), passed with `--kernel-config`; lands at `ours/devices/rgds/card/kernel.config.card` |

`licences/source-pins.toml` only adds what the tables above lack. **Adding a GPL/LGPL component to `components.toml` without a source fails
`tests/unit/test_source_release.py`** and the tool. Non-GPL components are not required; proprietary pins (libmali, the Rockchip blob, Realtek
firmware) are never bundled.

## Release assets: numbered parts

GitHub refuses a release asset over 2 GiB and the strict bundle (every Debian source package of the image) passes that. The release therefore ships the bundle as
parts, which are **one** `eternalos-source-<v>.tar.xz` cut into pieces (not several archives: one `tar | xz` on our side and a plain `cat` on the user's, whatever the size, and
no partitioning of the tree by size):

```
tools/source-release.py split  --archive eternalos-source-<v>.tar.xz --version <v> --out DIR [--max-part-bytes N]   # default 1.9 GiB; refuses 0 and anything over GitHub's limit
tools/source-release.py verify DIR [--deep]
```

`DIR` gets `eternalos-source-<v>.tar.xz.001`, `.002` ..., one `SOURCES.sha256` (`sha256sum -c` format, a line per part) and `eternalos-source-<v>.README.txt` (check with
`sha256sum -c SOURCES.sha256`, rebuild with `cat eternalos-source-<v>.tar.xz.* > eternalos-source-<v>.tar.xz`, unpack with `tar -xJf`). A single part is still `.001`. `verify` fails on a missing,
truncated, corrupted, unlisted or renumbered part; `--deep` also reads the parts as one xz tar. CI (`ci/github/release.yml`, `source` and `publish` jobs) and `tools/rc-build.sh publish`
(parts found in the stage) upload every part, `SOURCES.sha256` and the README as extra assets and verify the parts again before and after upload.

## Guards

Every file under `ours/` goes through the release guards of `ota/publish.py` (forbidden Nintendo/key file names, private key material); a hit
fails the build and no bundle is written. Upstream trees are as published and not scanned by name (the kernel has a `nand` directory).

## Debian sources

The image installs from one snapshot (`image/debian-snapshot`), so each binary has exactly one source package version. The tool reads the image's
dpkg status, maps every installed binary to its source package and version (the `Source:` field), looks that up in the snapshot's `Sources.xz`
(whose sha256 is checked against the snapshot's `Release`), downloads each file of it into `debian/sources/` (sha256 from the index) and records the
`.dsc` sha256 in `manifest.json` (`debian.sources[]`) and `debian/sources.txt`. The bundle holds exactly the source packages of the binaries in the
image, not a hand list; a binary whose source is missing from the snapshot, or a package a component claims that the image does not install, fails
the build. To take newer Debian packages: change `image/debian-snapshot`, rebuild the image, rebuild the bundle.

Without `--image-packages` (a dry look at the lists) the bundle falls back to `debian/fetch.sh` (unpinned) and `--strict` refuses it.

## Known gaps

- The bundle holds the sources of every Debian binary in the image, including non-GPL ones (it is simpler to be exact than to filter); about the size of the card's Debian userland sources.
- The snapshot index is checked against the snapshot's `Release` over HTTPS or HTTP from snapshot.debian.org; the `Release` signature is not verified by the tool (apt verifies it at image build).

## On release

Decided (Kyle 2026-12-16, release home): the bundle is published in the public `eternal-mu/os` repo, as an asset of the same GitHub release as the card
image it matches, so source and binary share a tag (split into parts over 1.9 GiB, above). `ci/github/release.yml` builds it with `--strict` on every release tag (`docs/ci.md`).

- **Written offer / where users find it:** the release page lists `eternalos-source-<version>.tar.xz` with its `.sha256`, and the README's
  Licence section points here. The bundle's own `SOURCES.md` says what each part is and how to rebuild. The source stays available for as long
  as the binary release does (GPL-3.0 section 6; the kernel, U-Boot, Azahar, melonDS and TWiLight Menu++ are the copyleft parts).
- **Our own code** is GPL-3.0-or-later (`LICENSE`, copyright The EternalOS contributors); the `ours/` tree of the bundle is a copy of it at the
  release tag, so the bundle is complete without cloning the repo.
- **Proprietary pieces** (libmali, Rockchip DDR blob, Realtek firmware) are binaries redistributed unmodified; they are listed in
  `licences/components.toml` with their licence texts and are not part of the source bundle.
- **Bug-report endpoint:** not in the repo or the bundle; a release build injects it from `ETERNALOS_REPORT_URL` / `ETERNALOS_REPORT_ANON_KEY`.
- Before the first release: run `python3 tools/public-repo-check.py .` and `tools/source-release.py ... --strict`; both must pass.

The R2 layout of section 3 stays a later call. `build` itself only writes a local directory.
