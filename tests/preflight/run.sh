#!/bin/bash
# Tests for devices/rgds/card/preflight.sh: a tiny fixture image, one passing and one failing case per check group.
#   tests/preflight/run.sh        (runs inside the builder image: docker run ... eternalos-rgds-card; builds it with devices/rgds/card/build.sh first)
set -u
HERE=$(cd "$(dirname "$0")/../.." && pwd)
if ! command -v sfdisk >/dev/null 2>&1 || ! command -v mkfs.exfat >/dev/null 2>&1 || ! command -v mkimage >/dev/null 2>&1 || ! command -v mcopy >/dev/null 2>&1; then
  exec docker run --rm -v "$HERE":/work eternalos-rgds-card bash /work/tests/preflight/run.sh
fi
export PATH=$PATH:/usr/sbin:/sbin; PF=$HERE/devices/rgds/card/preflight.sh; FX=$HERE/tests/preflight/fixture.sh
T=$(mktemp -d); trap 'find "${T:?}" -mindepth 1 -delete; rmdir "$T"' EXIT; fails=0
{ echo '# fixture'; while IFS='|' read -r id _; do case $id in ''|'#'*) continue;; esac; echo "pin $id x x x LES-PRE-20769"; done < "$HERE/devices/rgds/card/pins.txt"; echo 'nonfree rkbin'; echo 'nonfree libmali'; } > "$T/SOURCES.txt"
grep -v '^pin libmali ' "$T/SOURCES.txt" > "$T/SOURCES-nolibmali.txt"
# case <name> <want pass|fail> <groups> <"ENV=.. ENV=.."> [extra preflight args]
case_() {
  local name=$1 want=$2 groups=$3 envs=$4; shift 4
  env $envs bash "$FX" "$T/c.img" >/dev/null 2>"$T/fx.err" || { echo "FAIL  $name: fixture build failed: $(tail -2 "$T/fx.err")"; fails=$((fails+1)); return; }
  VERSION=${PFV:-} ONLY=$groups bash "$PF" --sources "${SRCF:-$T/SOURCES.txt}" "$@" "$T/c.img" > "$T/out" 2>&1; rc=$?
  if { [ "$want" = pass ] && [ $rc = 0 ]; } || { [ "$want" = fail ] && [ $rc != 0 ]; }; then echo "PASS  $name ($want)"; else echo "FAIL  $name (wanted $want, rc=$rc)"; tail -3 "$T/out"; fails=$((fails+1)); fi
}
ALL=gpt,loader,esp,boot,kcfg,modules,devpack,data,games,licences
case_ "good image, all groups"                       pass $ALL ""
case_ "loader: 0xfcdc8c3b magic also accepted"       pass loader "LOADER=fcdc"
case_ "loader: no idblock magic at LBA 64"           fail loader "LOADER=none"
case_ "loader: no FIT at LBA 16384"                  fail loader "FIT=0"
case_ "loader: --no-nonfree skips the loader check"  pass loader "LOADER=none" --no-nonfree
case_ "gpt: names, 7 partitions, games last"         pass gpt ""
case_ "esp: boot.scr + env.txt + licences"           pass esp ""
case_ "esp: boot.scr missing"                        fail esp "SCR=0"
case_ "esp: boot.scr that never falls back to the other slot" fail esp "SCR=bad"
case_ "devpack: no watchdog sleep hook (a long sleep could reset the card on resume)" fail devpack "NOHOOK=1"
case_ "esp: boot.scr command line without eternalos.wdt=1 (a hung card never resets)" fail esp "SCR=nowdt"
case_ "devpack: ota.json with the A/B boot control"  pass devpack ""
case_ "devpack: ota.json bootctl none (no updates)"  fail devpack "OTABC=none"
PFV=0.1.0-beta.1; case_ "devpack: release file carries the tag's version and build (B1)" pass devpack "RELV=0.1.0-beta.1 RELB=100001"
case_ "devpack: release file still the fixed build 1 on a beta.1 card (B1)" fail devpack ""
case_ "devpack: release file with the right build but another version" fail devpack "RELV=0.1.0-rgds-beta RELB=100001"; PFV=0.1.0-rc4
case_ "devpack: rc card: build is the rc base + 4" pass devpack "RELV=0.1.0-rc4 RELB=104"; PFV=0.1.0-beta1
case_ "devpack: a hand build (VERSION is no release) keeps the static file" pass devpack ""; PFV=
case_ "devpack: RG DS device layer missing"          fail devpack "NOLAYER=1"
case_ "kcfg: needed options present"                 pass kcfg ""
case_ "kcfg: RD_ZSTD missing"                        fail kcfg "KCFG_DROP=RD_ZSTD"
case_ "kcfg: EXFAT_FS missing"                       fail kcfg "KCFG_DROP=EXFAT_FS"
case_ "modules: vermagic equals kernel version"      pass modules ""
case_ "modules: mali_kbase vermagic mismatch"        fail modules "MODVER=7.3.4"
case_ "devpack: layer, firmware, EULA, licences"     pass devpack ""
case_ "data: ext4 label eternalos-data"                   pass data ""
case_ "data: wrong label"                            fail data "DATA_LABEL=storage"
case_ "games: exFAT label ETERNALOS"                    pass games ""
case_ "games: wrong label"                           fail games "GAMES_LABEL=GAMES"
case_ "games: FAT instead of exFAT"                  fail games "GAMES_FS=vfat"
case_ "system: Azahar, OTA key and the first-start client present" pass system ""
case_ "system: no first-start client (eternalos-firstboot) in the system image" fail system "NOFB=1"
case_ "licences: SOURCES.txt lists every pin"        pass licences ""
SRCF=$T/SOURCES-nolibmali.txt case_ "licences: libmali missing from SOURCES.txt" fail licences ""
# gpt variants edit the good image with sfdisk
bash "$FX" "$T/g.img" >/dev/null 2>&1
mut() { cp --sparse=always "$T/g.img" "$T/m.img"; "$@" "$T/m.img" >/dev/null 2>&1; ONLY=gpt bash "$PF" "$T/m.img" > "$T/out" 2>&1; }
gpt_case() { local name=$1 want=$2; shift 2; mut "$@"; rc=$?; ONLY=gpt bash "$PF" "$T/m.img" >/dev/null 2>&1; rc=$?
  if { [ "$want" = pass ] && [ $rc = 0 ]; } || { [ "$want" = fail ] && [ $rc != 0 ]; }; then echo "PASS  $name ($want)"; else echo "FAIL  $name (wanted $want, rc=$rc)"; fails=$((fails+1)); fi; }
