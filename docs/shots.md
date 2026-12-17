# Refreshing EternalOS pictures

The catalog covers the 3DS HOME Menu, DSi Menu, DS menu and 3DS apps home. Connect owns its browser captures. For a release, use a development VM built from that release (see [Mac setup](mac.md)). The default backend is the two-panel VM. On Linux, set the SSH alias for the Apple silicon builder once.

```sh
export ETERNALOS_VM_HOST=mac-builder
mkdir -p -m 700 /mnt/build/eternalos-shots
# Once in a new checkout, with no existing shots/out
ln -s /mnt/build/eternalos-shots shots/out
python3 tools/shots.py run --tag docs --device
python3 tools/shots.py run --backend host --only switch
python3 tools/shots.py check --device
```

The first run command refreshes every docs picture in one boot. Omit the tag for all stills. Use `--tag marketing` for the marketing subset. Combine it with `--only home-ds,settings-ds` to further restrict the set. The catalog IDs never change between releases. A skipped ID keeps its last successful output, so review the skip messages and capture times. A failed privacy check exits nonzero.

The VM needs no device. The optional `--device` flag reads the nickname from the RG DS at runtime for the publication check, under its lock. The lookup is read-only and runs separately from the hardware capture code. Run without it to preview offline. On the Mac itself, unset `ETERNALOS_VM_HOST` and run from a checkout under a Colima mount. The Linux wrapper sends only the runner, build inputs and harnesses, retrieves catalogued PNGs and checksums over SSH, and removes its private Mac directory. No VM disk leaves the builder.

Review the panels for correct focus, notices and unintended details. From the site checkout, run

```sh
cd site/upstream/web
node scripts/sync-eternalos-shots.mjs /mnt/build/eternalos-shots
npm run build
```

The sync script accepts paired home PNGs only when the showcase and privacy flags pass and the SHA-256 matches. It keeps previous approved images for other homes. A missing home has a labeled layout until a clean capture is available. Commit the reviewed site assets. Keep the raw directory private and outside both repositories.

## Backends

- **vm** uses Python 3.11+, Pillow, Tesseract with English, QEMU/HVF, Colima, Docker, curl and unzip. It uses the shared boot, ESP and system parts under `$ETERNALOS_WORK/shared/img-out` (override with `ETERNALOS_IMAGES`). The Mac wrapper assumes the standard `~/eternalos/work` layout and Homebrew PATH. The builder needs the BlocksDS image from gamescart/build.sh, eternalos-3ds-sdk and eternalos-rgds-card with GCC/G++ (C++20), Python cryptography, sfdisk, mke2fs and mkfs.exfat. Use `SHOWCASE_BUILDER` to select another compatible image.
- **host** runs the portable Settings and Games cart harnesses and renders first boot with the actual Qt widgets and a synthetic backend. It also renders the transition with the splash motion code. Install a C/C++ compiler, pkg-config, Qt 6 Widgets and SVG development packages, Pillow and ffmpeg. It needs no console files. Use `python3 tools/shots.py run --backend host --tag docs` for a fast preview. The host harnesses use synthetic tiles, independent disposable stores and the EternalOS nickname.
- **rgds** is for the optional hardware check and live transition clip. Use `python3 tools/shots.py run --backend rgds --only switch`. The runner takes the lock itself, uses SSH alias `rgds-rocknix` and the kiosk Wayland session, and reports wf-recorder or the grim/ffmpeg fallback. The fallback repeats frames when SSH is slower than the target frame rate. Prefer the host transition for smooth motion. Device captures require the isolated boot described below.

## Showcase isolation

`tools/showcase-data.sh` builds a new data image and a fresh empty games volume. It never boots a personal test disk or loads a primed home. Only the system-package classes, required system keys and firmware from the Mac's standard `ETERNALOS_PRIVATE` tree enter the fresh Azahar profile. The installed title classes are checked before boot. Settings and the pinned homebrew launcher are the only added 3DS apps. The DS input is the ds directory under `ETERNALOS_SYSTEM` (default `$ETERNALOS_WORK/ds-vm/data-tree/system`). Both firmware user records are replaced, saved wireless slots cleared and the 3DS username set and verified on the disposable snapshot. Each run boots without networking, waits for the layout stamp, recognizes notices and checks for a ready frame.

On 3DS the runner uses HOME’s touch controls to place Settings, Camera and Sound together. It checks the grid before moving the empty card slot and Health and Safety, then checks the final row and Settings focus. A different layout may require updating the touch coordinates and icon colors in `tools/shots_vm.py`.

For DSi, the builder mounts `$ETERNALOS_SYSTEM/dsi` and the melonDS source (`$ETERNALOS_WORK/shared/melonds-src/src`, override with `ETERNALOS_MELON_SRC`) read-only. Inside the temporary container it copies the NAND to the new VM data tree, removes installed DSiWare and its tickets from the copy, empties the photo partition, resets the menu layout and writes a neutral profile. It remounts the copy for verification and checks the original checksum. The only removal detail logged is the count. Missing inputs skip DSi. A failed verification stops the build before boot. No disk, key, source profile or save belongs in the output. Treat the transient disk as private even after this cleanup.

For hardware use only a dedicated one-shot image. Keep ROCKNIX as the default. In the device layer replace the eternalos-state service's state.sh with `tools/showcase-bind.sh` at image build time. Require and order eternalos-state.service before both kiosk.service and sysbridge.service (Requires and After on both). Provision a clean, independent `eternalos-showcase` directory on the bench storage volume with data/azahar, storage/eternalos, home/kiosk and var/lib/eternalos. Use the same clean system-only inputs, set EternalOS as the nickname and volume to zero, and add an approved file containing EternalOS after review. The script binds those directories before the session starts. It preserves read-only access to the original settings file for the nickname check. The runner refuses a normal boot or missing mounts. Never invoke the bind script against a running session.

## Adding a shot

Add a table to [the catalog](../shots/shots.toml) with a stable lowercase ID, surface, home, theme, screens, steps, output and tags. Use top, bottom, both (top on the left) or device (stacked illustration). A host state names the render harness frame. VM steps use mode, tap (normalized coordinates), key (QMP code), unwrap, overlay and wait. Extend the matching ready signal in tools/shots_vm.py when adding a new page. Never use elapsed time as a readiness cue. For a transition choose mp4 or webm and supply seconds and fps.

The manifest is an array keyed by the unique filename `<id>@<theme>.<ext>`. Each row records the capture time in UTC, image version (development revision on unversioned VM builds), SHA-256, backend, display and privacy status. Offline and no-ocr captures cannot be synced. The check rejects unknown files, paths, title IDs, unexpected fields and changed bytes. OCR checks for the live nickname, network addresses, serial patterns and personal paths. It never logs the recognized text. Run the targeted tests with `python3 -m unittest discover -s tests/unit -p test_shots.py`.
