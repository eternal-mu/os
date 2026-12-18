# Home settings: one set for the handheld and every home, both ways

**The rule (Kyle 2026-12-17, binding).** A value comes only from the user: a home's own first-run or settings screen, or EternalOS Settings when the user changed it there. The store is a relay, nothing more.
- Nothing the user never set is ever written into a home. A home with no shared value yet runs its own native onboarding, as before. An EternalOS default (the nickname `EternalOS`, birthday `1-1`, language `en`, no colour) never reaches a home and never replaces a value that came from one.
- Writing into a home before it starts is only how a home that did not see a change learns it: the DS and DSi firmware user settings and the 3DS config are read when the home boots.
- Once one home's onboarding has set name, birthday or language, the other homes are given those values at their next start, so the user is asked once (`docs/native-onboarding.md`).

Code: `sysbridge/homesync.py` (read-back, push, clock, `wifi.join`, `apply`), per-key stamps and `user_set()` in `sysbridge/store.py`, writers in `modes/common/guestcfg.py`, the switch hooks in `modes/common/modelib.py` and `runtime.py`.
Tests: `tests/unit/test_homesync.py`, `tests/unit/test_homeshare.py`, `tests/unit/test_homesync_other.py`, `modes/tests/test_modes.py` (class `Onboarding`).

## Every setting, before and now

"Real" = reaches the handheld. "Guest only" = stays in the home's own file. "Overwritten" = the next start put the host value back. Lines marked **device check** are written from the documented formats (GBATEK, 3dbrew) and the code, and were not run on a device or in the VM.

