# Connect over Wi-Fi (and the USB network)

The Connect manage app (files, saves, music, crash reports) works over Wi-Fi and over the USB cable's network (no WebUSB needed), at one name, `http://eternalos.local:8731`. **Install is USB only.** Wire contract:
`installer/PROTOCOL.md` "Wi-Fi transport".

## For the user
1. On the device: Settings > Developer > **Connect over Wi-Fi**, turn it on (off by default).
2. The page shows two addresses, `http://eternalos.local:8731` and the same by the handheld’s IP address (`http://<address>:8731`), and the password: **Show password** reveals it
   once (right after the first time it is turned on); **New password** makes another. Only a hash is kept, so a forgotten password is replaced, not recovered.
3. In any browser on the same Wi-Fi open the address (the IP one if `.local` does not open: some networks and Windows without Bonjour do not resolve it), type the password.
eternal.mu only links to these steps; the page you use is served by the device.

## Over the USB cable
The same server also listens on the USB network gadget (`usb0`, brought up with `169.254.170.2` and a DHCP lease for the host): plug in, open `http://eternalos.local:8731` (or the IP). No setting, no password
(rule below). The WebUSB page on eternal.mu reads `manage_urls` from HELLO and offers **Open EternalOS Connect** (`installer/PROTOCOL.md`). Profile `connect.usb: false` turns the USB listener off.
**No password only if the peer is provably on the USB link:** the listening socket is bound to the `usb0` device (`SO_BINDTODEVICE`) and the peer address is inside usb0's network. If the system refuses the device bind, the
USB link falls back to the password like Wi-Fi. The unit therefore runs whenever usb0 is served, even with the Wi-Fi setting off; only the Wi-Fi listener follows the setting.

## How it works
- Setting `connect.wifi` (schema, default off). `sysbridge/connectwifi.py` `Connect` writes `/var/lib/eternalos/connect/connect.json` (mode 0600: `enabled`, `port`, `name`,
  `own_mdns`, and the credential `salt`, `iterations`, `key`) and starts `eternalos-connect.service` (stops it when off, removes `/run/eternalos-connect/enabled`; the unit has no `[Install]`).
  A 5 s poll retries a failed start. A new password restarts the unit, which ends every session.
- `usbbridge/wifi.py` is the server: stdlib HTTP + WebSocket (`wsframe.py`), bound to the **Wi-Fi interface's address only** (`dev.wifi.iface` / `wifi.interface` / `wlan0`; never `0.0.0.0`, never
  `usb0`), re-bound when DHCP changes the address, closed when Wi-Fi drops. It exits 3 when the state file says the setting is off. `service.py` is the only verb implementation (`Bridge(transport="wifi")`).
- mDNS: `usbbridge/mdns.py` answers A queries for `<name>.local` (default `eternalos`, profile `connect.hostname`) on each served link with that link's address (one responder per link, `IP_MULTICAST_ALL` off) unless avahi runs, in which case avahi's host name is shown and ours stays quiet.
- Profile (`device.json`): `"connect": {"port": 8731, "hostname": "eternalos", "dir": "/var/lib/eternalos/connect"}`.
- Client for tests and the VM: `python3 usbbridge/wificlient.py HOST 8731 PASSWORD [list ROOT [PATH] | homes | info]`.

## The page
`connect/` is the built manage app (generated from the eternal.mu Connect sources: `node scripts/build-device-app.mjs --out <repo>/connect` in the CL repo's `site/upstream/web`; relative paths, no external fetches). `image/install-connect.sh` copies it to
`/usr/share/eternalos/connect/` in the image (called from `image/build-system.sh`; `tests/unit/test_connect_bundle.py` checks the files land there and that every asset the page names is served by `usbbridge/wifi.py`'s path rule).

## Security notes
- **LAN only, plain HTTP.** Nothing is encrypted: anyone on the Wi-Fi can read the files you move and the page's script. The password is what protects the device; the setting's help text says so.
- The password is never sent: a one-time nonce is answered with an HMAC under a PBKDF2 key (50000 rounds, per-device salt). Someone who records a login can try passwords offline (10 characters from 31, about 50 bits): use it on networks you trust.
- 5 wrong passwords lock every login for 60 s; the count lives in the server process (a restart of the unit resets it).
- Host and Origin checks stop other web pages from driving the socket; static files cannot leave `/usr/share/eternalos/connect/`.
- Both links share one logged-in session at a time (a login on either takes over). Do not use USB and Wi-Fi Connect to write the same file at once (two services, two upload tables).
- No cloud relay, no port forwarding, no TLS: do not expose the port to the internet.

## Tests
`tests/unit/test_wifi_wsframe.py`, `test_wifi_auth.py`, `test_wifi_server.py` (HTTP, upgrade, auth, verbs through the real `service.py`, path rules, delete and overwrite), `test_wifi_listener.py` (bind rules,
off = no start), `test_wifi_mdns.py`, `test_connect_wifi.py` (setting, unit, password, schema); applet walks in `tests/settings-app/` (3DS) and `tests/settings-app/nds/` (DS/DSi).
