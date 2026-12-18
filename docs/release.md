# Cutting a ds-os release

Tool: `tools/release` (logic in `ota/publish.py`, tests `tests/unit/test_release.py`, VM loop `tests/ota-release.sh`).
How the update engine and manifest work: `docs/ota.md`.

## Keys
- `tools/release keygen` makes `~/.config/eternalos-release/release.seed` (dir 700, file 600) **only if none exists** and prints the
  public key. The seed is never printed, never copied, never in the repo (the tool refuses a key path inside the repo and a seed with
  group/other permissions).
- The public key is in the image: `stage/overlay/etc/eternalos/ota-pubkeys` (one hex key per line). Release key 1 is in it now.
  The public TEST key (`ota/testkey.py`) is never in that file; a unit test checks it.
- Back the seed up somewhere offline. Lose it and no installed device can be updated except by reflashing; leak it and anyone can
  push an image to every device. Rotation is in `docs/ota.md` "Key rotation".

## Cut a release
```
# 1. images (builder VM; ~/.cache/eternalos-build-vm/out). image/build-system.sh already fails the build on forbidden files.
tools/build-vm.sh image arm64            # or: tools/release build --build-images ...
# 2. changelog text for the settings applet: plain text, at most 4000 bytes
$EDITOR /tmp/changes.txt
# 3. sign and stage (build must be above what the channel already serves; version is display only)
tools/release build --channel beta --version 0.3.0 --build 30 --changelog /tmp/changes.txt \
    --image-dir ~/.cache/eternalos-build-vm/out --out dist          # system-arm64.img + every boot-<device>.img in that dir
# 4. check it the way a device does (signature against the repo trust store, every blob's size and sha256)
tools/release verify --out dist --channel beta
# 5. dry run of the upload (prints the plan, runs nothing)
tools/release publish --out dist --channel beta --remote r2:eternalos-ota
# 6. only after the maintainer says so:  ... --publish
```
`--boot DEV=FILE[:raw|tar[:REV]]` adds or overrides a boot piece; `--min-build N` forces older devices through a bridge release;
`--test-key` signs with the public test key (publish refuses such a build).

The build refuses (nothing written) when: the system or a boot piece holds Nintendo files (`aes_keys.txt`, `boot9.bin`, `*.cia`,
`*.3ds`, `nand/`, `sdmc/`, `sysdata/`, `movable.sed`, ...) or key material (PEM private key, our seed); an artifact is of a format it
cannot list; the build number is not above the channel's current one; the changelog is over 4000 bytes.

## Channels and layout
`stable` is what everyone gets; `beta` is opt-in (Settings > System Update > channel). Cut every release to `beta` first, use it,
then cut the same images to `stable` with a higher build number than beta's. A beta user is never moved down to stable's older build.
```
channels/<channel>/latest.json            unsigned index for pages/installer: version, build, released, notes, devices
channels/<channel>/manifest.json(.sig)    signed (ed25519 over the exact bytes), what devices fetch
channels/<channel>/blobs/<sha256>.img     system squashfs; <sha256>.boot per device piece; immutable, cached for a year
```
Device config: `manifest_url` per channel (see `docs/ota.md` "Hosting"; a card looks at GitHub releases on `eternal-mu/os`; `eternal-mu/docs` is only the staging build). `latest.json` is not trusted by devices; a page
that shows it must still fetch and verify `manifest.json` before offering anything.

## Test host: GitHub releases
`tools/ota-make-release github` publishes a built dir to `eternal-mu/docs` (see `docs/ota.md` "Hosting"). The R2 notes below are the
production option, undecided; `tools/release publish` (rclone) is the static-host uploader for it.

## Hosting option for production: Cloudflare R2 behind a custom domain
Pages is out: 25 MiB per file, and `system-arm64.img` is 244 MB. R2 has no per-object limit that matters (5 GiB per single PUT,
multipart beyond), **no egress fee**, serves `Range` requests (the engine resumes with them), and its S3 API works with `rclone`
(`wrangler r2 object put` caps at 315 MiB, so the tool uses rclone).

| | numbers (Cloudflare pricing as of 2026-12; check before the first upload) |
|---|---|
| Free tier | 10 GB stored, 1 M writes and 10 M reads a month, egress free |
| Beyond | $0.015 per GB-month stored |
| A release today | system 244 MB + one boot blob per device. The boot piece is a **raw 256 MiB FAT image** (`boot-<dev>.img`, mostly empty): 2 devices = about 0.8 GB per release; channels keep separate blobs, so a release in both = about 1.6 GB |
| Free tier fits | about 6 releases in both channels with 2 devices. Prune old blobs. Past that, $0.015/GB is cents per month |
| Traffic | every device pulls ~0.5 GB per update (system + changed boot piece), free of egress charges |

Notes for the maintainer before the first upload: use a custom domain (the `r2.dev` URL is rate limited and not for production); the boot blob
should shrink (a smaller `BOOT_MIB`, or a sparse-aware `kind`) before real devices exist; `--publish` needs an rclone remote
(`rclone config`, provider Cloudflare R2, an API token scoped to the one bucket). Nothing here creates any cloud resource.

Upload order (`ota/publish.py` `upload_plan`): blobs, then `manifest.json.sig`, `manifest.json`, `latest.json`. A device that reads
between the sig and manifest uploads gets `bad_signature` and simply retries later; it never installs anything unsigned.

## Before publishing
1. `tools/release verify` is green and `tests/ota-release.sh` passed (VM loop: check, download, verify, stage, switch, confirm; wrong
   key refused).
2. The image boots and runs HOME on the QEMU disk (`tests/` suite) and, for a boot piece change, on the real device.
3. Build number above the channel's; changelog read once; beta before stable.
4. `git grep -nE 'BEGIN .*PRIVATE|release.seed' -- .` finds nothing in the repo.
5. Dry run output lists only `channels/<channel>/...` files with the sizes you expect.
6. DS and DSi hardcore on the RG DS (it runs in RetroArch's melonDS DS core; the list is in `docs/retroachievements.md`, "DS and DSi hardcore in RetroArch"): both panels, touch, pad and HOME, a real-cartridge save round trip, a DSi game, no states or cheats reachable. Until it is done the row stays off by default and nothing counts toward RA.
