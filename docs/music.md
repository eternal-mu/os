# Music for 3DS Sound and DSi Sound

Connect copies tracks into one library on the card; EternalOS copies that library to where each Sound app reads. Both apps come from the user's own
system files; nothing of theirs is shipped, and nothing here is real music (tests use generated tones).

## What the apps play (Nintendo's own pages)
| | 3DS Sound | DSi Sound |
|---|---|---|
| Formats | MP3 (`.mp3`) and AAC (`.m4a .mp4 .3gp`) | AAC only (`.m4a .mp4 .3gp`); MP3 must be converted |
| Bitrate / sample rate | 16-320 kbps, 32-48 kHz | same |
| Folders | read from the SD card; anything in `Nintendo 3DS/` is invisible; 8 folder levels | 8 folder levels |
| Counts | 3,000 files shown, 100 per folder, 1,000 folders | 100 per folder; 3,000 total is a community figure (unverified) |
| Copy-protected files | won't play | won't play |

Sources: Nintendo support, "How to Save Music Files to an SD Card or microSD Card" (en-americas-support.nintendo.com a_id 307), Nintendo 3DS Sound page
(nintendo.co.jp/hardware/3dsseries/sound), Nintendo DSi support "Compatible file types" / "How do I play my music files on the Nintendo DSi?" (nintendo.co.uk
Support/Nintendo-DSi-XL-), dsibrew "Nintendo DSi Sound". Checked 2026-12-16 from search results; no hardware was used.

## Layout
* Library: `<storage>/eternalos/music/` (folders allowed, up to 5 deep), bridge files root **`music`**. Connect uses the ordinary file verbs.
* 3DS: copied to `<azahar>/sdmc/Music/EternalOS/` (Azahar's virtual SD). A copy, not a symlink: Azahar's sdmc is a plain host folder, but a copy needs no
  assumption about whether it follows links.
* DSi: copied to `<storage>/eternalos/dsi-sd/Music/EternalOS/`. DSi mode runs melonDS with `DSi.SD.Enable=true`, `DSi.SD.FolderSync=true`,
  `DSi.SD.FolderPath=<storage>/eternalos/dsi-sd`, image `<storage>/eternalos/dsi-sd.bin` (modes/common/modelib.py). Read from melonDS's `FATStorage.cpp`: at start it
  imports the folder into the image (new and changed files by size/mtime; files gone from the folder are removed), at stop it exports the image back. So the folder
  is written **only while melonDS is stopped**: a change made while it runs would be lost or undone at exit. The sync leaves the DSi copy `pending` and the mode
  switch to DSi runs it again just before melonDS starts (`ctl.music_sync`, `python3 -m music sync --force-dsi`).
* MP3 is **skipped for DSi** with reason `mp3_not_supported`. No conversion: `ffmpeg` is not in the image and isn't added for this.
* Files beyond 100 per folder (or 3,000 in all) are not copied; they are listed as skipped with `folder_limit` / `total_limit`.

## Safety
Each target has a manifest (`<storage>/eternalos/state/music-3ds.json`, `music-dsi.json`) of what a sync placed. Only those files are overwritten or deleted; empty
folders left behind are removed with `rmdir`, so a folder holding anything else stays. A file already at a destination that the manifest doesn't own is left alone
(logged). Manifest entries that are absolute or contain `..` are ignored. Symlinks and dotfiles in the library are ignored. A lost manifest leaves copies behind; it
never deletes anything else. Tests: `tests/unit/test_music.py`.

## Put checks (`music/check.py`, reasons as in `docs/sysbridge-api.md` > Music)
Refused at `PUT_BEGIN` and re-checked on the leading bytes, as game checks are: error 17 `GAME_REFUSED`, message `{"reason","message"}`.
`unknown_format` (not .mp3 .m4a .mp4 .3gp), `mismatch` (MP4 family without `ftyp` at byte 4; MP3 without an ID3 tag or frame sync), `bad_name` (dot-name),
`too_deep` (more than 5 folders), `no_space`.

## When it runs
Boot (`eternalos-music-sync.service`, before the kiosk), on every Connect put/delete in `music` (coalesced, like games sync), and before melonDS starts in DSi mode.

## Verified / not
* Unit tests (host): put checks, plan, delete safety, status, bridge command, DSi config, an end-to-end put of a generated AAC and MP3 tone.
* `tests/music-vm.sh`: VM check, **not run yet** (needs the arm64 image built; see its header).
* Unverified on hardware: that the Sound apps list files under `Music/EternalOS/`; that DSi Sound lists the files after folder-sync.
