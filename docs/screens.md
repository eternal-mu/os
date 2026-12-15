# Two screens: 3DS top and bottom on two panels

On the RG DS the two 3DS screens are two physical displays (DRM `DSI-1`, `DSI-2`, 640x480 each) with one touch
controller per panel (`devices/rgds.md`, "Q4 both screens"). Result in the VM: top screen on output 1, bottom screen on
output 2, bottom panel's touch = the 3DS touch screen, top panel's touch ignored, no desktop, no cursor.

## How it works
- **Compositor: sway** (wlroots), started by `eternalos-session` when two DRM outputs are connected and `/etc/eternalos/sway.conf`
  exists; with one output it starts `cage` as before (single-screen VM runs and dev boxes keep working).
  Why sway: `cage` is single-output; sway pins windows to outputs with `for_window` + workspaces-per-output, maps a touch
  device to an output (`map_to_output`), disables a device (`events disabled`) and is in Debian trixie, so no custom
  compositor to carry. labwc would also do it; sway's IPC lets `eternalos-inputs` match devices by name at boot.
- **Azahar: stock separate-windows layout, no patch.** `eternalos-azahar dual` starts it with a per-boot copy of
  `qt-config.ini` where `layout_option=4` (SeparateWindows); the image's own config stays the single-window default.
  Single-window mode stays on: the main window then carries the top screen and a second top-level window the bottom
  screen. Sway tells them apart by title (`Azahar <ver>[ | game]` = top, `Azahar` on HOME / `... | Secondary Window` in a
  game = bottom); the rules are in `tools/screens_conf.py`. Both go fullscreen on their output.
- **One per-device file** `devices/<dev>.screens.toml` (output names, mode, transform for top and bottom; touch
  controller names for the bottom screen and the ignored ones). `tools/screens_conf.py` turns it into
  `/etc/eternalos/{sway.conf,screens.json}` at image build (`DEVICE=rgds build.sh`; default `qemu`). `eternalos-inputs` (run by sway)
  reads `screens.json`, maps the bottom controller to the bottom output, disables the others, and re-applies when a device
  is added. The Duo or another device = a new `.toml`, no code.
- **No desktop/cursor:** `xwayland disable`, solid black background, both Azahar windows fullscreen, `hide_cursor 100`, and
  no pointer device is ever left enabled on a panel (the top panel's controller is disabled). Captures with the cursor
  drawn (`grim -c`) show none.

## QEMU
`run.sh --two-screens`: `virtio-vga-gl,max_outputs=2` (640x480 heads), `virtio-multitouch-pci` on head 1 (the bottom
panel's controller) and a `virtio-tablet-pci` on head 0 standing in for the top panel's controller (`devices/qemu.screens.toml`
names them). Gotchas that cost time:
- A headless QEMU leaves head 2 disabled; the guest kernel arg `video=Virtual-2:640x480e` (in the image's grub.cfg, ignored
  with one head) forces the connector on.
- QMP `input-send-event` addresses the **display device and head** (`device=gpu0, head=1`), not the input device id; an input
  device id aborts QEMU. A multitouch release needs `tracking-id: -1` (virtio forwards the id as is; without it the touch never
  ends and HOME starts dragging the icon). `tools/qmp.py mtap|ptap <gpu> <head> <fx> <fy>` does both.
- `tools/guestshot.py <ser.sock> out.png <output>` captures one output; `eternalos-ctl` runs a command inside the live session.

## Tests (scripted, VM)
`R=<root> tools/test-two-screens.sh` (one cold boot, ~1 min): boot reaches HOME; top screen letterboxed on
Virtual-1 and bottom screen full on Virtual-2 (`tools/check_screens.py`); top touch device disabled; tap on the Settings icon
at (0.24,0.69) of the bottom panel selects it (speech bubble changes), tap at (0.5,0.69) selects the title icon again (bubble
back to the start state); taps on the top output change nothing. Screenshots: `/mnt/build/eternalos/shots/two-screens/`.
`tools/boottime-compare.sh N` interleaves baseline single-screen, new single-screen and new two-screen boots.

Boot to first HOME frame (median of 5, interleaved, host load ~35, so noisy): baseline cage image 19.9 s wall / 13.2 s guest
uptime; new image single-screen (cage) 23.4 / 14.4; new image two-screen 22.2 / 14.0 (+11% wall, +6% guest vs baseline).

## RG DS risks (nothing here ran on hardware)
- Which DSI is the top panel, and which `gt9xx` sits on which panel, are guesses in `devices/rgds.screens.toml`; fix after a
  runtime tap test (swap names in the file only). Rotation/`transform` per panel is also unchecked.
- Touch devices are matched by evdev name; if both GT911s report the same name the match needs vendor/product or a udev rule.
- The VM runs Azahar's OpenGL renderer; the RG DS uses Vulkan (PanVK, `docs/gpu.md`). Two windows each get a swapchain: not
  tested on Mali, and sway's own renderer (wlroots GLES2/Vulkan on Panfrost) is untested too.
- Window matching depends on Azahar's titles (`Secondary Window` suffix, bare `Azahar` on HOME). A version that changes them
  needs the rules in `tools/screens_conf.py` updated; a small Azahar patch giving each window a fixed title would remove that.
- Not run: a from-scratch `build.sh` (needs firmware inputs and docker); the VM image used for the tests was the primed image
  plus `apt install sway jq` and the repo overlay, equivalent to the new Dockerfile line and `stage/overlay`.
