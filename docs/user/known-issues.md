# Known issues (RG DS beta)

This list is only what you may notice. It will change.

## Not tested on every device yet

Parts of EternalOS have been tested in a virtual machine and on one RG DS, not on many. Expect rough edges.

## Setup and the home menu

- **The first home menu start asks a few questions.** Answer them once. Workaround: choose the defaults.
- **First start is slow.** Home can take about 20 seconds to appear. Wait; do not power off.
- **"Settings service not available" page.** Open Settings again after a restart. If it stays, send a bug report.

## Screen and picture

- **A brief black screen or fade when a game starts.** It should clear on its own. If the screen stays black, hold power for 10 seconds.
- **Picture size.** Auto resolution is still being tuned. In Settings, set the internal resolution by hand if a game looks blurry or runs slowly.

## Games

- **Speed varies.** Some games run slowly, mostly 3DS ones. Lower the internal resolution.
- **Classic systems: speed is not measured yet.** The older console systems work, but we have no speed numbers for them.
- **Nintendo 64 is hidden in the beta.** It does not show in the menu.
- **PlayStation and Saturn need your BIOS.** Add a BIOS file from your own console, or they will not start.
- **PSP finds `.iso` and `.cso` files only.** A `.pbp` file is not detected. Convert it or use another format.
- **A rare crash.** The 3DS emulator sometimes closes by itself. EternalOS goes back to the home menu. Start the game again.
- **DSi has no Menu icon.** Start DSi games directly.

## Features that are not ready

- **Achievements.** In progress for DS and DSi. None for 3DS.
- **Online play.** Not reliable. Do not count on it.
- **Save export in Settings.** Being built. Until it lands, copy the `saves` folder from the card.

## Sleep and battery

- **Sleep and the lid** are still being checked on the device. If it will not wake, hold power for 10 seconds, then power on.

## Updates

- **Updates are new.** If an update fails, the device restarts a few times, then returns to the old version. See Recovery. Back up your saves first.

## Where to report

Open Settings, then Report a Problem. See the FAQ.
