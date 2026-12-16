# ds-os settings app (3DS homebrew)

A native 3DS title (CIA, an icon on HOME) that edits **only what Nintendo's System Settings does not have**. Wi-Fi, brightness,
volume, sleep, date/time and the rest stay in Nintendo's own Settings and are not duplicated here. The one deliberate overlap is
updating: it works from either menu, and ours shows more (changelog, channel).

The HOME applet uses the two-screen layout. Move with the D-pad, open a page with A or a tap,
choose a value, then press OK to save or Cancel to discard. B goes back and START exits.
Screen > Appearance changes the palette immediately on OK. The app reads the saved value on startup.
The quick overlay has no shortcut to launch the full applet. This branch includes the overlay mockup only.

The preview also includes Game options and configurable quick rows. These controls and slot previews are mockup-only pending review.

## Shared assets and sound

The CSS tokens, inline SVGs and embedded Latin WOFF2 subsets in `mockups/eternalos-shared` feed both mockups
and the native atlas. To regenerate after changing them, run the following with Chromium available to Playwright.

```sh
(cd mockups && npm ci && node icons.mjs && node atlas.mjs && node shots.mjs && npm test)
python3 tools/sfx/make-sfx.py settings-app/3ds/assets/sfx
```

The sprite font uses measured Inter advances for body text and Outfit for headings. The generator also
rasterizes Lucide SVGs at 18, 20 and 22 px. See `mockups/eternalos-shared/lucide-LICENSE` and the two OFL files.
The infinity mark is the original artwork. Rebuilding the CIA uses the checked-in atlas and PCM clips.

The normal build sends short synthesized mono samples to ndsp through the system mixer, which handles
volume and mute. Missing DSP support leaves the UI usable. For a bench, run
`SILENT_BENCH=1 settings-app/3ds/build.sh` and use **eternalos-settings-silent.cia**. That target logs cue names
to `sdmc:/eternalos-cues.log` without initializing ndsp. It has a separate output name to prevent cache reuse.
The integer slider test uses a fixture because brightness and volume belong to the quick overlay.

## Pages (v1) and where each value lives
All values are sysbridge keys or commands (`docs/sysbridge-api.md`); the app keeps no state of its own. The single source of
keys, ranges, defaults, labels and page layout is `sysbridge/schema.py`; `tools/gen-pages.py` turns it into
`settings-app/shared/pages_gen.c` (a test fails when it is stale).

