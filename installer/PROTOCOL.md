# EternalOS USB bridge wire protocol (version 2)

One protocol, two device-side programs: the **installer loader** (RAM-only, install commands) and the **running OS** (file
service, `usbbridge/`). The host (the web page) talks to either over one USB vendor interface: class `0xFF`, subclass
`0x44`, protocol `0x53`, one bulk OUT (ep1) and one bulk IN (ep2). VID:PID `1209:0001` is the loader, `1209:0002` the
running OS (pid.codes test PIDs; replace before release). Code: `site/lib/protocol.mjs` (host), `loader/eternalos-loader.c`
(installer device), `usbbridge/` (running OS). Version 2 = version 1 plus HELLO `mode`/`caps` and the file service; a
version-1 peer is refused at HELLO. All integers little-endian. **The site must keep a v2 client forever**: shipped cards speak v2 and a card is never updated by visiting the site (a v3 may be added beside it, v2 is not removed).

**One message = one USB transfer.** A message whose total size is a multiple of 512 gets one pad byte, so every
transfer ends in a short packet and neither side relies on zero-length packets. The header `len` is exact.

```
Header (16 bytes): magic u32 "DSI1" | cmd u8 | flags u8 | seq u16 | len u32 | crc32 u32 (of the payload; 0 if empty)
```
Replies echo `seq`; reply cmd is `request | 0x80`, or `0xFF` for an error: `code u32 | aux u32 | utf-8 message`.

| cmd | request payload | ok reply payload |
|---|---|---|
| 1 HELLO | none | `version u32 (2), max_chunk u32, target_bytes u64, files_free_bytes u64` (max u64 = unknown), `mode u32` (1 installer loader, 2 running OS), `caps u32` (bit 0 install commands, bit 1 file service, bit 2 WebSocket transport); the running OS may append a JSON object `{"manage_urls":[...]}` after these 32 bytes (see Network transport) |
| 2 BEGIN | plan: `count u32`, then per entry `kind u8 (1 raw, 2 file), 0, pathlen u16, size u64, offset u64, crc32 u32, path` | `count u32`, per entry `committed u64, complete u8, 7 pad` |
| 3 CHUNK | `entry u32, offset u64, data` (data <= max_chunk) | `committed u64` |
| 4 END_ENTRY | `entry u32` | none |
| 5 DONE | `flags u32` (bit 0: reboot) | none, then the loader syncs, unmounts and optionally reboots |
| 6 ABORT | none | none |

Entries: **raw** = write `size` bytes at byte `offset` of the target block device (the OS image, offset 0). **file** =
create `path` (relative, no `..`) under the files root (the loader's data partition, mounted once the raw
entries are written). File chunks go to an exclusive `.eternalos-install-*` temporary name beside the destination.
The loader reserves that prefix in plan paths. The installer's plan paths are paths on the ETERNALOS volume (`system/3ds/...`, `lib/cardpath.mjs`; docs/firstboot.md "The card"), exactly `size` bytes.

Rules the loader enforces: payload CRC checked before anything is written (`BAD_CRC`: the host just resends); raw
extents must fit the target (`TOO_BIG`, before any write); paths are validated (`BAD_PATH`); a chunk may start only at
or before the entry's committed count (`GAP` carries the committed count in `aux`; a resend of data it already holds is
acknowledged without a rewrite); `END_ENTRY` fsyncs, drops the page cache and re-reads the entry from the medium,
comparing CRC32 with the plan (`VERIFY`: the entry restarts from zero). For a file entry it also verifies the exact
length, then renames it onto the destination before acknowledging completion. `DONE` refuses unless every entry is complete.

**Resume.** The committed counts live in the loader's RAM, keyed by the CRC32 of the plan bytes. Sending the same BEGIN
again returns them, so a page reload, a new browser tab or a pulled cable continues from the last acknowledged chunk.
If the loader itself restarted, the counts are zero and everything is sent again (writes are idempotent). An abandoned
temporary file is never resumed by a fresh loader or used as a destination.

**Windows (loader).** The loader answers the Microsoft OS 1.0 string descriptor (`MSFT100`, vendor code `0xCD`) and the
extended compat ID descriptor `WINUSB`, so Windows 8.1+ binds its inbox WinUSB driver by itself; checked in the VM test
(`descriptors:` lines). An OS 2.0 BOS descriptor is not served: FunctionFS has no hook for it, see `docs/installer.md`.

