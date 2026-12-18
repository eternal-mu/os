# ds-os settings app (3DS homebrew)

A native 3DS title (CIA, an icon on HOME) that edits **only what Nintendo's System Settings does not have**. Wi-Fi, brightness,
volume, sleep, date/time and the rest stay in Nintendo's own Settings and are not duplicated here. The one deliberate overlap is
updating: it works from either menu, and ours shows more (changelog, channel).

The HOME applet uses the EternalOS two-screen layout. Move with the D-pad, open a page with A or a tap,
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
The infinity mark is our own artwork. Rebuilding the CIA uses the checked-in atlas and PCM clips.

The normal build sends short synthesized mono samples to ndsp through the system mixer, which handles
volume and mute. Missing DSP support leaves the UI usable. For a bench, run
`SILENT_BENCH=1 settings-app/3ds/build.sh` and use **eternalos-settings-silent.cia**. That target logs cue names
to `sdmc:/eternalos-cues.log` without initializing ndsp. It has a separate output name to prevent cache reuse.
The integer slider test uses a fixture because brightness and volume belong to the quick overlay.

## Pages (v1) and where each value lives
All values are sysbridge keys or commands (`docs/sysbridge-api.md`); the app keeps no state of its own. The single source of
keys, ranges, defaults, labels and page layout is `sysbridge/schema.py`; `tools/gen-pages.py` turns it into
`settings-app/shared/pages_gen.c`, and the 3DS applet's labels and descriptions into `applet_text_gen.h` (a test fails when either is stale).

| Page | Rows | sysbridge | Range / default | Read by |
|---|---|---|---|---|
| Updates | version, state, changelog, channel, auto-update, check, install, roll back | `ota.status`, `ota.check`, `update.start`, `update.status`, `update.reboot`, `ota.rollback`, `ota.channel`, `ota.auto` | channel stable\|beta; auto on | the OTA engine (`ota/`) |
| Overlay | enable, hotkey | `overlay.enabled`, `overlay.hotkey` | bool, **on**; a reserved key from the device profile or `default` (= the profile's first one) | the quick overlay (sibling agent; it only reads) |
| Screen | top, bottom, Integer scale | `screen.top.mode`, `screen.bottom.mode`, `screen.integer` | fit\|fill\|matched, **fit**; Integer scale bool, **off** | Azahar, live (`azahar/overlay/.../eternalos/display.cpp`); melonDS via `modelib` |
| Screen | Appearance | `ui.appearance` | dark or light, default **dark** | Settings and quick overlay |
| Internal resolution | resolution | `gfx.resolution` | auto\|1x\|2x\|3x\|4x, **auto** | Azahar, live |
| Report a problem | send report (note, category, screenshots toggle) | `report.send` (docs/bug-reports.md; `report.collect` remains) | | the reply's `message` is shown (sent code, or queued) |
| Developer | SSH over USB, SSH over Wi-Fi, USB debugging (adb), adb status, addresses, show password, new password, host key | `dev.ssh.usb`, `dev.ssh.wifi`, `dev.adb.usb`, `dev.adb`, `dev.status`, `dev.password`, `dev.password.new` | USB **on**, Wi-Fi **off**, adb **off**; password random per device | sysbridge (`sysbridge/dev.py`, `docs/dev.md`) |

**Held requests (SR-06).** Showing or renewing the password and turning SSH or adb on do not happen at once: the device answers `confirm_pending`, the app shows "<what>? Hold L + R for 2 seconds to confirm, press B to cancel." and asks `confirm.status` every ~300 ms (`sbm_poll_confirm`; the 3DS applet from `app_tick`, the DS and DSi applets from `ui_poll`, four times a second while waiting). When the person has held the chord the row reads On (or the password appears); B, Back, Esc or 30 s refuses: "Not confirmed. Nothing was changed." Another request meanwhile shows the device's own sentence ("Another confirmation is waiting..."). Tests: `tests/settings-app/model_test.c` `confirm_flow`.
| About | version, device, licences | `about.get`, `about.licences` | | |

Boot mode (DSi/DS) is hidden until those modes exist. `screen.swap` (panel swap) exists as a store key for the overlay and has no row here.

- **Screen modes.** **Fit** (was "Original"): the largest size that keeps the system's shape, centred, bars elsewhere (Azahar's own
  layout on 3DS). **Fill** stretches to the panel. **Matched**: both screens use ONE physical scale (mm per emulated pixel), the largest that fits
  both panels, so the pictures keep the console's relative size (DS: both 256x192 identical; 3DS: 400x240 and 320x240 share one pixel size). It needs
  each panel's physical size (`size_mm` in `devices/*.screens.toml` -> `/etc/eternalos/screens.json` -> sysbridge `display.panels`); without it Matched is Fit.
  Choosing Matched on either row sets both (the store does it, `schema.screen_coupling`); moving one row off Matched sets the other to Fit.
  On one panel (stacked / one window) Matched = one scale for both, sized so the pair fits.
- **Integer scale** (`screen.integer`, one switch for both screens, off by default): rounds the chosen scale DOWN to a whole number of pixels. With Fit:
  the largest whole multiple that fits. With Matched: the limiting screen gets a whole number, the other matches its physical size. Fill ignores it;
  while both screens are Fill the row shows "Not with Fill" and cannot change (`gate` in `schema.META`, drawn by `settings-app/shared/model.c`); with
  Fill on one screen it applies to the other screen only. A "slot" is the whole window per window in the separate-windows layout, and the upper/lower
  half of the window in the stacked (Default) layout. Other Azahar layouts are left alone.
