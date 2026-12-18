# Online play: the DS and 3DS services that exist today

Survey (2026-12-16, public pages and the pinned sources only: no accounts, no traffic to any service) and the one cheap part built: the DS **Online service** row.
Nintendo's own WFC closed in 2014; everything below is community-run. Local (same-network) play is `docs/local-play.md`.

## 1. Survey

| Service | For | How a client reaches it | Works with our emulator build | Terms that matter | Effort | Status here |
|---|---|---|---|---|---|---|
| **Wiimmfi** | DS, DSi (and Wii) | DNS only: primary `178.62.43.212` (DS-Homebrew wiki, `wiki.ds-homebrew.com/ds-index/wifi`). The wiki says some games also need a "NoSSL" ROM patch (WfcPatcher) | melonDS gives the guest internet through libslirp NAT whenever the host is online (`Net_Slirp.cpp`, `docs/ds-dsi-integration.md` 1.3), so a DNS in the guest's Wi-Fi slot is all a guest needs. **Not run here**: no game to try it with | **Unread.** `wiimmfi.de` answered HTTP 403 to my fetch, so its rules and any emulator policy are not read. the maintainer must read them in a browser before release | done | **Offered** |
| **Kaeru WFC** (Kaeru Team) | DS, DSi | A trusted proxy in front of Wiimmfi's login: both DNS fields `178.62.43.212`, which is the same address as Wiimmfi's. Page says no ROM patch or flashcard needed (uses the DS's `nds-constraint` SSL flaw); Sudomemo and the eShop break while it is set (`kaeru.world/projects/wfc`) | same as Wiimmfi | none on the pages read; Wiimmfi's rules apply | same row | covered by `wiimmfi` |
| **WiiLink WFC** | DS, Wii | DNS `5.161.56.11`, no secondary given (`wfc.wiilink.ca/dns`: "Nintendo DS: Works with any DS game"; home page: 6 games full support, 324 partial) | as above, not run here | `wfc.wiilink.ca/rules`: no cheating or exploits, no harassment, no extra accounts, no personal data; may be banned. Nothing about emulators either way. Server code AGPL-3.0 | done | **Offered** |
| AltWFC / WFCZwei | DS | DNS `172.104.88.237` per the DS-Homebrew wiki | untested | Unread; the site pages I could read are old (2014 capture guides) and I could not confirm it is running | trivial | not offered (unverified) |
| **Pretendo Network** | 3DS | Azahar can opt in: PR #461 (Sep 2024: console-unique data, Luma IPS patches), PR #2234 (Jun 2026: HLE HTTP URL-replace rules, `<sysdata>/http_hle_replace_rules.txt`; Nimbus registers rules). Needs Pretendo's **Nimbus** homebrew and its IPS patches on the emulated SD, a Pretendo **account**, and the online LLE modules (issue #47, #802 "automatic opt-in setup" still open) | **No on our image today**: LLE `act` crashes with `ERR:f` here (`NOTES.md` finding 2). `pretendo.network` answered 403, so its Azahar guide is unread; only two games are reported tested (PR #461) | Needs an account (not created: no sign-ups from this repo); Pretendo's rules unread | after LLE `act` works, plus the go for an account | **Not offered** |
| Azahar rooms | 3DS | A room (UDP 24872) carries UDS local wireless over any IP network, including the internet | yes, same code path as LAN play | none: you host or join a room yourself | see `docs/local-play.md` | covered there |
| Wiimmfi for 3DS | | none found | | | | no |

DNS values come from third-party pages that disagree about the secondary (DS-Homebrew: `1.1.1.1`; a gist: `0.0.0.0`; Kaeru: the same address twice). We use the primary twice, so
no name lookup goes to a third party. If a service changes its address the table in `modes/common/wfc.py` is the one place to change.

## 2. What is built: the "Online service" row (DS)

- **Setting** `online.ds` (`sysbridge/schema.py`): `off` (default), `wiimmfi`, `wiilink`. It sits on the **Developer** page of the DS and DSi applets, the existing advanced page (the
  home tiles are full: 8 on a DS screen). The 3DS applet has no row: no 3DS service is cheap yet (table above); `localplay.enabled` is on its Developer page.
- **How it works** (`modes/common/wfc.py`, hooked in `runtime.Real.prepare`, DS mode only):
  1. A game finds its service through the **DNS in the firmware's Wi-Fi slots** (3 slots of 0x100 bytes, `userSettings - 0x400`, status byte 0 = configured, DNS at +200/+204, CRC-16 at +254;
     `melonDS src/SPI_Firmware.h`).
  2. EternalOS makes `<storage>/eternalos/state/ds/firmware-online.bin` on top of the onboarding copy `state/ds/firmware.bin` (itself a copy of the user's firmware; neither the copy nor the user's file is written; skipped while the home runs its own first-run), writes the chosen DNS into every configured slot (or, if none is
     configured, makes slot 1 the built-in `melonAP` network with DHCP) and recomputes the slot checksums. `DS.FirmwarePath` then points at the copy.
  3. The copy is rebuilt only when the user's firmware changed (SHA-1 in `firmware-online.json`; the old copy is kept once as `.prev`). Between launches only the DNS bytes are rewritten, so what the
     game stores in the firmware (its WFC id, hence its friend code) survives. melonDS instance 0 writes guest changes back into the file it was given, which is now the copy.
  4. `off`, an unknown value, a missing/empty/odd firmware, or any error: the user's file is used unchanged, nothing is written, the reason goes to the log. Never fatal.
- **Tests** (`tests/unit/test_wfc.py`, written first; red = the module did not exist, 1 import error; green = 27 pass): codec/CRC, DNS written and checksummed, nothing else changes, input not
  mutated, idempotent, AOSS and unused slots left alone, no-slot case, firmware sizes, every refusal (empty, wrong size, offsets outside the file, all-FF, bad DNS) returns no bytes, the copy
  lifecycle (original untouched, guest changes survive, service change, replaced original keeps `.prev`, damaged copy, no temp files left), `build_config(firmware=...)`, schema choices equal `wfc.SERVICES`.

## 3. Not covered, and what to check on a device
- **DSi mode**: the DSi has six slots (three DS-style, three extended with WPA, `userSettings - 0xA00`); which one DSi System Settings lists first is unverified (`docs/ds-dsi-integration.md` 2.2). The row is DS only.
- **No user firmware**: melonDS then generates one and keeps Wi-Fi slots in its own side file; the row has no effect (the files page asks for a firmware anyway for most users).
- **Whether a game connects**: needs a DS game's own Wi-Fi settings to pick slot 1-3 and the service to be up. Unproven until someone runs it (rule: no commercial title in the repo; proof of the
  config transport only: the unit tests above).
- **Release gate for the maintainer**: read Wiimmfi's rules and emulator stance in a browser (the fetch was blocked) and WiiLink's `/rules`; decide whether the row's help text should say more. Ban risk is the user's.
- **Host DNS**: libslirp forwards the guest's UDP to the address the guest used; a network that blocks outbound DNS to arbitrary servers (some hotspots) stops it. Fallback is WfcPatcher on the ROM, which is a user step, not ours.