## File service (running OS, `caps` bit 1)

Install commands (2-6) answer `UNSUPPORTED` on the running OS, file commands answer `UNSUPPORTED` on the loader. Requests
that carry names are UTF-8 JSON objects; bulk data is binary. Roots are fixed names, mapped to directories by the device
profile (`usb_bridge.roots` in `device.json`): `games`, `saves`, `states`, `screenshots`, `reports` (a root can be
read-only). A path is relative to its root: `/`-separated, no empty, `.` or `..` component, no `\`, no control
characters, each name <= 255 bytes, whole path <= 1024. Anything else is `BAD_PATH`
and nothing is touched. The device walks the path component by component with `O_NOFOLLOW`, so a symlink anywhere under
a root is refused (`BAD_PATH`) and never followed out of it; symlinks and devices are not listed.

| cmd | request | ok reply |
|---|---|---|
| 0x10 INFO | none | JSON `{proto, model, os_version, channel, max_chunk, roots:[{name, readonly}]}` |
| 0x11 LIST | `{root, path?, offset?, limit?}` | JSON `{entries:[{name, type:"file"/"dir", size, mtime}], next}` sorted by name, <= 128 per page; `next` is the offset for the next page or null |
| 0x12 STAT | `{root, path}` | JSON one entry |
| 0x13 GET | `{root, path, offset, length}` | `size u64` (whole file) + up to `min(length, max_chunk)` bytes from `offset` (none at or past the end) |
| 0x14 PUT_BEGIN | `{root, path, size, crc, overwrite?, resume?}` (`crc` = CRC32 of the whole file) | `handle u32, committed u64` |
| 0x15 PUT_CHUNK | `handle u32, offset u64, data` (<= max_chunk) | `committed u64` |
| 0x16 PUT_END | `handle u32` | `size u64` |
| 0x17 DELETE | `{root, path}` | none |
| 0x18 FREE | `{root}` | JSON `{total, free}` bytes |
| 0x19 SAVES | `{cmd:"saves.export"|"saves.import"|"saves.list"|"saves.restore"|"saves.backup", ...}` | JSON reply of that command (`docs/saves.md`); only when INFO says `saves: true`, else `UNSUPPORTED` |
| 0x1B MUSIC | `{cmd:"music.status"}` | JSON `{tracks, bytes, free_bytes, per_app:{"3ds":{visible, skipped}, "dsi":{visible, pending, skipped:[{path, reason}]}}}` (`docs/music.md`); only when INFO says `music: true`, else `UNSUPPORTED`; other `cmd` -> `BAD_REQUEST` |
| 0x1C CRASHES | `{}` | JSON `{records:[{code, title, kind, signature, created, count, state, auto}]}`, read-only, no log text; `UNSUPPORTED` on older devices (0x1A HOMES, 0x1B MUSIC are taken) |
| 0x1E CRASH_SEND | `{id, include_logs}` (`id` a record code `KR-XXXX-XXXX` from CRASHES, `include_logs` a bool, both required) | JSON `{state, code, message}`: the applet's Send for that record, whatever the user's `reports.auto` choice (an explicit send). `state` is `sent`, `queued` (offline, goes out when Wi-Fi is on), `refused`, or `none`; a record the device already sent answers with its own state and uploads nothing. `include_logs:false` drops the log files from the upload. `BAD_REQUEST` for a malformed id or field, `NOT_FOUND` for an unknown id, `UNSUPPORTED` on an older device |
| 0x1D LOGS | `{max_bytes?}` (<= 220000) | JSON `{files:{name:text}, release:{version, build}}`, the scrubbed log bundle for an error report; Connect only sends the request after the user agreed |
| 0x1F THEMES | `{cmd:"themes.list"\|"themes.install"\|"themes.activate"\|"themes.reset"\|"themes.remove"\|"themes.preview", ...}` (`docs/themes.md` section 4) | JSON reply of that command: `list` `{ready, reason?, themes:[{id, name, author, description, body_size, bgm_size, has_bgm, has_preview, added, active}], active:{mode, ids}, limits, free_bytes}`; `install {path, activate?}` `{id, name, already, warnings, activated, activate_error?}`; `activate {ids}` `{mode, ids}`; `reset` `{mode}`; `remove {id}` `{removed, was_active}`; `preview {id}` `{root:"transfer", path, size}`. A package is PUT into the `transfer` root first (folder `themes-in/<name>/` or `<name>.zip`) and DELETEd after. Only when INFO says `themes: true`, else `UNSUPPORTED`; errors `BAD_REQUEST` / `NOT_FOUND` / `NO_SPACE` / `BAD_STATE` (`busy`, `no_home`, `no_theme_extdata`) / `IO`, message `<code>: <detail>` |
| 0x22 STORAGE | `{top?}` (1..20, default 10) | JSON `{ready, reason?, total, free, used, categories:[{id, bytes, files}], largest:[{category, name, bytes}], partial}`. Read-only, sizes only (no file is opened). `total`/`free` are the card volume's own count; `categories` are always all of `games_3ds games_ds games_dsi saves states system music themes screenshots reports other` in that order (`other` = what the card counts as used minus the rest, never negative; `used` is raised to the sum when sizes exceed it); `sum(bytes) + free == total` unless `used` was raised. `largest` is sorted by `bytes` and names only what Connect's own panels list: a game file, a save or save-state folder (the game), a music file, a theme folder, a screenshot. A system file is never named: it shows as its home folder (`3ds`, `ds`, `dsi`) or not at all; crash reports and `other` never appear. Symlinks are not followed, a root inside another root is counted once. `partial: true` when the scan stopped at its 5 s / 400000 entry limit. `ready:false, reason:"no_storage"` when the volume is not mounted. Only when INFO says `storage: true`, else `UNSUPPORTED`; `BAD_REQUEST` for a bad `top`. `usbbridge/storage.py`; tests `tests/unit/test_usbbridge_storage.py` |
| 0x23 CLASSIC | `{}` | JSON `{consoles:[{system, name, dir, games, files:[names], all_needed, present}], missing:[console names]}` = sysbridge `classic.bios` (docs/classic-consoles.md): per older console that needs a BIOS file (PlayStation, Saturn, Dreamcast), how many games the card holds, the file names the console takes (`all_needed`: every file, else any one), and whether they are there (size and hash checked on the device; the hash never leaves it and is never logged). `missing` lists the consoles that have games and no BIOS: **Connect asks the user for these files** and puts them (a `put` into the `system` root, under `bios/<dir>/`) the way it does the 3DS and DS files. Read-only, no path, no game name. Only when INFO says `classic: true`, else `UNSUPPORTED`; `IO` when sysbridge does not answer. `usbbridge/service.py`; tests `tests/unit/test_usbbridge_classic.py` |
| 0x24 ART | `{offset?, limit?, all?}` | JSON `{games:[{id, system, title, missing:["icon","banner"]}], total, slots}`: the games that lack art slots (all with `all:true`), for Connect's art fill; the art goes in with PUT into the `art` root (`<game id>/icon.png` or `banner.png`). Only when INFO says `art: true`, else `UNSUPPORTED`. Full rules: `docs/usb-bridge.md` |

**Start home (Connect's install flow).** The `system` root (`/storage/eternalos/system`, the user's own system files) also carries `setup.json`: PUT `{"start_home": "<id>"}`
there (`overwrite`), id one of `3ds ds dsi hb twilight`, or `psp` or `other` on a device that offers that home. The first boot starts in that home; absent or invalid means the first enabled home. Written once at install
time; the device reads it once (`docs/firstboot.md`, "Card setup file"). Not a game or system file: HOMES (0x1A) and the file checks ignore it.

**Music.** Files go to the `music` root with the ordinary verbs; a put is checked like a game (`GAME_REFUSED`, reasons `unknown_format`, `mismatch`, `bad_name`, `too_deep`, `no_space`). Accepted: `.mp3 .m4a .mp4 .3gp`.

**Saves.** Export and import move one zip through the `transfer` root with the verbs above: `saves.export` writes `saves-export.zip`
(reply `{root, path, size, files}`), the client GETs and DELETEs it; the client PUTs `saves-import.zip` (`overwrite`) and sends `saves.import`
(`{path}`), which validates the whole zip, backs up the current saves and places the files. Errors: `NO_SPACE`, `NOT_FOUND`, `BAD_REQUEST`
(invalid archive or request; message `<code>: <detail>`), `VERIFY` (damaged backup), `BAD_STATE` (another save operation is running).

**Put.** Data goes to a new `.eternalos-upload-*` staging name beside the destination (missing directories are created
inside the root). The file service reserves the `.eternalos-upload-*` and `.eternalos-install-*` prefixes, regardless of case,
and omits those names from listings.
`PUT_BEGIN` refuses with `EXISTS` when the destination exists and `overwrite` is not true (checked again at `PUT_END`),
`NO_SPACE` when the rest does not fit, `IS_DIR`, `READONLY`, `BAD_PATH`. A chunk may start only at or before `committed`
(`GAP`, `aux` = committed); data it already holds is acknowledged without a rewrite; past `size` is `TOO_BIG`.
`PUT_END` refuses with `BAD_STATE` until all bytes are in, then checks the staged file's length and CRC32 against
`PUT_BEGIN` and renames it onto the destination. It replaces an existing destination only when `overwrite` was set.
On `VERIFY` the service discards the staging file if it still owns it.
**Resume.** When the host leaves, the running service drops the open handles and remembers the staging files it owns.
A `PUT_BEGIN` with `resume: true` returns the size of a recognized staging file as `committed`. Without `resume`, or if
the service restarted or the staging file changed while disconnected, it starts at zero. The service leaves unrecognized
files in place. At most 4 uploads are open at once.

**Delete.** One regular file, named exactly. Directories (`IS_DIR`), symlinks and anything outside the root (`BAD_PATH`),
read-only roots (`READONLY`) and missing files (`NOT_FOUND`) are refused and left alone; ordinary user files ending in `.part` are still supported.

Error codes added in v2: 10 `NOT_FOUND`, 11 `EXISTS`, 12 `IS_DIR`, 13 `BAD_ROOT`, 14 `READONLY`, 15 `NO_SPACE`,
16 `BAD_REQUEST` (not JSON, wrong field type, negative number).

## Game checks (`games` root, `usbbridge/gamecheck.py`)

The device decides; the site only shows the answer. A put into `games` is checked when `PUT_BEGIN` arrives (extension,
free space), again as soon as the leading bytes are in (the header of a `.3ds`/`.cci`/`.cxi`/`.cia`/`.3dsx`/`.elf`: a
refusal comes before the rest of a large file is sent) and once more on the finished staging file before it is renamed. A
refusal discards the staging file if the service still owns it, drops the handle and leaves an existing destination alone. Reply: error code 17
`GAME_REFUSED`, message = JSON `{"reason": ..., "message": ...}` (the JS client maps it to `e.error === 'game_refused'`,
`e.reason`, `e.message` = the plain-language text).

| reason | when | message |
|---|---|---|
| `encrypted` | NCCH flags[7] has NoCrypto (0x04) clear (fixed-key too), in `.3ds`/`.cci` (partition 0), `.cxi`/`.app`, or the first content of a `.cia`; or any `.cia` content chunk has type bit 0x0001 | This game is encrypted. Decrypt it on your own console first. |
| `unknown_format` | extension is not `.3ds .cci .cxi .app .cia .3dsx .elf .axf` | This file type can't be played. Use a .3ds, .cci, .cxi, .cia or .3dsx file. |
| `mismatch` | magic/structure does not fit the extension (for `.nds .dsi .srl`: unit code, ARM9/ARM7 offsets inside the file), or the file is too short for its header | This file doesn't match its name, or it is damaged. Copy it again. |
| `no_space` | `size` > free space (at `PUT_BEGIN`, before any data) | Not enough free space on the device for this game. |
| `wrong_system` | no longer issued (`.nds .dsi .srl` are accepted since the forwarders work) | DS mode isn't available yet. |

Format sources are cited in `gamecheck.py` (3dbrew NCSD, NCCH, CIA, Title metadata, 3DSX; Azahar's loader for the accepted
set). Other roots are not checked. Error code added in v2: 17 `GAME_REFUSED`.

## Descriptors the running OS serves (`usbbridge/gadget.py`)

Composite gadget: the network function (NCM, the SSH link) is linked first so it keeps interface 0/1, the vendor
interface follows. `bcdUSB 0x0210`; manufacturer and product `EternalOS`. **WebUSB**: BOS platform capability with the landing
page `https://eternal.mu/os/connect/` (`LANDING_URL`; Chrome shows its "go to site" notification for it). **Windows**: MS OS 1.0
(string `0xEE` `MSFT100`, vendor code `0xCD`, extended compat ID `WINUSB`); no MS OS 2.0 BOS capability, see
`docs/usb-bridge.md` for why and the `bcdUSB` rule.

