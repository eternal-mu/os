# Installer wire protocol (version 1)

Host (the web page) to loader (RAM-only program on the device) over one USB vendor interface: class `0xFF`, subclass
`0x44`, protocol `0x53`, one bulk OUT (ep1) and one bulk IN (ep2), VID:PID `1209:0001` (pid.codes test PID; replace
before release). Code: `site/lib/protocol.mjs` (host), `loader/eternalos-loader.c` (device). All integers little-endian.

**One message = one USB transfer.** A message whose total size is a multiple of 512 gets one pad byte, so every
transfer ends in a short packet and neither side relies on zero-length packets. The header `len` is exact.

```
Header (16 bytes): magic u32 "DSI1" | cmd u8 | flags u8 | seq u16 | len u32 | crc32 u32 (of the payload; 0 if empty)
```
Replies echo `seq`; reply cmd is `request | 0x80`, or `0xFF` for an error: `code u32 | aux u32 | utf-8 message`.

| cmd | request payload | ok reply payload |
|---|---|---|
| 1 HELLO | none | `version u32, max_chunk u32, target_bytes u64, files_free_bytes u64` (max u64 = unknown yet) |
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

**Windows.** The loader answers the Microsoft OS 1.0 string descriptor (`MSFT100`, vendor code `0xCD`) and the
extended compat ID descriptor `WINUSB`, so Windows 8.1+ binds its inbox WinUSB driver by itself; checked in the VM test
(`descriptors:` lines). An OS 2.0 BOS descriptor is not served: FunctionFS has no hook for it, see `docs/installer.md`.
