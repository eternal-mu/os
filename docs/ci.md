# CI: releases by tag, and the host test suites (2026-12-16)

Status: **pipeline built and proven on the staging repo `eternal-mu/docs` with a real full build** (`v0.0.0-fulltest.N`: every part built on GitHub's arm64 runners, the card image, OTA blobs and the strict, split source bundle published and verified; TEST key, never the real one; see "What was proven").
The public repo `eternal-mu/os` is created fresh at release ("Launch checklist"); the private source repo keeps its name (repo variable `SOURCE_REPO`).

Source of truth for the workflows: `ci/github/` in this repo. `ci/github/sync.sh TARGET_DIR [--release-only]` installs them into a target repo's
`.github/workflows/` (`--check` compares). The code the jobs run is in the repo too, so it is unit-tested: `ota/ci.py`, `tools/ci-release`
(tests `tests/unit/test_ci_release.py`), `tools/rc-build.sh` (`build --release --native`, `check`; `tests/rc-build.sh`), `tools/source-release.py`.

## Cutting a release: one tag, one click
```
git tag v0.1.0-beta.1 && git push origin v0.1.0-beta.1      # beta: prerelease + beta channel
git tag v0.1.0        && git push origin v0.1.0             # stable: release + stable channel
```
A day before, run the **warm** workflow once (see "Caches") so the Azahar and core compiles hit ccache: the release run then takes about 50 minutes instead of 60. Then open the run (Actions, `release`), read the `plan` job's summary first (full tag and source commit SHAs, each "on main: yes/no" against its own repo's main; a first line "NOT on main: do not approve" means stop), check the "Manifest to approve" summary of the `build` job (version, build, sha256 of the system and boot
pieces) and click **Review deployments, Approve** for the `release` environment. Nothing else. Any other tag is ignored (the `plan` job reports
`kind=ignore` and every later job skips). Pushing the tag is the announcement-day action; to redo a failed release delete the GitHub release
(`gh release delete vX --cleanup-tag` as needed) and push the tag again.

`build` number (OTA ordering, `docs/ota.md`): `MAJOR*10_000_000 + MINOR*100_000 + PATCH*1000 + (beta N, or 999 for the stable)`; `0.1.0-beta.1` = 100001,
`0.1.0` = 100999. Minor and patch must be below 100, N 1..998. It is above the rc builds (100 + n) the beta channel serves today.

