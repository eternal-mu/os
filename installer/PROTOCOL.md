# EternalOS USB bridge wire protocol (version 2)

One protocol, two device-side programs: the **installer loader** (RAM-only, install commands) and the **running OS** (file
service, `usbbridge/`). The host (the web page) talks to either over one USB vendor interface: class `0xFF`, subclass
`0x44`, protocol `0x53`, one bulk OUT (ep1) and one bulk IN (ep2). VID:PID `1209:0001` is the loader, `1209:0002` the
running OS (pid.codes test PIDs; replace before release). Code: `site/lib/protocol.mjs` (host), `loader/eternalos-loader.c`
(installer device), `usbbridge/` (running OS). Version 2 = version 1 plus HELLO `mode`/`caps` and the file service; a
version-1 peer is refused at HELLO. All integers little-endian.

**One message = one USB transfer.** A message whose total size is a multiple of 512 gets one pad byte, so every
transfer ends in a short packet and neither side relies on zero-length packets. The header `len` is exact.

```
Header (16 bytes): magic u32 "DSI1" | cmd u8 | flags u8 | seq u16 | len u32 | crc32 u32 (of the payload; 0 if empty)
```
Replies echo `seq`; reply cmd is `request | 0x80`, or `0xFF` for an error: `code u32 | aux u32 | utf-8 message`.

| cmd | request payload | ok reply payload |
|---|---|---|
| 1 HELLO | none | `version u32 (2), max_chunk u32, target_bytes u64, files_free_bytes u64` (max u64 = unknown), `mode u32` (1 installer loader, 2 running OS), `caps u32` (bit 0 install commands, bit 1 file service) |
| 2 BEGIN | plan: `count u32`, then per entry `kind u8 (1 raw, 2 file), 0, pathlen u16, size u64, offset u64, crc32 u32, path` | `count u32`, per entry `committed u64, complete u8, 7 pad` |
| 3 CHUNK | `entry u32, offset u64, data` (data <= max_chunk) | `committed u64` |
| 4 END_ENTRY | `entry u32` | none |
| 5 DONE | `flags u32` (bit 0: reboot) | none, then the loader syncs, unmounts and optionally reboots |
| 6 ABORT | none | none |

Entries: **raw** = write `size` bytes at byte `offset` of the target block device (the OS image, offset 0). **file** =
create `path` (relative, no `..`) under the files root (the OS data partition, mounted by the loader once the raw
entries are written), exactly `size` bytes.

Rules the loader enforces: payload CRC checked before anything is written (`BAD_CRC`: the host just resends); raw
extents must fit the target (`TOO_BIG`, before any write); paths are validated (`BAD_PATH`); a chunk may start only at
or before the entry's committed count (`GAP` carries the committed count in `aux`; a resend of data it already holds is
acknowledged without a rewrite); `END_ENTRY` fsyncs, drops the page cache and re-reads the entry from the medium,
comparing CRC32 with the plan (`VERIFY`: the entry restarts from zero); `DONE` refuses unless every entry is complete.

**Resume.** The committed counts live in the loader's RAM, keyed by the CRC32 of the plan bytes. Sending the same BEGIN
again returns them, so a page reload, a new browser tab or a pulled cable continues from the last acknowledged chunk.
If the loader itself restarted, the counts are zero and everything is sent again (writes are idempotent).

**Windows (loader).** The loader answers the Microsoft OS 1.0 string descriptor (`MSFT100`, vendor code `0xCD`) and the
extended compat ID descriptor `WINUSB`, so Windows 8.1+ binds its inbox WinUSB driver by itself; checked in the VM test
(`descriptors:` lines). An OS 2.0 BOS descriptor is not served: FunctionFS has no hook for it, see `docs/installer.md`.

## File service (running OS, `caps` bit 1)

Install commands (2-6) answer `UNSUPPORTED` on the running OS, file commands answer `UNSUPPORTED` on the loader. Requests
that carry names are UTF-8 JSON objects; bulk data is binary. Roots are fixed names, mapped to directories by the device
profile (`usb_bridge.roots` in `device.json`): `games`, `saves`, `states`, `screenshots`, `reports` (a root can be
read-only). A path is relative to its root: `/`-separated, no empty, `.` or `..` component, no `\`, no control
characters, each name <= 255 bytes (<= 250 for a put, room for `.part`), whole path <= 1024. Anything else is `BAD_PATH`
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

**Music.** Files go to the `music` root with the ordinary verbs; a put is checked like a game (`GAME_REFUSED`, reasons `unknown_format`, `mismatch`, `bad_name`, `too_deep`, `no_space`). Accepted: `.mp3 .m4a .mp4 .3gp`.

**Saves.** Export and import move one zip through the `transfer` root with the verbs above: `saves.export` writes `saves-export.zip`
(reply `{root, path, size, files}`), the client GETs and DELETEs it; the client PUTs `saves-import.zip` (`overwrite`) and sends `saves.import`
(`{path}`), which validates the whole zip, backs up the current saves and places the files. Errors: `NO_SPACE`, `NOT_FOUND`, `BAD_REQUEST`
(invalid archive or request; message `<code>: <detail>`), `VERIFY` (damaged backup), `BAD_STATE` (another save operation is running).

**Put.** Data goes to `<path>.part` in the destination directory (missing directories are created inside the root).
`PUT_BEGIN` refuses with `EXISTS` when the destination exists and `overwrite` is not true (checked again at `PUT_END`),
`NO_SPACE` when the rest does not fit, `IS_DIR`, `READONLY`, `BAD_PATH`. A chunk may start only at or before `committed`
(`GAP`, `aux` = committed); data it already holds is acknowledged without a rewrite; past `size` is `TOO_BIG`.
`PUT_END` refuses with `BAD_STATE` until all bytes are in, then re-reads the `.part`, compares the CRC32 with the one from
`PUT_BEGIN` (`VERIFY`: the `.part` is deleted) and renames it onto the destination, replacing it only when `overwrite`
was set. Until then an existing file is untouched. **Resume:** a `PUT_BEGIN` with `resume: true` keeps the `.part` an
earlier session left (a page reload, another tab, a pulled cable: the device drops its handles when the host leaves) and
returns its size as `committed`; without `resume` it restarts from zero. At most 4 uploads are open at once.

**Delete.** One regular file, named exactly. Directories (`IS_DIR`), symlinks and anything outside the root (`BAD_PATH`),
read-only roots (`READONLY`) and missing files (`NOT_FOUND`) are refused and left alone; a `.part` file can be deleted.

Error codes added in v2: 10 `NOT_FOUND`, 11 `EXISTS`, 12 `IS_DIR`, 13 `BAD_ROOT`, 14 `READONLY`, 15 `NO_SPACE`,
16 `BAD_REQUEST` (not JSON, wrong field type, negative number).

## Game checks (`games` root, `usbbridge/gamecheck.py`)

The device decides; the site only shows the answer. A put into `games` is checked when `PUT_BEGIN` arrives (extension,
free space), again as soon as the leading bytes are in (the header of a `.3ds`/`.cci`/`.cxi`/`.cia`/`.3dsx`/`.elf`: a
refusal comes before the rest of a large file is sent) and once more on the finished `.part` before it is renamed. A
refusal deletes the `.part`, drops the handle and leaves an existing destination alone. Reply: error code 17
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
