# sysbridge API (v1)

Unix socket `/run/sysbridge.sock`, one JSON object per line, request → reply. Emulator-neutral: Azahar's HLE patches,
melonDS later and a settings app are all plain clients. No emulator types appear here.

Request: `{"id":<any>,"cmd":"<name>", ...args}`. Reply: `{"v":1,"id":<echo>,"ok":true,"result":{...}}` or
`{"v":1,"id":..,"ok":false,"error":"<code>"}`. Additive commands/fields do not bump `v`; breaking changes do.
Clients call `hello` first and check `api`.

| cmd | args | result |
|---|---|---|
| `hello` | | `api`, `name`, `schema` (store), `device` (profile name), `settings` (key list) |
| `ping` | | `pong` |
| `settings.all` | | `values` map |
| `settings.get` / `settings.set` | `key` / `key`,`value` | `value` / `{}` (applies to hardware, persists) |
| `power.status` | | `present`, `percent`, `charging`, `level` (0..5, 3DS scale) |
| `time.get` / `time.set` | / `epoch` | `epoch`, `zone` / `{}` (disables NTP, sets clock) |
| `wifi.scan` | `fresh?` | `networks`: `[{ssid, security: open\|wep\|wpa\|wpa2\|wpa3, signal 0-100}]` (cached, refreshed every 6 s) |
| `wifi.status` | | `enabled`, `linked`, `ssid`, `signal`, `level` (0..3), `slot` |
| `wifi.slot_set` / `slot_get` / `slot_delete` | `slot` 1..3, `ssid`, `security`, `passphrase` | slots are NetworkManager profiles `eternalos-slotN` |
| `wifi.connect` / `wifi.disconnect` | `slot` | blocks until link or error |
| `wifi.enable` | `enabled` | drives rfkill |

Errors: `bad_request`, `bad_value`, `unknown_cmd`, `internal`, and wifi: `bad_password`, `not_found`, `unsupported` (WPA3 slot),
`rfkill`, `timeout`, `dhcp`, `failed`.

## Settings keys (store schema 1, `/var/lib/eternalos/settings.json`)
`display.brightness` int 1-100 · `audio.volume` int 0-100 · `audio.mute` bool · `time.zone` tz name.
A file with a newer `schema` is read-only (never overwritten). Older schemas are migrated on load.

## Device profile (`/etc/eternalos/device.json`, sources in `profiles/`)
Screens, inputs, `battery.path`, `backlight.path`, `audio.backend`, `wifi.interface`. A different handheld = a different file, no code change.
