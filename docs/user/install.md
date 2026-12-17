# Install EternalOS

You need:

- An Anbernic RG DS, charged.
- A microSD card of **16 GB or more** (a smaller one, such as 8 GB, will not work) and a card reader. Writing the card erases it, so back it up first.
- A computer. Web install needs Chrome or Edge on it, and a USB data cable. Manual works with any browser.
- Your own system files (BIOS, firmware and keys dumped from a console you own) and games. EternalOS includes neither. The [FAQ](faq.md) lists the files.

1. Open [EternalOS Connect](https://eternal.mu/os/install/) on a computer and write the EternalOS image to the card.
2. Right after the card is written, put your files on the `ETERNALOS` drive that shows up on the computer. If it does not show up, take the card out and put it back in. Choose **Web install** and Connect copies them for you (Chrome or Edge), or choose **Manual** and copy them yourself:
   - Your system files for the DS, the DSi and the 3DS go in `system/ds/`, `system/dsi/` and `system/3ds/`. You need a complete set for each system you want to start. The [FAQ](faq.md) lists the files.
   - Your games go in `games/ds/`, `games/dsi/` and `games/3ds/`.
<!-- home:psp -->
   - Optional: your own PSP system update file (`EBOOT.PBP`) turns on the PSP menu. In Connect it is a step you can skip, and Connect copies it to `system/psp/EBOOT.PBP`. By hand, copy it to that path. PSP games (`.iso`, `.cso`, `.pbp`) go in `games/`, for example `games/PSP/`.
<!-- /home:psp -->
3. Connect asks your language and, if you want, your Wi-Fi name and password. Pick them now and EternalOS skips its own language and Wi-Fi setup screens.
4. Eject the card, put it in the RG DS and power it on.

You do not need to start the device before you copy your files. The first start is the only one that takes longer, a few minutes: EternalOS makes the `ETERNALOS` drive as big as the card and puts your files back. Keep the device on and charged until the first start finishes. Your files are copied back and checked before EternalOS goes on. EternalOS has no setup screens of its own. If you set the language and Wi-Fi in Connect, the handheld starts with both ready, and EternalOS removes your Wi-Fi password from the card after the first start. The console you start in still shows its own first-run setup for the rest, such as your name and birthday, and the other menus share what you enter there.

A few things to know:

- The `ETERNALOS` drive is 1 GiB when you write the card. Copy up to about 900 MiB before the first start. You can copy more after it, because the drive then fills the whole card.
- If your files do not fit in the room EternalOS has for the move, it leaves them as they are and the drive stays at 1 GiB. Remove some files, or copy the rest after the first start.
- If the device loses power during the first start, switch it on again. It carries on where it stopped and none of your files are lost.
- To go back to the stock system, power off and remove the card. See [recovery](recovery.md).