| Page | Rows | sysbridge | Range / default | Read by |
|---|---|---|---|---|
| Updates | version, state, changelog, channel, auto-update, check, install, roll back | `ota.status`, `ota.check`, `ota.apply`, `ota.rollback`, `ota.channel`, `ota.auto` | channel stable\|beta; auto on | the OTA engine (`ota/`) |
| Overlay | enable, hotkey | `overlay.enabled`, `overlay.hotkey` | bool, **on**; a reserved key from the device profile or `default` (= the profile's first one) | the quick overlay (sibling agent; it only reads) |
| Screen | top, bottom | `screen.top.mode`, `screen.bottom.mode` | original\|fill\|integer, **original** | Azahar, live (`azahar/overlay/.../eternalos/display.cpp`) |
| Screen | Appearance | `ui.appearance` | dark or light, default **dark** | Settings and quick overlay |
| Internal resolution | resolution | `gfx.resolution` | auto\|1x\|2x\|3x\|4x, **auto** | Azahar, live |
| Report a problem | send report (note, category, screenshots toggle) | `report.send` (docs/bug-reports.md; `report.collect` remains) | | the reply's `message` is shown (sent code, or queued) |
| Developer | SSH over USB, SSH over Wi-Fi, USB debugging (adb), adb status, addresses, show password, new password, host key | `dev.ssh.usb`, `dev.ssh.wifi`, `dev.adb.usb`, `dev.adb`, `dev.status`, `dev.password`, `dev.password.new` | USB **on**, Wi-Fi **off**, adb **off**; password random per device | sysbridge (`sysbridge/dev.py`, `docs/dev.md`) |
| About | version, device, licences | `about.get`, `about.licences` | | |

Boot mode (DSi/DS) is hidden until those modes exist. `screen.swap` (panel swap) exists as a store key for the overlay and has no row here.

- **Screen modes.** Original keeps the 3DS aspect, letterboxed (Azahar's own layout, untouched). Fill stretches the screen to its slot.
  Integer uses the largest whole-number multiple of 400x240 / 320x240 that fits, centred. A "slot" is the whole window per window
  in the separate-windows layout, and the upper/lower half of the window in the stacked (Default) layout. Other layouts are left alone.
- **Internal resolution Auto.** Every 250 ms the emulation thread reads the host time spent on the last emulated frame and feeds
  `EternalOS::AutoRes` (`azahar/overlay/src/core/eternalos/autores.h`, pure, host-tested): 1 s windows; down after 2 windows above 90 %
  of the frame budget (at once above 125 %); up only after 10 windows where the predicted next-level load (`load * ((n+1)/n)^2`) stays
  under 72 %; a level that failed within 30 s of being entered is not retried for 120 s. Steps 1x-4x, starts at 2x.
- **Report a problem.** Category, screenshots toggle and Send Report (note on the keyboard): a scrubbed bundle is uploaded anonymously or queued until Wi-Fi is up. Screens are captured when the page opens (`open: report.begin` in the schema). Details in `docs/bug-reports.md`. `report.collect` (a local tar.gz) remains for support.

## Layers (what a future DS/DSi build shares)
```
settings-app/shared/   portable C99, no console SDK      <- a DS/DSi build includes this directory
  applet.c/.h          navigation, layout, input and cue dispatch
  draw.c               drawing, glyph metrics, wrapping and pagination
  pagemodel.h          row/page types
  pages_gen.c          GENERATED from sysbridge/schema.py (pages, labels, ranges, choices)
  model.c/.h           page engine: load values, toggle/cycle/step, run actions, confirm + prompt hooks (sb_ui)
  sbproto.c/.h         request/reply codec (JSON lines), host-unit-tested
  sbtransport.h        the seam: one request line -> one reply line
settings-app/3ds/      3DS only
  source/main.c        screens, buttons, touch, swkbd
  source/transport_eternalos.c   the transport over the eos:sb service
  Makefile, app.rsf, build.sh, Dockerfile (devkitARM + makerom + bannertool)
azahar/overlay/src/core/hle/service/eternalos/   eos:sb (Azahar-only)
azahar/overlay/src/core/eternalos/               sb_client (socket transport), display, autores, layout_fit (portable pieces are pure headers)
```
**Transport.** `eos:sb` is an HLE service in the Azahar fork. Command 1 `Request(req_len, reply_cap, buf R, buf W)` copies the
request line to sysbridge's Unix socket on a worker thread (the emulated thread is not blocked; an update check can take seconds)
and writes the one reply line back. It does not parse either line. Command 2 returns the transport version (1). A melonDS build
implements `sb_transport` over its own mailbox and sends the same lines.

**Same messages as Azahar's own patches.** The app speaks the documented sysbridge API (`hello` first; the model checks `api == 1`).
New commands in this change are additive (no `api` bump): `settings.schema`, `profile.reserved_keys`, `report.collect`,
`about.get`, `about.licences`. New store keys are additive (no store-schema bump; defaults fill in). `settings.schema` returns every
key with type, range, default, label, `quick`, plus the pages, and the quick-overlay actions (`wifi.enable`, `power.sleep`,
`home.return`). Settings with `quick: true`: `display.brightness`, `audio.volume`, `audio.mute`, `screen.swap`.

## Install
`tools/install_app.py` puts the CIA where a 3DS keeps installed apps (SD by default: `sdmc/Nintendo 3DS/<id0>/<id1>/title/00040000/00d5b100`;
`--media nand` for NAND) plus its ticket, at image build time (`host/mac/mkimage.sh`, Linux `build.sh`). Title id `0004000000D5B100`.
The CIA contains no Nintendo code or assets.

## Tests
`tests/settings-app/run.sh` (codec, page model against a fake sysbridge, generated file fresh), `tests/azahar/run.sh` (AutoRes, layout
fit, JSON reader), `tests/unit/test_settings_keys.py` (keys, schema, report, about), `tests/unit/test_dev.py` (Developer page backend), `tests/ssh.sh` (VM), `tests/settings-app.sh` (VM, below).

`tests/settings-app.sh` boots the image, then (A) starts the app in selftest mode: it sends three requests through `eos:sb`, the replies
land in `sdmc:/eternalos-selftest.out`, and sysbridge holds the value that was set; (B) starts the app UI, opens Screen, sets Top screen to
Fill, and checks sysbridge reads `fill` and the top picture went from 665 px to the full 1279 px width; then puts HOME back. It starts the
app through a kiosk drop-in (`azahar -f <the app's .app>`), because walking HOME's icon pages by key presses is too timing-fragile under
llvmpipe to automate.

## Checked in the VM (Mac, Azahar 2127.1.1 arm64 + both patches)
- Launched from HOME by hand: the new title shows as an unopened gift ("ds-os system settings", Unwrap), then the icon and
  banner, then the app. Screenshot: `docs/img/settings-app-vm-screen-fill.png` (Screen page, Top screen = Fill, the picture widened).
- Live display: Azahar logs `ds-os: internal resolution Nx (auto)` as the controller steps 2 -> 3 -> 4 -> 3 -> 2 -> 1 under the slow
  software renderer, and `3x (3x)` after a fixed 3x is set. Screen modes apply on the 250 ms tick.
- The Updates page shows `ota_unavailable` in the VM: the guest has no OTA release config, which is the sysbridge's own reply.
- A title with no logo section makes HOME stop with a CardRemoved error at launch; the app's RSF uses makerom's built-in homebrew logo.

## RG DS device check
Stock Azahar (ROCKNIX) has no `eos:sb`, and it suspends the caller of `srvGetServiceHandle` for an unregistered service forever;
`srvSetBlockingPolicy` only covers a full port. An app that opened the service before its first frame therefore stayed black
(Azahar logs the wait only at Info level). The app now opens the service on its own thread, after every other service, and draws
from the first frame: "Connecting to the settings service..." for up to 2 s, then the "Settings service not available" page
on both screens. Close, B, A and a tap on Close exit to HOME (`tests/settings-app/noservice_test.c`). Full settings
transactions were checked on patched Azahar in the Mac VM.

Install on a device with `tools/install-app.sh <cia> <ssh-host>`: it sends the SD title dir (tmd + content, no `._*` files) and the
ticket, the whole state Azahar's CIA install makes (Azahar keeps no title.db for us), and removes a stale NAND copy of the title only
if it holds nothing but content files. Restart HOME afterwards so it lists the title.