## Jobs (`release.yml`)
| Job | Runner / environment | What it does | Secrets |
|---|---|---|---|
| `plan` | ubuntu-24.04 | tag -> kind, version, build, channel, GitHub environment (`ota/ci.py plan`) | none |
| `parts` (5 jobs, parallel) | **ubuntu-24.04-arm** (`parts.yml`, reusable) | `tools/rc-build.sh build <v> --release --native --steps "<part>"`: **azahar** (Azahar + `azahar/patches`, then the first-start client `firstboot/build.sh` in the same build image; the image job refuses a release without `firstboot/eternalos-firstboot`, and `image/build-system.sh` refuses any image without it unless `ALLOW_NO_FIRSTBOOT=1`), **melonds** (melonDS + `melonds/patches`; both patch steps go through `tools/apply-patches.sh`, strict), **cores** (`retroarch/build.sh`: RetroArch and every pinned libretro core incl. the RA-approved melonDS DS core, then `mupen64plus/build.sh`), **ppsspp** (`ppsspp/build.sh`: the pinned `ppsspp/PIN` tree plus every `ppsspp/patches` file via `tools/apply-patches.sh`, strict; output `ppsspp/out` with `PPSSPPSDL`, `runtime-packages.txt` and the assets; the release image check refuses a build without it, and `home_gate.py` drops it again for a device without `psp-home`; ccache keyed on the pin and patches), **apps** (settings apps for 3DS and DS, forwarder, ewdbd, TWiLight). Each packs its outputs as `part-<name>.tar.zst`. Full builds only (a fixture test tag skips it) | `ETERNALOS_SOURCE_KEY` (staging checkout only) |
| `build` (the image job) | **ubuntu-24.04-arm** | downloads the four parts, `rc-build.sh build <v> --release --native` in two halves: `--steps "system card"` (the system image, then the card's kernel, firmware and `SOURCES.txt`), then `source-inputs` is uploaded for the `source` job, then `--steps "cardimg stage"` (assemble the card and `xz -9` it with `XZ_THREADS=$(nproc)` and 48 MiB blocks, preflight, stage). System image (via `image/build-all.sh` with sudo; the splash is built in a Debian trixie container because the Ubuntu runner has no wlroots 0.18; card via `devices/rgds/card/build.sh`, preflight must pass; a release build refuses to start if any part's output is missing), then `rc-build.sh check` (sha256, xz, no PEM key in the card, `tools/release check`: no Nintendo or key files), then `tools/ci-release prepare`: OTA blobs named by sha256 and the **unsigned** channel manifest with absolute asset URLs. Prints the manifest summary to approve. Gets the bug-report build config from the Actions variables `ETERNALOS_REPORT_URL` / `ETERNALOS_REPORT_ANON_KEY` (public client config; a release build fails without them) | none |
| `source` | ubuntu-24.04, **starts with `build`** (needs only `parts`) | `tools/source-release.py build --strict --image-packages <the image's dpkg status> --kernel-config <the card's kernel.config.card>` (the GPL source bundle, `docs/source-release.md`; both inputs come from the `build` job's `source-inputs` artifact, which `build` uploads between its two halves, before the card's xz; this job prefetches the upstream tarballs with `--prefetch`, then polls the run's artifacts until `source-inputs` is there, and fails at once if `build` ends without it, so the strict rule is unchanged; `sign` and `publish` still need `build` and `source`), `sha256sum -c` on the bundle, then `tar | xz -0` into one `eternalos-source-<v>.tar.xz` and `source-release.py split` into numbered parts of at most 1.9 GiB (`.tar.xz.001`, `.002` ...) + `SOURCES.sha256` + a README, `verify --deep`. The cut is what keeps a strict bundle past 2 GiB publishable: GitHub refuses a larger asset. Downloads are cached by the pin files | none |
| `sign` | ubuntu-24.04, **environment `release`** (required reviewer) | after the reviewer approves: `tools/ci-release sign` checks the manifest says exactly the plan (channel, version, build, blobs named by bare `<sha256>.img|boot` file name only), signs the exact bytes with `OTA_SIGNING_KEY`, verifies the signature | `OTA_SIGNING_KEY`, only here |
| `publish` | ubuntu-24.04, `contents: write` | `tools/ci-release publish`: prepares again and refuses unless the signed manifest is **byte-identical**; creates release `<tag>` (card image + sha256, every source part + `SOURCES.sha256` + README; the job runs `source-release.py verify` on the downloaded parts first), then the channel release `ch-beta` / `ch-stable` with `manifest.json` + `.sig` last; then `tools/ci-release verify` downloads everything back and checks it with the device's own manifest parser (trust file of the repo), every blob's size and sha256 and every `*.sha256` file (the card's and `SOURCES.sha256`, which covers every part) | `github.token` |

Devices follow `https://updates.eternal.mu/os/<channel>/manifest.json`, which redirects to the `ch-<channel>` release (`docs/ota.md` "Hosting"). The blobs are published in that same
release and named relatively in the manifest; release `<tag>` holds the card image and the source parts.
The OTA piece set is the system image plus the `rgds` boot piece (the card's `boot_a`), as `docs/release-rgds.md` "Release candidates".

### Other (`other.yml`, not part of the release)
The Other home's emulator is x86-64 only (the pinned Other has no AArch64 recompiler), and the release card is arm64 for the RG DS, which has no Other home. So `other.yml` is its own
workflow on `ubuntu-24.04`: Actions, other, Run workflow (or `workflow_call` from a job that builds an amd64 image). It runs `other/container-build.sh` (the builder image `other/Dockerfile`,
`other/build.sh` at the `other/PIN` commit with `other/patches` applied strictly) and uploads `other-x86_64`: `bin/Other`, `share/Other/` and `runtime-packages.txt` (the Debian packages the binary links
against). Unpack it as `/work/other-amd64` (or set `OTHER_DIR`) and build the image with `ARCH=amd64 IMAGE_DEVICE=<a device whose device.json lists other-home> image/build-system.sh`: the gate
installs it into `/opt/other` and adds its runtime packages and licence only then (`ARCH=arm64`, or a device without the capability, drops it). `tests/unit/test_other_ci.py` checks all of it.

### Safety rules in the workflow
- Triggers: **tag push only** for `release.yml`; `ci.yml` (push to main, pull requests) uses no secrets and a read-only token. No `pull_request_target`.
- `permissions: {}` at the top, each job names only what it needs. Actions pinned to commit SHAs (comment has the tag). The two environments only
  accept deployments from tags matching `v*`.
- The signing key is a secret of the `release` environment: only a job that waits for the reviewer's approval can read it, and only the step
  that signs has it in its environment. `ci.sign` also refuses the wrong key for the run: a test run signs with the **test key only** and refuses any key the
  image trusts; a real run signs only with a key listed in `stage/overlay/etc/eternalos/ota-pubkeys` (so the release image trusts what signed it).
- The approved artifact is what ships: the signed manifest must equal what `publish` prepares from the build job's blobs.
- Artifacts of a public repo are public: the `cleanup` job deletes the run's artifacts at the end of a run that succeeded, was rejected, or failed after the build (retention is 1 day anyway). If `parts`, `build` or `source` failed or was cancelled it keeps them (see **Downloads** below). Logs of a public repo are public too: no `set -x`, builds write to a file and print step markers only, no listings of the source.
- No Nintendo files, ever: the image build excludes them, `rc-build.sh check` runs `tools/release check` (forbidden names and key material) over every
  piece, and CI never receives 3DS files (there is no private input; the build reads only pinned public sources).

## Test tags (`vX.Y.Z-citest.N`, staging only)
`v0.0.0-citest.N` is accepted only where the repo variable `ALLOW_CITEST=1` is set (docs now; **never set in the real repo**, where the tag is ignored).
It runs the same jobs with: environment **`release-test`** (no reviewer, secret = the public TEST seed), release channel name `ch-citest` (never
`ch-stable` / `ch-beta`), and a **fixture** build (tiny stand-in files from `tools/ci-release fixture`, no image build). Because the fixture has no real image,
there is no dpkg status or kernel config to pin the source bundle with, so a test tag's source bundle is built **without `--strict`**. That switch is test-only and
marked (the workflow prints `TEST-ONLY non-strict source bundle`); only `kind=citest` and `kind=gatetest` get `strict=0` (unit-tested), and every beta and stable
tag builds with `--strict` and the real inputs, failing the release if a Debian source is unpinned or the kernel config is missing.

`v0.0.0-fulltest.N` (same `ALLOW_CITEST` rule) is the **real-build test**: the same pipeline as a beta tag (all four parts, the image job, the **strict** source bundle) but in the `release-test` environment with the TEST key and channel `ch-citest`, so a test never touches `ch-beta`. It takes about the time of a release build. Delete its release and tags afterwards (`gh release delete v0.0.0-fulltest.N -R eternal-mu/docs --cleanup-tag -y`, and `ch-citest`).

`v0.0.0-gatetest.N` (same `ALLOW_CITEST` rule) is the **approval-gate test**: fixture files, but the real `release` environment, so the `sign` job
waits for the reviewer. `ci.sign` refuses kind `gatetest` outright (no key, test or real, is ever used), so approving it would only fail the job: cancel the run
instead. Last checked 2026-12-16, see "What was proven".

## Caches, runner facts and times
- **Runner:** `ubuntu-24.04-arm` is free for public repos and the org has it (the staging runs below used it). 4 vCPU, 145 GB disk (about 110 GB free after a part), so disk is not a risk; the preinstalled dotnet/android toolchains are deleted at the start anyway. Docker is native arm64: no qemu, no cross compile (the RetroArch builder image installs the arm64 libraries as native ones).
- **ccache:** the Azahar, melonDS and RetroArch/Mupen64Plus compiles use ccache in a docker volume. `parts.yml` creates that volume bound to `$RUNNER_TEMP/ccache` and restores/saves it with `actions/cache` (caps 2G, 1G, 2G). A cache made by a tag run is readable by that tag only, but a cache made on the **default branch** is readable by every tag: so run the **`warm`** workflow by hand (Actions, warm, Run workflow; `workflow_dispatch`, builds only, nothing is published or signed) a day before the release tag and after a pin change. A cold part build takes about 3 times as long as a warm one.
- **Not cached** (all cheap): the Debian system image (mmdebstrap from one snapshot, pinned), the card, the source bundle downloads (cached by the pin files in the `source` job).
- **Debian keyring:** Ubuntu 24.04's `debian-archive-keyring` predates Debian 13, so the image job installs Debian's current keyring package from `deb.debian.org` (https) when `debian-archive-trixie-automatic.gpg` is missing; mmdebstrap then verifies the snapshot's signed Release files against it.
- **Times, run `v0.0.0-fulltest.17`** ([50160616082](https://github.com/eternal-mu/docs/actions/runs/50160616082), 2026-12-17, 48 min total, step times from the job logs): plan 7 s; parts azahar 11m40 (azahar 540 s + firstboot 124 s; the ccache restore hit `ccache-azahar-80f7…-49979905779`, 72 MB, saved by a `warm` run before the rename and the lid/CFG patches: a *restore* works, the patched translation units simply miss, so run `warm` on main shortly before a tag; the key leaves out `azahar/patches`, which only changes which cache is preferred, never whether one is restored), cores 6m, melonds 3m, apps 2m; **build 16m24**: tools 43 s, free disk 21 s, parts download 3 s, **build step 14m49** (system image 132 s, **card 702 s**, stage 1 s, checks 53 s of which `xz -t` 21 s and the PEM scan 27 s), manifest 6 s, uploads 16 s; **source 16m07**: the GPL step 15m24 (the log has no finer split; since then it prints `source bundle: … s` laps), upload 19 s, cache save 16 s; sign 11 s; publish 3m12 (artifact download 33 s, publish 105 s, download back and verify 48 s). The chain was parts, then build, then source, then publish.
- **What changed, and what each number rests on** (job graph change, then two measured compression settings; the card's `xz` is not timed in the log, so its share is an estimate):
  - `source` no longer waits for the whole `build` job: it starts with it, prefetches, and begins the strict bundle when `build` has uploaded `source-inputs` (about 6 to 7 minutes into `build`, before the card is assembled). Expected: the two jobs overlap, so `source` ends about 15 to 20 minutes after `parts` instead of 32 (build 16m24 + source 16m07). This rests on the step times above only.
  - Card `xz`: 3 threads to `nproc` (4 on the arm64 runner) with 48 MiB blocks, level kept at `-9`. Measured on this host with a 1.3 GB payload followed by 4 GB of zeros (8 threads available; the real card is about 1.34 times bigger in xz output: 374 MB vs 280 MB): `-T3 -9` 335 s / 279.8 MB (the old setting); `-T4 -9` 277 s, same size (only 3 blocks per thread left idle at the end); `-T4 -9 --block-size=48MiB` **224 s / 284.0 MB (+1.5%)**; `-T4 -7` 201 s / 285.7 MB (+2.1%); `-T4 -6` 180 s / 290.1 MB (+3.7%). Level `-6` would be 46% faster at +3.7%, but `-9` with blocks gets two thirds of that gain at less than half the size cost, so the level stays. Expected: 33% less xz time; if xz is about 7 of the card's 11.7 minutes, that is about 2 to 2.5 minutes.
  - Source bundle compression: the bundle is `xz -T0 -6` of files that are already compressed. Measured on 857 MB of xz output, 4 threads: `-6` 118 s, `-3` 114 s, `-1` 101 s, **`-0` 71 s** (size +0.004%). The workflow now uses `-0` (a plain `tar.xz`, nothing changes for whoever unpacks it), and prints the bundle's size in and out so the next run shows the real ratio. `devices/rgds/card/sources.sh:50`'s `zstd -19` packs only the small card source set (patches, scripts), not the GPL bundle, so it was left alone.
  - Expected wall time of a release run: **about 31 to 36 minutes** with the azahar part as slow as in `fulltest.17` (7 s + 11m40 + 15 to 20 min + 11 s + 3m12), **about 24 to 28** when a `warm` run has primed the azahar ccache first (azahar 4m36 as in `fulltest.6`; the cores part, 6 min, then sets the pace). Per job: plan 7 s, parts as before, build about 14 min (was 16m24), source about 16 to 20 min measured from when it starts, but it starts with `build`, sign 11 s, publish 3m12 (unchanged).
- **Times (staging, earlier run, 2026-12-17, wall time per job):** cold (empty cache, `warm` run [49959459176](https://github.com/eternal-mu/docs/actions/runs/49959459176), 15m): parts azahar 12m19s, cores 14m45s, melonds 1m42s, apps 1m32s. Release-shaped run `v0.0.0-fulltest.6` ([49969350676](https://github.com/eternal-mu/docs/actions/runs/49969350676), 50m32s total, ccache warm): plan 7s; parts azahar 4m36s, cores 4m58s, melonds 1m47s, apps 2m22s (parallel, so 5m); **build (image job) 17m44s** (system image 95 s, card 876 s, checks and manifest the rest); **source (strict bundle) 21m14s**; sign 9s; publish 5m47s (uploads 2.8 GB and downloads it back to verify). A cold release run is about 10 minutes longer (the cores part). The job limit (355 min) is far away.

## Downloads from third-party hosts
Every pinned download goes through `tools/fetch_pinned.py`: 4 tries with backoff (2, 4, 8 s), a 60 s timeout per try, then the mirrors listed for the pin, and the sha256 is checked on every path. A sha256 mismatch is final: no retry, no mirror. It is used by `devices/rgds/card/fetch.sh` (pins.txt, the ROCKNIX text files), `melonds/fetch-rcheevos.sh`, `image/fetch-twilight.sh` and `tools/source-release.py` (tarballs; its `git fetch` and submodule update retry too). The Debian keyring download in the image job uses curl's own retry. Mirrors live in `devices/rgds/card/mirrors.txt` (`id|url`): linux-firmware has the `kernel-firmware` GitLab project at the same commit as git.kernel.org (added after the `v0.0.0-fulltest.7` image job timed out on git.kernel.org). Add a mirror there for any other host that proves flaky; the bytes are still checked against the pin.

## If the runner build fails on the day (fallback)
First try the cheap thing: a failed job re-runs alone ("Re-run failed jobs"; the parts are independent, caches are warm), **the image job (`build`) included**: the `cleanup` job skips itself when `parts`, `build` or `source` failed, so the part artifacts are still there (they expire after 1 day; a re-run that succeeds runs `cleanup` again). Before that change `cleanup` always deleted them and a `build` retry failed with "missing part" (a git.kernel.org timeout failed `fulltest.7` that way); if the artifacts are gone (older than a day, or the run failed after the build), delete the tag and push a new one. If a part needs a code fix, fix it on `main`, delete nothing, and push the tag again only if no release `<tag>` exists (`gh release delete vX --cleanup-tag` otherwise).

If the GitHub runners themselves are the problem, the Mac builds the same assets with the same scripts and pins (`tools/rc-build.sh`, colima, qemu hvf):
```
tools/rc-build.sh build  0.1.0-beta.1 --release     # every step, stage under /Users/Shared/eternalos-rc/0.1.0-beta.1 (clean pinned trees, apply-patches strict)
tools/rc-build.sh check  0.1.0-beta.1 --release --stage /Users/Shared/eternalos-rc/0.1.0-beta.1
tools/rc-build.sh publish 0.1.0-rc<N> --stage <dir>  # the rc-style publisher: card image + OTA blobs as a prerelease `eternalos-rgds-<rc>`
```
**Open point (not solved here):** `publish` signs with the **TEST key** and uses rc names, so it cannot publish `v0.1.0-beta.1` on the `ch-beta` channel, and the real signing key must stay in the GitHub `release` environment only. Today, therefore, a Mac-built stage can be published as a test/stopgap prerelease, but the real beta channel manifest only comes out of this workflow after a reviewer approval. If the runners are down on the day, the options are to wait, or to give the workflow a "use this stage" input (the signed manifest would still be produced by `sign`); that is not built.

## Where the key lives, and rotation
- Private key: GitHub environment secret `OTA_SIGNING_KEY` of `release` (64 hex digits, an ed25519 seed), plus one local copy
  `~/.config/eternalos-secrets/ota-signing-key` (mode 600, Linux dev machine) from which it was uploaded. **Back that file up offline** (password manager
  attachment, an encrypted USB stick): GitHub never shows a secret again, and a lost key means a key-rotation release signed by nothing the devices trust is impossible. Never in the repo.
- Public key: `stage/overlay/etc/eternalos/ota-pubkeys` (in every release image). Test key: `ota/testkey.py`, never trusted by an image (unit test).
- Rotation follows `docs/ota.md` "Key rotation": generate with `tools/ota-make-release keygen --out ~/.config/eternalos-secrets/ota-signing-key-2`, put the new public key
  **below** the old one in `ota-pubkeys`, ship a release signed with the old key, later switch the secret: `gh secret set OTA_SIGNING_KEY --env release < new-key-file`.
- A leaked key: remove the secret at once (`gh secret delete OTA_SIGNING_KEY --env release`), then follow the leaked-key paragraph of `docs/ota.md`.

## Staging (now) and the launch checklist (release day)
Now: the workflow runs in **`eternal-mu/docs`** (public) and checks out the private source with a **read-only deploy key** (repo secret `ETERNALOS_SOURCE_KEY`; the key
is on the private source repo), at the ref in repo variable `SOURCE_REF`. Repo variables `SOURCE_REPO`, `SOURCE_REF`, `ALLOW_CITEST`; environments `release`
(required reviewer `likeich`, tags `v*` only, secret `OTA_SIGNING_KEY` = real key) and `release-test` (no reviewer, TEST key).

Launch on release day: create the public repo `eternal-mu/os` fresh (no slug swap; `tools/public-repo-build.sh` builds its scrubbed history):
1. History audit done (`docs/release-rgds.md` row 14) and the repo public (free runners for the arm64 build and environment reviewers need a public repo on the free plan).
2. `ci/github/sync.sh <eternalos checkout>` (installs `release.yml` and `ci.yml`), commit, push to `main`.
3. Settings, Environments: create **`release`** (required reviewer = the release owner, deployment tags `v*`) and add secret `OTA_SIGNING_KEY`
   (`gh secret set OTA_SIGNING_KEY --env release -R <source-repo> < ~/.config/eternalos-secrets/ota-signing-key`). Do **not** create `release-test` or the variables
   `SOURCE_REPO`, `SOURCE_REF`, `ALLOW_CITEST` there, and no `ETERNALOS_SOURCE_KEY` (the real repo builds itself with the built-in token).
4. Devices already point at the real repo (decided): beta.1, the first public image, ships an `ota.json` whose `manifest_url` is `updates.eternal.mu/os/beta|stable` (redirects to `eternal-mu/os` `ch-beta`/`ch-stable`)
   (`docs/ota.md` "Hosting"), so no old-channel hop is needed. Docs staging builds and tags beta.1 only; every later release is cut on `eternal-mu/os` after this move.
   Until the first release exists (and while it is private) a card's check gets 404/401 and reports no update right now, without an error.
5. Clean up staging (cards never follow docs, so this is safe once beta.1 is built): delete the deploy key (`gh repo deploy-key delete <id> -R <source-repo>`), `gh secret delete ETERNALOS_SOURCE_KEY -R eternal-mu/docs`, the docs variables,
   environments and `.github/workflows/release.yml`, and the test releases (`ch-citest`, `v0.0.0-citest.*`).
6. Cut the first real tag (`v0.1.0-beta.1`), approve, and check the `verify` step in the summary.

## What was proven (staging `eternal-mu/docs`, 2026-12-16)
- **Pipeline, test tag `v0.0.0-citest.3`** ([run 49922380398](https://github.com/eternal-mu/docs/actions/runs/49922380398), 6m38s, all six jobs green, environment `release-test`, test key):
  the release held the OTA system and boot blobs named by sha256, the card image and its `.sha256`, and the 636 MB source bundle with its `.sha256`; `ch-citest` held `manifest.json` + `.sig`.
  Checked from outside the workflow: the manifest parses with the device's own parser (`ota.manifest.parse`, test public key, channel `beta`, device `rgds`), both blobs match
  size and sha256, the card checksum passes, the source bundle's tarball checksum and its own `sha256sums` pass. Earlier runs (`citest.1`, `.2`) found and fixed two bugs: the
  `verify` step's failure was hidden by `| tee` (now `defaults.run.shell: bash` = pipefail, and a unit test drives `verify` against a fake `gh`) and a wrong manifest key in it.
- **Approval gate, `v0.0.0-gatetest.2`** ([run 49920896964](https://github.com/eternal-mu/docs/actions/runs/49920896964)): `plan`, `build` and `source` green, then `sign` sat in status
  `waiting` on environment `release` (pending deployment, reviewer `likeich`, zero steps run so the key was never loaded). Cancelled by the test, never approved.
- Not proven: the real arm64 image build on a runner (`rc-build.sh build --release --native`, runner disk and the 6 h job limit are the open risks), a `--strict` source bundle
  from a real image's dpkg status, a real-key signing (never done in a test), and the split of a real over-2 GiB bundle in CI (the split/verify/upload paths are unit-tested on a tiny cap; the workflow edit has not run on a runner).
- Re-run after merging main (`citest.5`, [run 49928491357](https://github.com/eternal-mu/docs/actions/runs/49928491357), green): the retro-cores pins made `source-release.py` fail on a relative submodule url (`../Arqulators.git`); fixed in `fetch_git` (remote origin set first, unit-tested). The non-strict test bundle is now 1.1 GB; **a strict bundle adds all Debian source packages and a release asset is limited to 2 GiB** (the publish step fails before upload if it is over): watch it on the first real beta, split the bundle if needed.
- Cleanup: test releases, tags and artifacts were deleted after each run (assets in a public repo are public: the test source bundle holds our `ours/` files, kept up for minutes only).