## Network transport: Wi-Fi and the USB network (running OS, `usbbridge/wifi.py`, unit `eternalos-connect.service`)

The same protocol v2 over a WebSocket, so Connect's manage app works over Wi-Fi, and over the USB cable's network without WebUSB. One server, two links: the Wi-Fi interface (only while the "Connect over Wi-Fi" setting is on) and the USB network gadget `usb0` (on by default, profile `connect.usb:false` turns it off), at one name. Below, "Wi-Fi" means either link unless the USB link is named. **Install stays USB-only.** The page is not served from
eternal.mu: a browser will not open `ws://` from an `https://` page (mixed content) or reach a LAN address from a public site (Private
Network Access), so the device serves the manage app itself, and the user opens the address the device shows (Settings > Developer >
Connect over Wi-Fi) in any browser on the same Wi-Fi. eternal.mu only links to that help text. Design, setting and security notes: `docs/connect-wifi.md`.

**Where.** `http://<name>.local:8731/` (default name `eternalos`; mDNS is answered on both links, each with that link's own address; profile `connect.hostname`) or, as the fallback, `http://<that link's ip>:8731/` (Wi-Fi ip, or the usb0 address, `169.254.170.2` on the RG DS) (port `connect.port`, default
**8731**). Plain HTTP, never TLS. Static files come from `/usr/share/eternalos/connect/` (`index.html` at `/`; GET and HEAD only; no `..`, no symlinks out).
The bridge is the WebSocket at **`ws://<host>:8731/bridge`** (RFC 6455, version 13). Requests whose `Host` is not the device's name or address
(DNS rebinding) are refused with 400; a `/bridge` upgrade whose `Origin` is present and is not `http://<Host>` is refused with 403, so only the page the
device served can open the socket. A GET of `/bridge` without an upgrade answers 426.

**Messages.** One WebSocket **binary** message = one bridge message with the same 16-byte header, CRC and verbs as USB; replies echo `seq`. Text
frames close the connection (1003). The USB pad byte (a message that is a multiple of 512 bytes gets one extra byte) is harmless here: the header `len` is
exact, send without it and ignore it on receive. A message is at most `max_chunk + 4096` bytes (HELLO's `max_chunk` is 256 KiB; a bigger one closes
with 1009). The device pings every 30 s of silence and drops the connection after 3 unanswered pings; browsers answer pings by themselves.
Messages may be fragmented. One request is outstanding at a time (as over USB); reply order is request order.

**Detecting the transport.** `HELLO` (allowed before login) returns `caps` with **bit 2 (`4`) set** = WebSocket transport, either link (bit 1, file service, is set too; bit 0, install, never).
`INFO` (after login) adds `"transport"`: `"wifi"`, `"usbnet"` (the USB network) or `"usb"` (WebUSB, the cable's vendor interface). A page served over `http:` by the device always talks Wi-Fi; the USB build of the page
never sees bit 2.

**Login.** Before login only `HELLO`, `AUTH_BEGIN` and `AUTH` are answered; everything else is error 18 `AUTH_REQUIRED`.

| cmd | request | ok reply |
|---|---|---|
| 0x20 AUTH_BEGIN | `{}` | JSON `{nonce, salt, iterations, alg:"pbkdf2-sha256/hmac-sha256", tag}`: `nonce` 16 random bytes (hex), valid once and for 30 s; `salt` (hex); `iterations` (50000 today, always take it from here) |
| 0x21 AUTH | `{nonce, proof}` (hex strings) | none; the session is logged in |

`key = PBKDF2-HMAC-SHA256(password, salt, iterations, 32 bytes)`, `proof = HMAC-SHA256(key, tag || nonce)` with `tag` the ASCII bytes `eternalos-connect-wifi-v1` and
`nonce` the 16 raw bytes. The password is what the user typed, `trim()` and lower-cased (the device's alphabet is lower-case letters and digits, 10 characters, no `0 o 1 l i`).
**The password is never sent.** `crypto.subtle` does not exist on a plain-HTTP page (not a secure context), so the page needs its own SHA-256, HMAC and PBKDF2 in JavaScript;
`usbbridge/wificlient.py` and `sysbridge/connectwifi.py` `client_proof` are the reference, and `tests/unit/test_wifi_auth.py` pins the bytes.

Failures: `AUTH_FAILED` (19, `aux` = tries left before the lockout); **5 wrong proofs in a row lock every login for 60 s** (counted across all connections and all nonces; success or the
lockout ending resets the count): `LOCKED_OUT` (20, `aux` = seconds left), also answered to `AUTH_BEGIN` and to a correct proof sent meanwhile. `AUTH` with an unknown, used or
expired nonce is `AUTH_FAILED` (a replay of an old proof fails). Malformed `AUTH` is `BAD_REQUEST`. A device with no password yet answers `AUTH_BEGIN` with `UNSUPPORTED`.
The session ends when the socket closes. Only one session is logged in at a time: a new login takes over, and the old connection stays open but is logged out (its next request
answers `AUTH_REQUIRED`) and loses its open uploads (their staging files stay for `resume`).

**Verbs.** All file-service, SAVES, HOMES, MUSIC, CRASHES, CRASH_SEND and LOGS verbs, their roots, path rules, game checks and error codes are exactly as above; delete and put-overwrite
behave as over USB. `BEGIN`, `CHUNK`, `END_ENTRY`, `DONE` and `ABORT` (install) answer error 21 **`USB_ONLY`**. Error codes added for Wi-Fi: 18 `AUTH_REQUIRED`, 19 `AUTH_FAILED`,
20 `LOCKED_OUT`, 21 `USB_ONLY`. Turning the setting off, or a new password, stops the server and closes every socket (close code 1006 on the page: show "Connect over Wi-Fi was turned off"). Uploads that were open keep
their staging files; reconnect and `PUT_BEGIN` with `resume`.

**USB link (no password, and the rule).** A connection to the usb0 listener is logged in from its first message, with no password, **only when both hold**: the listening
socket is bound to the usb0 device (`SO_BINDTODEVICE`, so a packet that did not arrive on usb0, even one addressed to usb0's IP, never reaches it), and the peer's address lies inside the network usb0 is configured with
(`169.254.0.0/16` on the RG DS). If the device bind is refused by the system, nobody is trusted and the USB link also needs the password (which exists only once the Wi-Fi setting was turned on once).
A trusted session answers `AUTH_BEGIN` with `{"authenticated": true, "link": "usb"}` instead of a challenge (a page can call it first and skip its password prompt) and `AUTH` with ok.
The reasoning: whoever holds the cable already has the WebUSB bridge, which has never had a password; the Origin/Host checks still keep other web pages out. The lockout does not apply to it.

**`manage_urls`: where Connect is served (for the WebUSB page).** HELLO's payload is the 32 fixed bytes above, and, when the device serves the manage app on that link, **followed by a UTF-8 JSON object
`{"manage_urls": ["http://eternalos.local:8731/", "http://169.254.170.2:8731/"]}`** (name first, then that link's IP; older clients read 32 bytes and ignore the rest). `INFO` carries the same
`manage_urls` array (`[]` when none). Over WebUSB the list holds the name and the usb0 address; over a Wi-Fi socket, the name and the Wi-Fi address; it is empty while the cable's network has no address or the
listener is off. `installer/site/lib/protocol.mjs` exposes it as `client.info.manageUrls` (plain `http://` strings only). The page, after HELLO on a running OS (`mode` 2), shows **Open EternalOS Connect**
when the list is not empty and opens `manageUrls[0]` (the name) in a new tab (a top-level navigation to http from https is allowed); if that tab does not load within a few seconds, the page offers `manageUrls[1]` (the IP).

**What the site must build** (the manage app the device serves at `/`): an address + password form is *not* needed on the device-served page (the user already typed
the address into the browser; over the USB link `AUTH_BEGIN` says `authenticated` and there is no prompt at all), only a password prompt; on `http:` pages use `ws://` on `location.host`; the bridge client is `BridgeClient` over a WebSocket transport instead of
`transport-webusb.mjs` (same messages); pure-JS SHA-256/HMAC/PBKDF2; handle `AUTH_FAILED` / `LOCKED_OUT` (countdown from `aux`) and a closed socket (reconnect, log in again, resume uploads);
hide install. eternal.mu/os/connect's help text links to the "Connect over Wi-Fi" steps and can offer an address box that navigates to `http://<typed address>:8731/`.