- **Saved settings migrate** (store schema 2): `original` -> `fit`; `integer` -> `fit` + Integer scale on.
- **The maths** lives twice, kept in step by tests: `azahar/overlay/src/core/eternalos/layout_fit.h` (3DS; `tests/azahar/eternalos_test.cpp`) and
  `sysbridge/screenfit.py` (melonDS; `tests/unit/test_screen_modes.py`). melonDS has no custom size, so `melonds/patches/0006-eternalos-matched-scale.patch`
  adds `Window<N>.MatchedW/H` (the picture as a fraction of the window); `modelib.window_screen_cfg` fills it. Classic consoles (RetroArch) use Fit/Fill +
  the same `screen.integer` key; Matched does not apply to one screen.
- **Panel sizes** (inputs to Matched): RG DS two 4.0" 4:3 640x480, 81.28 x 60.96 mm (`devices/rgds.screens.toml`, from spec, unmeasured). Retroid Pocket Duo
  (no screen map yet, from spec, unmeasured): top 5.5" 16:9 1920x1080 OLED (~121.7 x 68.6 mm), bottom 4.5" 4:3 1280x960 OLED (91.44 x 68.58 mm). Duo Lite: same top,
  bottom 4.2" 1280x960 (85.34 x 64.01 mm). Put them in `devices/<name>.screens.toml` as `size_mm` when that map exists; `tests/unit/test_screen_modes.py` already
  holds the Duo numbers (DS Fit top 1440x1080 / bottom 1280x960; Integer 1280x960; 3DS Fit top 1800x1080, Integer 1600x960; Matched within a pixel or two of Fit).
- **Internal resolution Auto.** Every 250 ms the emulation thread reads the host time spent on the last emulated frame and feeds
  `EternalOS::AutoRes` (`azahar/overlay/src/core/eternalos/autores.h`, pure, host-tested): 1 s windows; down after 2 windows above 90 %
  of the frame budget (at once above 125 %); up only after 10 windows where the predicted next-level load (`load * ((n+1)/n)^2`) stays
  under 72 %; a level that failed within 30 s of being entered is not retried for 120 s. Steps 1x-4x, starts at 2x.
- **Report a problem.** Category, screenshots toggle and Send Report (note on the keyboard): a scrubbed bundle is uploaded anonymously or queued until Wi-Fi is up. Screens are captured when the page opens (`open: report.begin` in the schema). Details in `docs/bug-reports.md`. `report.collect` (a local tar.gz) remains for support.

## Layout, theme and checks (3DS applet)
- **One list grid** (`settings-app/shared/applet.h`, `app_box`): rows are 30 px tall on a 36 px pitch, 256 px wide at x=32, five visible between the
  top margin (y=14) and the tab strip (y=214); a short list is centred. A page with more rows scrolls with the focus (About, Developer, Overlay, Crash
  reports, Classic consoles, Updates); a scroll bar shows in the card's right margin and a tap in that margin steps up or down. Updates and Report keep
  their hero button pinned on top and scroll the three rows under it. Choice lists show five options and scroll the same way. Nothing is squeezed to fit.
- **Colours** come from one palette, `settings-app/shared/palette.h` (RGB, dark and light), used by the 3DS applet (`draw.c`), the DS/DSi applets (`theme.h`
  includes it) and the Games cart. No page code has a colour of its own. `tests/settings-app/palette_test.c` checks text >= 4.5:1 on every surface it is
  drawn on in both themes (disabled text >= 3:1, focus ring >= 3:1). The fill colour `violet` is #7E50F0 (white text 4.9:1), a little deeper than the
  Qt overlay's #8B5CF6 (4.2:1 with white); the Qt overlay and `mockups/` keep theirs.
- **The theme reaches an open applet.** `ui.appearance` (`dark`|`light`, sysbridge store) is read at start, when Appearance is saved, and again about
  once a second while the applet runs (`app_tick` in 3DS `main.c`, `ui_poll` in the DS/DSi `main.c`), so a change made in the quick overlay or in
  another applet restyles an open applet within a second. A failed poll changes nothing and shows no error.
- **Checks.** `tests/settings-app/layout_test.c` (grid, window, scrolling, touch gutter, label + value fit), `palette_test.c` (contrast),
  `model_test.c` (`theme_follows`), `render3ds.c`: renders every page, row, choice and message of the 3DS applet in both themes against a real sysbridge
  (`tests/settings-app/nds/fake_bridge.py`) and fails on an overflowing static string; PNGs land in `results/private/settings-app/` (a directory
  argument to `run.sh` changes it). The DS/DSi host test does the same for both looks (`tests/settings-app/nds/run.sh`, label widths included).

## Layers (what a future DS/DSi build shares)
```
settings-app/shared/   portable C99, no console SDK      <- a DS/DSi build includes this directory
  applet.c/.h          navigation, layout, input and cue dispatch
  draw.c               drawing, glyph metrics, wrapping and pagination
  pagemodel.h          row/page types
  pages_gen.c          GENERATED from sysbridge/schema.py (pages, labels, ranges, choices)
  applet_text_gen.h    GENERATED from sysbridge/schema.py (home tiles, page menus and their descriptions; included by applet.c)
  palette.h            the one colour palette, dark and light (also the DS/DSi applets and the Games cart)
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
- Launched from HOME by hand: the new title shows as an unopened gift ("ds-os system settings", Unwrap), then the Fold icon and
  banner, then the app.
- Live display: Azahar logs `ds-os: internal resolution Nx (auto)` as the controller steps 2 -> 3 -> 4 -> 3 -> 2 -> 1 under the slow
  software renderer, and `3x (3x)` after a fixed 3x is set. Screen modes apply on the 250 ms tick.
- The VM has no OTA release config. Settings shows “Updates unavailable” when sysbridge replies `ota_unavailable`.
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
