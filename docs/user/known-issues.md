# Known issues (RG DS beta)

## Setup and the home menu

- **First start takes longer.** When EternalOS shows **Setting Up**, keep the device on while it prepares your system files. If you copied many files to the `ETERNALOS` drive before the first start, it also moves them while it makes the drive as big as the card. This can take a few minutes. The first run of your chosen system may ask its own setup questions.
- **Changing theme restarts the menu.** The screen shows the logo for a moment.
- **Settings service not available.** Press B or HOME to close Settings and try again after a restart. If it keeps happening, collect a report.

<!-- home:psp -->
- **The PSP menu has not been tried on a real RG DS yet.** The lower-screen touch zones and the switch back to the other menus are the parts to watch. If a tap lands in the wrong zone, collect a report.
- **A game added while the PSP menu runs shows up after a few seconds,** and the menu blinks once when it does.
- **Resuming a PSP game after a long sleep turns hardcore off** for that session, because it loads a saved state.
<!-- /home:psp -->

## Screen and picture

- **A brief black screen or fade when a game starts.** Give it time to load. If it stays black, see [Recovery](recovery.md).
- **Auto resolution can vary.** If a 3DS game looks blurry or runs slowly, try setting **Settings → Internal Resolution** by hand. In DS and DSi, use **Settings → Display → 3D Resolution**.

## Games

- **Speed varies.** Some games run slowly, especially on 3DS. Try a lower internal resolution.
- **Classic consoles have had limited testing on the RG DS.** NES, SNES, Game Boy, Game Boy Color, GBA, Genesis and PC Engine have been tested. Dreamcast is turned off in this beta (its test disc did not start). PlayStation, Saturn, Master System, Game Gear, SG-1000, Atari 2600, Atari 7800, Neo Geo Pocket Color, WonderSwan, WonderSwan Color and Pokémon mini show up but have not been play tested yet.
- **Atari Lynx, Neo Geo Pocket (monochrome), ColecoVision, Intellivision, MSX and Sega CD are hidden.** We could not verify play and a return to HOME on these systems.
- **N64 is hidden in the beta.** N64 games do not show up in the menu.
- **PlayStation and Saturn need your own BIOS files.** See the [FAQ](faq.md) for the folders.
- **PlayStation packages in `.pbp` format do not show up.** PSP `.pbp` files do.
- **A 3DS game may close unexpectedly.** Try starting it again from the HOME Menu.
- **Wi-Fi play is experimental.**

## Sleep and battery

- **Sleep and lid wake are still being tested on the RG DS.** If it will not wake, see [Recovery](recovery.md).
- **RetroAchievements Hardcore limits game-state saves.** If the battery runs low in Hardcore, EternalOS can power off without a state to resume.

## Updates

- **Close games before updating.** From the DS menu, DSi Menu or 3DS HOME Menu, open **EternalOS Settings → Updates**. Choose **Check for updates**, then **Install update** if available.
- **Update checks expire.** Update information lasts 90 days. If a check says it is out of date, try again later.
- **Installing updates on the device is new in this beta.** Checking works, but this is the first release where an update installs on the card itself. Back up your saves first (see [Recovery](recovery.md)).
- **A failed update can take several boot attempts to roll back.** Back up your saves before updating. See [Recovery](recovery.md) if the device gets stuck.

## Where to report

Open **Settings → Report a Problem**. See the [FAQ](faq.md) for the steps on each system.
