# EternalOS FAQ

## What is EternalOS?

EternalOS runs from a microSD card on the Anbernic RG DS. It boots straight into the real DS menu, DSi Menu or 3DS HOME Menu using your own console's system files. Choose your starting menu in EternalOS Connect. Name, language, time and Wi-Fi networks are shared across the menus. Your stock system stays as it is.

## What do I need to supply?

Use your own system files and games. Choose a starting system in EternalOS Connect. You can add the other systems later. Copy your files to the drive labeled `ETERNALOS` as soon as the card is written, before you put it in the device. See [install](install.md).

- **DS:** Put `system/ds/bios7.bin`, `system/ds/bios9.bin` and `system/ds/firmware.bin` on the card.
- **DSi:** Use the two DS BIOS files above, plus `system/dsi/bios7i.bin`, `system/dsi/bios9i.bin`, `system/dsi/firmware.bin` and `system/dsi/nand.bin`.
- **3DS:** Put your keys and system software under `system/3ds/`. Connect checks the folder before copying.
<!-- home:psp -->
- **PSP menu (optional):** Pick your own PSP system update file (`EBOOT.PBP`) in Connect with your other files, and Connect copies it to `system/psp/EBOOT.PBP` on the `ETERNALOS` drive. To do it by hand, copy the file to that path. Without it the other menus work as usual and the PSP menu stays off.
<!-- /home:psp -->

EternalOS comes with its own software and open-source parts. You provide the console files from your own hardware.

## Where do I put my games?

Use these folders on the `ETERNALOS` drive.

- `games/ds` for `.nds` and `.srl`.
- `games/dsi` for `.dsi`, `.nds` and `.srl`.
- `games/3ds` for `.3ds`, `.cci`, `.cxi`, `.app`, `.cia` and `.3dsx`. Use decrypted cartridge images.

Put older console games in `games` or in subfolders such as `games/PSP`. Use `.iso`, `.cso` or `.pbp` for PSP. PlayStation needs a BIOS in `system/bios/ps1/`, and Saturn needs one in `system/bios/saturn/`. A BIOS is optional for GBA (`system/bios/gba/`), Dreamcast (`system/bios/dc/`), Atari 7800 (`system/bios/a78/`) and Pokémon mini (`system/bios/pokemini/`).

The folders `system/bios/lynx/`, `system/bios/coleco/`, `system/bios/intv/` and `system/bios/msx/` are reserved for systems still in testing. Adding files there will not enable them in this beta.

## What works on DS and DSi?

DS and DSi each have their own Settings app and EternalOS Games list. DSi can start at the DSi Menu. TWiLight Menu++ is another home you can use with the DSi files.

<!-- home:psp -->
## How do I use the PSP menu?

Switch to it from the DS menu, DSi Menu or 3DS HOME Menu: open **EternalOS Settings** (in the 3DS HOME Menu, **Settings → About → Switch System**) and pick **PSP**. It is grayed out until your PSP system update file is on the card. PSP games from `games/` (`.iso`, `.cso`, `.pbp`) show under **Game → Memory Stick**, a few seconds after you add or remove one. Pick one and it starts.

The PSP menu uses both screens. The menu is on the top screen. The lower screen is a panel of nine touch zones: L, HOME, R, Square, Menu (triangle), Back (circle), OK (cross), Select and Start. The RG DS buttons work as well. Tap **HOME**, or hold HOME for 1 second, for the overlay: **Resume**, **Close** or a switch to the DS menu, DSi Menu or 3DS HOME Menu. A menu whose files are missing is grayed out.

PSP games keep their saves in the PSP menu's own memory stick folder on the card. Switching menus or updating EternalOS does not touch them. Wi-Fi networks you add in the PSP menu are shared with the other menus, and so are your name, language and time zone.
<!-- /home:psp -->

## What do the buttons do?

- Tap HOME during a game to return to the menu or games list you launched it from.
- Hold HOME for 1 second to open the in-game overlay. Press **HOME + R** to take a screenshot.
- Tap Power or close the lid to sleep. After about 3 hours asleep or at low battery, EternalOS can save your place and power off. Power on to resume if EternalOS saved your place. See [Known issues](known-issues.md) for sleep limits.
<!-- home:psp -->
- In the PSP menu, a game that is running when EternalOS powers off from sleep resumes too. Resuming this way turns hardcore off for that session.
<!-- /home:psp -->

## Does it have achievements?

RetroAchievements are available for DS, DSi and classic console games. Add your RetroAchievements login under **Settings → Controls** in the DS Menu or DSi Menu, or **Settings → Overlay** in the 3DS HOME Menu.

<!-- home:psp -->
PSP games track achievements too, with the same sign-in, so there is nothing to enter again. The **Hardcore** row covers DS, DSi and PSP games. In hardcore you cannot load a saved state.
<!-- /home:psp -->

## Does Wi-Fi play work?

Wi-Fi works for setup and updates. Join a network in the DS menu, DSi Menu or 3DS HOME Menu, and the handheld and the other menus use it. Local play between EternalOS devices has not been tested yet, and internet services for DS games are experimental.

## How do updates work?

In the DS menu, DSi Menu or 3DS HOME Menu, open **EternalOS Settings → Updates**. Save and close any game and plug in power first.

Choose **Check for updates**. If a newer version is available, choose **Install update** and confirm. Leave power connected until EternalOS restarts. See [Recovery](recovery.md) if an update fails.

Under **Update channel**, choose **Stable** for tested releases or **Beta** to try changes sooner. Beta is the default on the RG DS.

## Do my settings carry over between menus?

Yes. Wi-Fi, name, birthday, language and color you set in the DS menu, DSi Menu or 3DS System Settings reach the handheld and the other menus. The clock and time zone change only in EternalOS Settings.

## Why does Settings ask me to press L+R?

Sensitive changes need L+R held together to confirm, so a stray tap cannot make them.

## How do I change the theme?

Pick one in EternalOS Settings and confirm. The menu restarts behind the logo and the theme applies right away.

## How do I report a bug?

Open **Settings → Report a Problem**.

- In DS or DSi, choose **Collect logs**. Use **Where is my report?** to see the saved file's location. The archive contains raw logs and settings. Review it before sharing.
- In 3DS, pick a category, choose whether to include screenshots, then select **Send Report** and enter a note. EternalOS gives you a report code. If the network is down, the report can be queued for later. EternalOS removes game names, Wi-Fi names and addresses from the logs. Anyone can send a report.

## How do I go back to the stock system?

Power off and remove the EternalOS card. See [Recovery](recovery.md).

## Do my settings carry over between systems?

Yes. Settings you change in any home carry over to the handheld and the other homes: your name, birthday, language, the time and your saved Wi-Fi networks. Change one in the DS menu, the DSi Menu or the 3DS HOME Menu, or in EternalOS Settings, and the others show it the next time you switch.