rename7() { sfdisk --part-label "$1" 7 gamez; }
gpt_case "gpt: renamed partition 7 (bad GPT name)"   fail rename7
cp --sparse=always "$T/g.img" "$T/m.img"; echo 'start=2048, size=81920' | sfdisk -q --no-reread -N 1 "$T/m.img" >/dev/null 2>&1; if ONLY=gpt bash "$PF" "$T/m.img" >/dev/null 2>&1; then echo "FAIL  gpt: loader inside esp (wanted fail)"; fails=$((fails+1)); else echo "PASS  gpt: esp starting inside the loader area (fail)"; fi
cp --sparse=always "$T/g.img" "$T/m.img"; sfdisk -q --part-type "$T/m.img" 7 0FC63DAF-8483-4772-8E79-3D69D8477DE4 >/dev/null 2>&1; if ONLY=gpt bash "$PF" "$T/m.img" >/dev/null 2>&1; then echo "FAIL  gpt: games not basic-data type (wanted fail)"; fails=$((fails+1)); else echo "PASS  gpt: games with a Linux type GUID (fail)"; fi
cp --sparse=always "$T/g.img" "$T/m.img"; sfdisk -q --part-label "$T/m.img" 6 'dat a' >/dev/null 2>&1; if ONLY=gpt bash "$PF" "$T/m.img" >/dev/null 2>&1; then echo "FAIL  gpt: bad data name (wanted fail)"; fails=$((fails+1)); else echo "PASS  gpt: bad name on partition 6 (fail)"; fi
[ $fails = 0 ] && echo "preflight tests: all passed" || { echo "preflight tests: $fails failed"; exit 1; }