| Setting | Before (3DS / DSi / DS) | Now |
|---|---|---|
| Name | Guest only / overwritten / overwritten (the 3DS kept its own, round 1 read it back) | **Shared both ways, all three.** Home -> store when the home's file changed later than the key. Store -> home at every start, only if the user set it: DS and DSi through the melonDS launch override (`_user_overrides`), 3DS by writing the config's name block (device check) |
| Birthday | same | same as name |
| Language | same | same as name (ja, en, fr, de, it, es; the 3DS id numbering is the same) |
| Favorite color | n/a / overwritten / overwritten | Both ways in the DS and DSi (read back, then the launch override). The 3DS has none |
| Country | guest only (region is the installed HOME's) | **Not shared, on purpose:** the country belongs to the HOME's region and has no EternalOS setting; writing one could contradict the region. Read, not applied |
| Date and time | guest only / overwritten / overwritten (the clock followed the host) | **Shared both ways.** A time set in the 3DS System Settings, the DSi or the DS menu moves the handheld's clock when the home stops (or at the next start if the stop was missed); every home then shows it. If automatic network time was on it is turned off, exactly as EternalOS Settings does, and the sync answer says `ntp_off` and the log says "automatic time turned off" (no values). Device check: the 3DS user time offset block (milliseconds, 3dbrew) and melonDS' saved `[Instance0.RTC] Offset` (seconds) |
| Time zone | none in any of these homes / same | **No home has a zone screen** (3DS, DSi and DS set date and time only), so there is nothing to read; the zone is EternalOS Settings' and every home follows it (`TZ`, the Linux zone). `HomeSync.apply` takes a zone for the PSP home |
| 12 / 24 hour, date order | none in any of the three | **Not in these homes.** The store keys `time.format` (12h, 24h) and `time.dateformat` (mdy, dmy, ymd) exist for the PSP home (`apply`) |
| Wi-Fi networks | 3DS: real (the Wi-Fi service joins through sysbridge) / DSi and DS: guest only | **Shared both ways in all three.** The handheld's saved networks go into each home's slots: 3DS slots 1-3 (slot N is the handheld's slot N), DS menu slots 1-3 (open and WEP with a 5 or 13 character, or 10 or 26 digit, key), DSi Menu WPA slots 4-6 (and open/WEP in 1-3). A network saved in any home is stored in the handheld's slots at that look and joined, then written into the other homes at their next start. Connections a home already had before round 1 are offered at the first look too |
| Brightness | 3DS: real / DSi: guest only (stale) / DS: guest only | 3DS: real both ways (the GSP patch). **DSi: real both ways** (the melonDS hook follows the store and sets it, `eternalos_hooks.cpp`). DS: the DS menu has no brightness control |
| Volume | guest only / guest only / n/a | **Cannot be shared yet.** The 3DS volume slider already follows the handheld (the Azahar HLE reads `audio.volume`) but the home has no control that writes back (the slider is hardware on a 3DS; Azahar has none the guest can move). The DSi volume lives in the power chip; following it needs a melonDS patch and build. The DS menu has no volume control |

## How sharing works

EternalOS keeps one copy of each shared setting. Think of it as a noticeboard: whoever changed something last pins the newest note, and everyone reads from it.

1. **A home stops.** sysbridge reads that home's own settings files (the 3DS config, the DS and DSi firmware, the DSi system file, melonDS' saved clock). Anything that changed since the last look is compared with the noticeboard: the newer change wins, by the time each was written.
2. **A home is about to start.** sysbridge reads it again (it catches a crash), then gives it what the user set elsewhere: name, birthday, language, colour, and the handheld's saved networks. A file that would not change is left alone, a file that cannot be read is left alone, and nothing is written while that home runs.
3. **A time change** a home made is added to the handheld's clock once. Before the next start the home's own clock offset is set back to zero, so the same change never counts twice.
4. **A network saved in a home** is stored in one of the handheld's three slots as soon as it is seen, so it shows up in every other home at its next start, and the handheld joins it.

**Who owns a home's files:** the session user, always. `sysbridge` runs as root, so every file it creates or replaces in a home's folder (the 3DS config savegame, a DS or DSi firmware copy, an emulator ini) is handed to the owner of that folder (`safeio.write_atomic(owner=...)`), and a root-owned file left by an earlier run is handed back at the next write; otherwise the home could not save its own settings. At boot `state.sh own` fixes the folders (never `data/` or `system/`, never a file).

Safety rules (every write): tests first; a missing, empty or malformed file changes nothing and logs one line with no value; files are written to a temp file in the same folder, synced and renamed over the old one (owner and mode kept); a symlink or the user's own original is never written; nothing is written to a running home's files; passwords go only into the home's own slot and NetworkManager (the saved state holds only keyed hashes, never a password); no Nintendo code or assets are written, only the documented user fields.

**3DS: live answer, with the file rewrite as the fallback.** Azahar's config service (CFG) answers three blocks from sysbridge when the user set them: the name (`0x000A0000`, the first 10 UTF-16 units; the rest of the block stays the file's), the birthday (`0x000A0001`) and the language (`0x000A0002`). It asks `homes.cfg` (at most once a second; a sysbridge that is down is retried every 5 s, never stalling the emulation thread) and only fields the user set are in the answer (`HomeSync._shared_3ds`, the same function the pre-start rewrite uses). Nothing set, sysbridge down or refusing, or a malformed value: Azahar answers from its own config file as before. A change a title makes with CFG's `SetSystemConfig` (3DS System Settings) goes to `homes.cfg_put` at once (only the block that really changed, a value the 3DS would not hold is not sent), so a name changed in 3DS System Settings reaches the DS and DSi at their next start without waiting for the 5 s file poll; a language the store has no name for (ids 6 to 11) stays in the 3DS config only. Azahar's own start-up writes (the region's language, the first-boot hand-over) never go to the store. Code: `azahar/overlay/src/core/eternalos/cfg_live.h` (host test `tests/azahar/cfg_live_test.cpp`), `azahar/patches/0011-cfg-live.patch` (wiring test `tests/unit/test_azahar_cfg_patch.py`), sysbridge `homes.cfg` / `homes.cfg_put` (`tests/unit/test_home_cfg_live.py`; `homes.cfg_put` is refused from a guest).

**Still file-only on the 3DS, and why.** The pre-start rewrite stays for everything else: the Wi-Fi connection slots (a 3DS title lists them from the config blocks; the connection itself is already live through the AC patch and `wifi.join`), the clock offset (zeroed in the file; Azahar's clock is the handheld's own), colour (the 3DS has none) and country (not shared on purpose). It also keeps writing name, birthday and language, so a start without sysbridge, or an older Azahar build, behaves as before. The config file is written only by the pre-start rewrite and by Azahar itself, never by `homes.cfg` or `homes.cfg_put`. A value the user picks in a home's own settings counts as set even when it equals the EternalOS default (English, `1-1`, the name `EternalOS`): the read-back stamps any field that changed in the home's file since the last look (`HomeSync._set(..., touch=True)`), and so does `homes.cfg_put`. A field the home did not change is never stamped.

## What runs when

`HomeSync.sync(home, phase)`, reached as sysbridge `homes.sync {home?, phase?}`:

| Where | When | What |
|---|---|---|
| `modelib.switch` -> `settings_sync("stop")` | right after the home stopped | read back (fields, networks, clock) |
| `modelib.switch` -> `settings_sync("start", mode)` | after `prepare`, before `write_config` | read back, then push into the home |
| `eternalos-azahar` heredoc | before every Azahar start | same as "start" for the 3DS |
| Azahar CFG, while the 3DS home runs | each config read (at most 1 a second) and each System Settings write | name, birthday, language answered from the store; a change sent back (`homes.cfg`, `homes.cfg_put`) |
| poll thread (every 5 s, a `stat`) | while the home runs | fields and networks only (a connection saved in a menu is joined at once); never the clock, never a write |

Rules: the first look at a home is a baseline for fields (nothing applied), but its existing connections are offered; the store keeps an epoch stamp per key (`stamps`), the newest write wins; a value equal to the store's is skipped; the store is written first, then the baseline; a clock change older than the last EternalOS `time.set` is dropped (`note_clock`); a clock change under 10 seconds, over 10 years, or landing outside 2000-2100 is dropped. Known edge: if a home moves the clock back by months, later stamps compare against the new clock.

### Wi-Fi from the homes

Hook: the guest's own save (melonDS writes slots into `state/ds|dsi/firmware.bin`, Azahar into the config). A slot is new when its keyed hash (HMAC-SHA256, 0600 key file `homesync.json.key`) is not in the baseline. A new network goes to `join_network`: the slot already holding that name, else the first free, else slot 3, unchanged slots are not rewritten, then `wifi.connect`. A failure (wrong password, no signal, radio off) is logged without the password and the slot kept. 16-byte WEP has no NetworkManager equivalent and is skipped. A DS or DSi slot already holding a different connection is never overwritten (no room: one log line); a 3DS slot is replaced only when the connection in it is one the handheld also holds.

**Connection test.** The guest's test goes through melonDS' NAT (libslirp), which uses the host's sockets, so with the host link down the Internet stage already failed and with it up it passed. The scan, association and
DHCP stages used to always succeed (melonDS' built-in access point), so the guest could not show "not connected" before the Internet stage. `melonds/patches/0008-eternalos-wifi-gate.patch` closes that: while
sysbridge `wifi.status` says `linked=false` (also when Wi-Fi is switched off) the emulated access point is silent. The DS menu and DSi settings then fail at the first stage with the console's own message.
- **DS** (`WifiAP`): `SendPacket` drops everything the guest transmits and `RecvPacket` returns nothing (no beacons, no replies), and an association made before the drop is cleared, so the guest must join again once the link is back.
- **DSi** (`DSi_NWifi`): no BSS info event on a scan, `WMI_ConnectToNetwork` never answers, and nothing is sent or received.
- **Link source** (`melonds/eternalos/wifi_gate.h`, host-tested by `tests/melonds/wifi_gate_test.cpp`): the sysbridge poll thread asks `wifi.status` every 2 s at most; the emulation thread only reads two atomics per packet, never a socket. **Fail open:** sysbridge missing, an error reply, a reply without a `linked` flag, or a "down" not refreshed for 10 s all count as linked, so a working setup is never broken.
- **Not covered:** a handheld that is online only through Ethernet has `wifi.status linked=false` and so also gets "not connected" in the DS and DSi menus; the 3DS side is unaffected (it has its own Wi-Fi layer). Needs a device check on a handheld (link up, link down, link back during a test): not run in this round.

### Interface for the PSP home

```
{"cmd":"wifi.join","ssid":"...","security":"open|wep|wpa|wpa2","passphrase":"...","hidden":false,"connect":true}
 -> {"slot":1,"linked":true}            (or "error":"bad_password|not_found|rfkill|...", slot kept, linked false)

{"cmd":"homes.apply","home":"psp","mtime":1800000000,"values":{"nickname":"Pia","language":"fr","birthday":"7-4","zone":"Europe/Paris",
  "time_format":"24h","date_format":"dmy","epoch":1800000000}}
 -> {"changed":["user.nickname",...],"clock":true,"ntp_off":true}
```
`homes.apply` is refused from a guest (`guestpolicy`). Last write wins by `mtime` (default now); a refused value is dropped alone; `epoch` sets the clock like `time.set`.

Input is checked before anything is touched (SSID 1-32 bytes, passphrase 8-63 characters or 64 hex for WPA, 5-26 for WEP, none for open). For a home that keeps settings in a file, add
a branch to `HomeSync._read` (the PSP home's is `_read_psp`: `ppsspp.ini`, store keys already, no access points) that returns `{"fields", "aps", "mtime"}` and put its name in `HOMES`; the baseline, stamps, last-write-wins and join logic are shared.

### Other Menu (home `other`, off on the RG DS and not in the beta; layouts read from a real store, 2026-12-17)

The Other home runs the user's own Other Menu under Other (`docs/spikes/other-other-menu.md`). `HOMES` has `other`; `sysbridge/homesync.py` (`_read_other`, `_push_other`) and `modes/common/othercfg.py` (the byte layouts) do it; the mode manager asks for the sync at start and stop like the other homes. Tests: `tests/unit/test_othercfg.py`, `tests/unit/test_homesync_other.py`.

| Setting | File and field (under the storage root `eternalos/`) | Now |
|---|---|---|
| Name | `system/other/mlc01/usr/save/system/act/<8 hex>/account.dat`, line `MiiName=`: 22 bytes UTF-16BE as hex, up to 10 characters then NULs. The directory is the account `states/other/config/Other/settings.xml` selects (`<Account><PersistentId>`, decimal; 2147483649 = `80000001`), else the only one | **Shared both ways.** The Mii itself (`MiiData`, art, with its own checksum) is never touched |
| Birthday | same file, `BirthMonth=` and `BirthDay=` (hex; 0 = never set, read as no birthday). `BirthYear` is left alone | **Shared both ways** |
| Language | `states/other/config/Other/settings.xml`, `<console_language>` (0 ja, 1 en, 2 fr, 3 de, 4 it, 5 es: the same numbers as the other homes; 6 and up have no store code and read as nothing) | **Shared both ways.** Other reads it at start (its log says `Console language: 2`). Device check: a French value did not change the Menu's own text in one boot, so what it changes for the Menu is not confirmed |
| Country | `account.dat` `Country=` | Not shared (belongs to the Menu's region), as in the table at the top |
| Time zone, date and time | none: Other follows the host clock and the Menu's system-config writes (`UCWriteSysConfig`) are unsupported there | **Nothing to read or write**; the Linux zone already wins |
| Networks | none: Other uses the host's connection | **Nothing to read or write** |

Finding: the Menu itself changes none of these files under Other (a full boot of the user's own store left `account.dat` and `settings.xml` byte for byte unchanged). They change in Other's own account and language settings, and in EternalOS Settings. So the read-back catches a change made in Other's dialogs; the write-back is what makes the Menu follow EternalOS Settings.

Rules, same as the DS family: the first look is a baseline (nothing applied); a value is applied only when the home's file changed after it and the file's time is newer than the store key's stamp; only values the user set are written (`user_set`, never a default); writes happen only before the home starts, never while it runs, to a temp file in the same folder, synced and renamed (owner and mode kept); a symlink, a missing, empty, truncated or malformed file changes nothing and logs one line without a value; each file is independent (a bad `settings.xml` does not stop the account write); no file is ever created. The account file must be complete as Other writes it (nine named lines, a 192-digit Mii, a 64-digit password cache) or it is not trusted.

## Still open (device or VM)

- Everything marked **device check** above: a real 3DS config written by this code opening in HOME, a real time set in each home reaching the clock, a real DS and DSi save producing slots the reader sees, the DSi `twlcfg-get` verb on a real NAND.
- A real 3DS config answered live: see the device check below. DSi volume and the guest "not connected" gating (melonDS patches).

### Device check: 3DS live answer (RG DS, not run)

1. Build Azahar with patch 0011 (`azahar/build.sh`), put it on the RG DS, boot the 3DS home with EternalOS Settings name still on its default: System Settings shows the 3DS's own name (nothing set, nothing answered).
2. In EternalOS Settings set a nickname (and birthday, language); with the 3DS home running, open System Settings > Other Settings > Profile: the new name shows without a restart. Close and reopen the app to be sure the read repeats.
3. Change the language and the name in 3DS System Settings; in the sysbridge log `homes.cfg_put` appears and `settings.get user.nickname` returns the new value at once (not 5 s later). Switch to the DSi Menu: it starts with that name.
4. Stop sysbridge (`systemctl stop`) and reopen System Settings: the 3DS's own config file value shows, no error, no hang longer than a moment. Start it again: the shared value is back within about 5 s.
5. Restore the name, birthday and language you changed.
