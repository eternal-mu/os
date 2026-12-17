# Home settings: what the user changes inside a home reaches the handheld

Kyle 2026-12-17: the 3DS HOME Menu can connect to real networks and change the system settings; that works across all the homes.
Code: `sysbridge/homesync.py` (read-back, `wifi.join`), the per-key stamps in `sysbridge/store.py`, the switch hooks in `modes/common/modelib.py` and
`runtime.py`. Tests: `tests/unit/test_homesync.py`, `modes/tests/test_modes.py` (class `Onboarding`). Formats: `modes/common/guestcfg.py`.

## Audit (read from the code and the patches on 2026-12-17, nothing run on a device)

"Real" = the change reaches the handheld. "Guest only" = it stays in the home's own file and nothing else sees it. "Overwritten" = the next start of that home puts the
host value back (melonDS `Firmware.OverrideSettings`, `modelib._user_overrides`).

| Setting | 3DS HOME Menu: before | DSi Menu: before | DS menu: before | Now |
|---|---|---|---|---|
| Wi-Fi connection | **Real**: the AC service joins a real network through sysbridge `wifi.connect` and reports the real link (`azahar/patches/0001`) | Guest only: the NAT (libslirp) carries traffic, slots 4-6 are cosmetic; only read back during the first run | Guest only, same (slots 1-3; only the DNS is rewritten for an online service, `wfc.py`) | DS menu and DSi Menu: **real** (a saved slot is joined, below). 3DS: unchanged |
| Language | Guest only (the host language reaches it once, at the first start) | Overwritten at every start | Overwritten at every start | **Real** in the DS menu and DSi Menu (read back); 3DS read back too |
| Name | Guest only | Overwritten | Overwritten | **Real**, all three |
| Birthday | Guest only | Overwritten | Overwritten | **Real**, all three |
| Favorite color | n/a (no color) | Overwritten (no stored value, so melonDS' default; read from code, not run) | same | **Real** (new `user.colour`, -1 = never set) |
| Country | Guest only (region is pinned to the installed HOME) | Guest only | n/a (no country in the DS firmware) | Unchanged: read, no settings key |
| Time zone, date and time | Guest only: the 3DS clock follows the Linux zone and clock | Overwritten (RTC follows the host: `RTC.SyncToHost`, `TZ`) | Overwritten, same | Unchanged **by decision**: only EternalOS Settings moves the handheld's clock and zone; a guest-written time is never trusted (3DS units are unverified) |
| Brightness | **Real** (the GSP patch writes `display.brightness`) | Guest only (no backlight emulation) | Guest only | Unchanged |
| Volume | Guest only: the host mixer value overwrites the slider | Guest only (melonDS runs at full scale, the host mixer is the volume) | n/a | Unchanged |

## What runs now

`HomeSync.sync(home, phase)`, reached as sysbridge `homes.sync {home?, phase?}` (`home` defaults to the running mode in `/run/eternalos/mode`):

| Where | When | Why |
|---|---|---|
| `modelib.switch` -> `Controller.settings_sync("stop")` | right after the running home stopped | the home that just ran is read before anything else writes its files |
| `modelib.switch` -> `settings_sync("start", mode)` | after `prepare`, before `write_config` | a crash mid-switch (the stop read never happened) is caught before melonDS' launch override can put the host value back |
| `eternalos-azahar` heredoc | before every Azahar start | the 3DS config is read before Azahar opens it |
| poll thread (`homesync.run_poll`, every 5 s, a `stat` of the running home's file) | while the home runs | a Wi-Fi connection saved in a menu is joined at once, not at the next switch |

Rules:
- **First look = baseline.** A home seen for the first time (or one whose first run onboarding is still reading back) changes nothing. Afterwards only fields that **changed in the
  home since the last look** count, so a home that was never touched cannot overwrite the host.
- **Last write wins by timestamp.** The store keeps an epoch stamp per key (`stamps` in `settings.json`, additive: an older file loads with 0). A home's change is applied when its file
  was written later than the key's last set, and carries that file time as its stamp. A value equal to the host's is skipped (no stamp bump). A change older than the host's is dropped:
  the next launch override pushes the host value into the home.
- **Never lose a setting on a crash.** The store is written first (temp file, fsync, replace), then the baseline. A crash in between replays the change at the next look; applying it again is a no-op.
- **Fail safe.** A missing, empty or malformed guest file, an invalid CRC/hash, or both firmware copies erased: no change, one log line with no value in it. A value the store refuses is dropped alone.
  A deleted guest connection never deletes the host's slot. No Nintendo bytes are written anywhere; the guest files are read, never changed.
- **DSi** TWLCFG (inside the NAND melonDS holds open) is read only at `stop`/`start`, never in a poll. Its Wi-Fi slots (the DSi firmware copy) are readable while it runs.

### Wi-Fi from the DS menu and DSi Menu

Hook chosen: **the guest's own save**. melonDS writes the guest's firmware changes (connection slots) into the firmware work copy (`state/ds|dsi/firmware.bin`, `workcopy.prepare_firmware`).
sysbridge reads that file; no emulator patch and no change to the guest's flash, the narrowest hook available without a melonDS build. A slot is **new** when its keyed hash (HMAC-SHA256, 0600 key file
`homesync.json.key` next to the state file) is not in the baseline; the baseline stores only those hashes, never a password. A new open/WEP slot (DS menu) or WPA/WPA2 slot (DSi Menu) goes to
`join_network`: the slot already holding that name, else the first free, else slot 3, unchanged slots are not rewritten (`slot_set` deletes the profile first), then `wifi.connect`. A failure (wrong password, no signal,
radio off) is logged without the password and the slot is kept. 16-byte WEP has no NetworkManager equivalent and is skipped.

**Connection test.** The guest's test goes through melonDS' NAT (libslirp), which uses the host's sockets, so with the host link down the test fails and with it up it passes: the Internet stage already
reflects the real link. The association and DHCP stages still always succeed (melonDS' built-in access point), so the guest cannot show "not connected" before that. Gating `Net::SendPacket` and `RecvPacket` on
`wifi.status.linked` (`docs/ds-dsi-integration.md` row 1) needs a melonDS patch and a build; **not done in this round** (needs the Mac or Linux melonDS build and a device check).

### Interface for the PSP home

The PSP home's network settings call the same entry the DS and DSi use:

```
{"cmd":"wifi.join","ssid":"...","security":"open|wep|wpa|wpa2","passphrase":"...","hidden":false,"connect":true}
 -> {"slot":1,"linked":true}            (or "error":"bad_password|not_found|rfkill|...", slot kept, linked false)
```

Input is checked before anything is touched (SSID 1-32 bytes, passphrase 8-63 characters or 64 hex for WPA, 5-26 for WEP, none for open). For a home that keeps settings in a file, add
a branch to `HomeSync._read` (the PSP home's is `_read_psp`: `ppsspp.ini`, store keys already, no access points) that returns `{"fields", "aps", "mtime"}` and put its name in `HOMES`; the baseline, stamps, last-write-wins and join logic are shared.

### Other Menu (branch `eternalos-other-home-rebase`, not shipped in beta.1; nothing read from a device)

The Other home runs the user's own Other Menu under Other (`docs/spikes/other-other-menu.md`). Its settings live in the user's own `mlc01` tree (system config and account/Mii data) and in Other's own `settings.xml`; no file of it is read or changed by `homesync` yet, and `HOMES` has no `other` entry. What each setting could share:

| Setting | Where the Other Menu keeps it | Can it reach the handheld | Now |
|---|---|---|---|
| Name / Mii | the account and Mii databases in `mlc01` (Other's ACT account) | Name: yes, once the account file layout is verified against a real copy; a Mii is art and stays guest only | **Documented only**: the format is unread and no user file was opened |
| Language | the system config in `mlc01`, and Other's console language | Yes, as a `_read` branch returning `fields`; host -> guest needs a Other launch argument or setting | **Documented only** |
| Time zone, date and time | the system config offset | Guest only: Other's clock follows the host, so the Linux zone already wins | Unchanged |
| Networks | none: Other uses the host's connection and the menu's network list is not real | No: the Internet stage follows the real link, like the DSi's NAT. Joining a real network from the menu would need a Other patch calling `wifi.join` (above) | **Documented only**, needs a Other build and a device check |

Rule that holds for all of them: first look is the baseline, files are read and never written, a missing or malformed file changes nothing. The read-back is not implemented here because each row needs a real console copy to confirm the layout, and that stays in the user's private files.

## Still open

- **3DS host->guest**: a name or birthday set in EternalOS Settings is not written into the 3DS config (only the DS and DSi launch override carries it). The 3DS home keeps its own until the user changes it there.
- **3DS Wi-Fi slots** in the 3DS config are separate from sysbridge's slots 1-3; the AC patch connects by sysbridge slot, so nothing is read from them.
- **Existing guest connections** (saved before this change) are the baseline, not joined: re-saving one in the menu joins it.
- **Guest "not connected"** gating (above), country, and a guest-set clock.
- Needs a device or the VM: a real save in the DS menu and DSi Menu producing a slot the reader sees (the DS and DSi proofs are synthetic bytes only), the DSi `twlcfg-get` verb on a real NAND, the 3DS config block layout (`docs/native-onboarding.md`, Open).
