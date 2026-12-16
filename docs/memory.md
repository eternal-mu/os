# Azahar memory (RG DS has 2956 MB, no swap in the stock image)

Measured 2026-12-16. Device numbers are ROCKNIX's own Azahar (`/usr/bin/azahar`, Vulkan, libmali, `resolution_factor=1`, new-3DS) started by
`start_azahar.sh` inside `systemd-run --scope -p MemoryMax=2300M -p MemorySwapMax=0`, essway stopped, by `devices/rgds/azahar-mem.sh`
(run it under `flock -w 1800 /tmp/device.lock`; it never touches the boot, eMMC or `/flash`). VM numbers are the Mac VM (arm64, llvmpipe
software GL, `graphics_api=1`) from `tests/home-cycle.sh` before this branch.

| State | VM VmHWM | Device VmHWM | Device RssAnon / RssFile | Device system MemAvailable (of 2979 MB) |
|---|---|---|---|---|
| HOME alone | 2.23 GB | **1.31 GB** | 0.51 / 0.79 GB | 1.36 GB left (from 2.62 at start) |
| a game | 3.45 GB | **1.38 GB** | 0.59 / 0.79 GB | 1.29 GB left |
| HOME over the game | 3.83 GB | not measurable on stock Azahar (below) | | |

Four runs (HOME, game; game again with a pad press): the MemoryMax cap of 2300M was never hit (`oom_kill 0`, no kernel OOM line), Azahar stayed up.

**Reading:** on the device Azahar is about 1.4 GB, not 3.5 GB: it fits the RG DS with about 1.2 GB to spare (sway, essway and the rest were 0.5 GB). The VM's
extra 1.1 to 2.1 GB is the VM, not Azahar: llvmpipe keeps every texture, render target and shader in process RAM, while the Mali driver's memory
is kernel-side (the 0.79 GB RssFile is the kbase mapping; it is not in `smaps`, `smaps_rollup` Rss is only 0.68 GB, and it is not charged to the
cgroup: `memory.current` 0.55 to 0.64 GB). So the VM is a pessimistic stand-in and `VM_MEM=3072` there tests the wrong thing for GPU memory; it still
bounds the CPU-side part.

**Biggest mappings (device, game state):** 272 MB anon (FCRAM, the new-3DS 256 MB + guard), 57 MB, 47 MB, 45 MB heap, 41 MB, 40 MB, 39 MB anon
(JIT, caches), libmali text 32 MB, azahar text 19 MB. Nothing of ours (patches 0002 and 0004 add no buffer worth the name).

**HOME over a game on the device could not be measured on the stock Azahar:** a virtual DualSense HOME press (`tests/suite/dev/padtap.py home`,
button 10 of profile 1, after fixing the pad's button count) did nothing in ROCKNIX's Azahar (A did advance the game); the HOME-while-playing cycle
is our patch's (0006, applet manager). From the VM, HOME over a game costs +0.38 GB on top of the game (software GL); on the device the HOME resident set
alone is the 1.31 GB above, mostly the shared GPU/driver, so expect the game plus roughly 0.1 to 0.5 GB.

## What changed

| Change | Saves | Where |
|---|---|---|
| zram swap, zstd, 50% of RAM (1478 MB on the RG DS), priority 100, swappiness 100, page-cluster 0 | no peak change; turns an OOM kill into compression (anon memory is mostly FCRAM and caches) | `stage/overlay/usr/local/bin/eternalos-zram`, `eternalos-zram.service` (enabled in `stage/customize.sh`), `tests/unit/test_zram.py` (8 tests, red then green), VM check `tests/zram-vm.sh` |
| `eternalos-memsnap` in the image and a memory log in `tests/home-cycle.sh` (`hc-mem.txt`: VmHWM, RssAnon, mappings, zram per state) | measurement | `stage/overlay/usr/local/bin/eternalos-memsnap` |

Config options that would save more, not applied (no need on the device): old-3DS FCRAM (`is_new_3ds=false`, -128 MB, but breaks new-3DS-only
titles); resolution factor stays 1 (already the default); disk shader cache stays on.

## Not done

- The VM side (HOME/game/HOME-over-game peaks with smaps, zram proof in the VM, `tests/home-cycle.sh` at `VM_MEM=3072`): needs the Mac as user `kyle`
  (`ssh to the Mac` is `bench` and cannot read `~/eternalos/work`), and the launch hook here refuses the Mac server (not in `maintainer-dispatch/projects.toml`).
  Commands: `host/mac/build.sh` (image picks up the zram unit), `ETERNALOS_WORK=~/eternalos/work tests/zram-vm.sh`, `VM_MEM=3072 tests/home-cycle.sh`; then read `$S/hc-mem.txt`.
- OpenGL (`graphics_api=1`) vs Vulkan on the device: Panfrost GL is a dead end on the RG DS (docs/gpu.md), so only Vulkan was run.
