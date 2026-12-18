# Third-party licences on the card

One table: `licences/components.toml` (component, version, licence, source, text). `tools/gen-licences` reads it and writes `/usr/share/eternalos/licences/`
(one folder per component: `INFO.txt` + the full text files, plus `index.json`, `index.txt`, `README.txt`). `image/build-system.sh` runs it with the image's package
lists (`image/packages.txt`, Azahar's and melonDS's `runtime-packages.txt`) and `devices/rgds/card/pins.txt` (every card download); **it exits 1 and the image build stops when a
shipped Debian package or card download has no entry, or two entries claim one package.** Add a component = one `[[component]]` block (+ its text under `licences/texts/`).

- Debian packages: not copied; the entry points at each package's `/usr/share/doc/<pkg>/copyright`, which the image now keeps (`path-include=/usr/share/doc/*/copyright`).
- Settings app: About > "Open-source licences" (`about.licences`) shows `index.txt` in the existing text page; `sysbridge` reads the folder (`licences_dir`).
- ETERNALOS volume: `devices/rgds/card/overlay/etc/eternalos/storage.sh` copies the folder to `licences/` on every boot (exFAT cannot be filled at image build without root).
- Shipped with notice, maintainer approved: Rockchip DDR blob (`licences/texts/rockchip-ddr-notice.txt`; rkbin has no licence file) and libmali (Arm EULA LES-PRE-20769, full text).
- Source offer for the GPL parts stays in `docs/rgds-card-boot.md` section 3.
Test: `tests/unit/test_licences.py` (missing entry fails, double claim fails, real table covers the lists, EULA/GPL/OFL texts present).
