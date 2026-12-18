#!/bin/bash
# DS / DSi modes in the arm64 VM (macOS, HVF): each melonDS mode boots to its menu on both panels, eternalos-mode switches 3ds -> ds -> dsi -> 3ds,
# sleep pause/resume keeps the process, a state save and reload round-trips, the generated config has the right paths and TZ.
#   tests/modes.sh [--no-build-disk]      needs: melonds/build.sh + melonds/extra-libs.sh done, the 3DS image ($ETERNALOS_WORK/out/eternalos.img),
#                                         and the user's own DS/DSi files (DS_FILES, tests/modes-disk.sh). Screenshots stay in $ETERNALOS_WORK/ds-vm/shots (private).
# Output: one PASS/FAIL line per check, boot times, then "modes: ALL PASS". MENU_WAIT (s) bounds how long a menu may take (default 90).
cd "$(dirname "$0")/.." && HERE=$PWD; source host/mac/env.sh
V=$ETERNALOS_WORK/ds-vm; mkdir -p $V/out $V/shots; export R=$V; S=$R/shots; MENU_WAIT=${MENU_WAIT:-90}; FAILED=0
check() { if eval "$2"; then echo "PASS  $1"; else echo "FAIL  $1"; FAILED=1; fi; }
gx() { python3 $HERE/tools/gx.py "$@"; }
now() { python3 -c 'import time; print(f"{time.time():.1f}")'; }
panel() { gx "/opt/eternalos/tests/panelstat.py $1 ${2:-}" | tail -1; }            # -> "Virtual-1 0.167 108 [sum]"
frac() { echo "$1" | awk '{print $2}'; }
nonblack() { awk -v f="$(frac "$1")" 'BEGIN{exit !(f>0.02)}'; }
# wait until both panels show something; prints seconds since $1 (a timestamp) or 999
both_up() { local t0=$1 a b; for _ in $(seq $((MENU_WAIT * 2))); do a=$(panel Virtual-1); b=$(panel Virtual-2)
    if nonblack "$a" && nonblack "$b"; then python3 -c "import time; print(f'{time.time()-$t0:.1f}')"; return; fi; sleep 1; done; echo 999; }
fs_both() { local _; for _ in $(seq ${1:-1}); do [ "$(gx /opt/eternalos/tests/swayfs.py | tail -1 | tr -d '\r')" = 2 ] && return 0; sleep 1; done; return 1; }   # both melonDS windows fullscreen, within N s
mel_env() { gx "tr '\\0' '\\n' < /proc/\$(pgrep -u kiosk -x melonDS | head -1)/environ | grep -E '^$1='" | tail -1 | tr -d '\r'; }
shotpair() { python3 tools/guestshot.py $R/ser.sock $S/$1-top.png Virtual-1 && python3 tools/guestshot.py $R/ser.sock $S/$1-bot.png Virtual-2; }   # private, never committed
bridge() { gx "printf '%s\\n' '$1' | python3 -c \"import socket,sys; s=socket.socket(socket.AF_UNIX); s.connect('/run/sysbridge.sock'); s.send(sys.stdin.read().encode()); print(s.makefile().readline().strip())\""; }

echo "== unit tests"; python3 -m unittest discover -s modes/tests 2>&1 | tail -3; check "unit tests" 'python3 -m unittest discover -s modes/tests >/dev/null 2>&1'
[ "$1" = --no-build-disk ] || tests/modes-disk.sh >/dev/null 2>&1 || { echo "FAIL  data disk build"; exit 1; }
export QEMU_EXTRA="-drive file=$V/data.img,if=none,id=hd1,format=raw,readonly=on -device virtio-blk-pci,drive=hd1"
if [ "${SHARED:-0}" = 1 ]; then
  # the shared system image on the 7-partition test disk (image/assemble-disk.sh; modes, melonDS and its libs are in the image, the user's files go to
  # the `games` volume at /storage/eternalos/system like the installer will put them). DISK = a test disk whose data partition holds the user's 3DS files (HOME).
  # It is a thin overlay on the disk, 2 GiB bigger: the first boot grows `games` into it (the shipped volume is 1 GiB; the extra 2 GiB lets the grow be seen).
  qemu-img create -q -f qcow2 -F qcow2 -b "${DISK:-$HOME/.cache/eternalos-build-vm/out/disk-qemu-arm64-private.qcow2}" $V/shared.qcow2 && qemu-img resize -q $V/shared.qcow2 +2G
  BOOTLINE=$(DISK=$V/shared.qcow2 tools/run-arm64.sh --headless --keep --two-screens | tail -1); echo "$BOOTLINE"
  trap 'p=$(cat $R/qemu.pid 2>/dev/null); [ -n "$p" ] && kill $p 2>/dev/null' EXIT
  for _ in 1 2 3 4 5 6; do   # the first serial login can time out while HOME is still starting under llvmpipe: retry (idempotent)
    N=$(gx -t 90 'mkdir -p /run/dsdata /storage/eternalos/system /storage/eternalos/games/ds && { mountpoint -q /run/dsdata || mount -o ro /dev/disk/by-label/dsdata /run/dsdata; } && cp -R /run/dsdata/system/. /storage/eternalos/system/ && cp /run/dsdata/games/* /storage/eternalos/games/ds/ && echo files=$(find /storage/eternalos/system -type f | wc -l)' | grep -o 'files=[0-9]*' | tail -1); echo "copy attempt: ${N:-no output}"; [ "${N#files=}" -ge 7 ] 2>/dev/null && break; N=; sleep 10; done
  echo "user files copied into the games volume: ${N:-none}"
  # a fresh card shows the setup wizard first (docs/firstboot.md). The test marks it done the way a finished wizard would, then restarts the session -> HOME
  gx -t 60 'python3 -c "import sys,json; sys.path.insert(0,\"/opt/eternalos/sysbridge\"); import firstboot as f; json.dump({\"schema\": f.STATE_SCHEMA, \"done\": True, \"language_pending\": None}, open(f.DEFAULT_STATE, \"w\"))" && systemctl restart kiosk && echo marked' | tail -1
  for _ in $(seq 60); do [ "$(gx 'python3 /opt/eternalos/sysbridge/firstboot.py phase; pgrep -u kiosk -x azahar | head -1' | tr '\n' ' ' | grep -o '^home [0-9]*')" != "" ] && break; sleep 3; done; sleep 25
  echo "phase and Azahar pid after the wizard is marked done: $(gx 'python3 /opt/eternalos/sysbridge/firstboot.py phase; pgrep -u kiosk -x azahar | head -1' | tr '\n' ' ')"
  DM='runuser -u kiosk -- eternalos-mode'; GAME=/storage/eternalos/games/ds/loop.nds
  # the boot splash is in the shared image (stage/splash via image/build-system.sh): its unit ran, the hand-over happened, firstframe printed the marker the boot timer waits for
  check "eternalos-splash.service ran without failing and handed over (splash-done)" '! gx "systemctl is-failed eternalos-splash.service" | tail -1 | grep -qx failed && gx "test -e /run/eternalos/splash-done && echo done" | tail -1 | grep -q done'
  check "firstframe printed its boot marker (the boot timer works): ${BOOTLINE}" 'echo "$BOOTLINE" | grep -q "power-on to first HOME frame"'
  check "the applets service installed the EternalOS settings app into the data partition" 'gx "systemctl is-failed eternalos-applets.service; ls /home/kiosk/.local/share/azahar-emu/sdmc/Nintendo*/*/*/title/00040000/00d5b100/content/*.tmd" | tail -2 | grep -q tmd'
else
  [ -f $V/out/eternalos.img ] || /bin/cp -c $ETERNALOS_WORK/out/eternalos.img $V/out/eternalos.img
  host/mac/run.sh --headless --keep --two-screens | tail -1
  trap 'p=$(cat $R/qemu.pid 2>/dev/null); [ -n "$p" ] && kill $p 2>/dev/null' EXIT
  gx 'mkdir -p /mnt/dsdata && mount -o ro /dev/disk/by-label/dsdata /mnt/dsdata && /mnt/dsdata/modes-files.sh && mkdir -p /opt/eternalos/tests && cp /mnt/dsdata/tests-guest/* /opt/eternalos/tests/' | tail -1
  DM='runuser -u kiosk -- eternalos-mode'; GAME=/storage/games/loop.nds   # as the session user, like the session start and sysbridge's mode.switch; GAME=/storage/games/loop.nds
fi
KS0=$(gx "journalctl -u kiosk --no-pager | grep -c Started" | tail -1 | tr -d "\r"); echo "kiosk starts before the switches: $KS0"; echo "status: $(gx "eternalos-mode status" | tail -1)"; gx "ls -l /storage/eternalos/system/*/ | head -20"
# sysbridge settings the generator reads
bridge '{"id":1,"cmd":"settings.set","key":"time.zone","value":"Asia/Tokyo"}' >/dev/null
bridge '{"id":2,"cmd":"settings.set","key":"gfx.resolution","value":"2x"}' >/dev/null
echo "== 3DS baseline"; A=$(panel Virtual-1); check "3DS HOME on the top panel before any switch" 'nonblack "$A"'
check "status lists the three modes and no missing files" 'gx "eternalos-mode status" | grep -q "\"running\": \"azahar\"" && ! gx "eternalos-mode status" | grep -q "\"missing\": {\"3ds\": \[\], \"ds\": \[\"" '
echo "== generated config"
gx "$DM config ds --storage /storage" > $S/cfg-ds.txt; gx "$DM config dsi --storage /storage" > $S/cfg-dsi.txt
check "DS config: console type 0, DS BIOS/firmware paths under /storage/eternalos/system/ds" 'grep -q "ConsoleType = 0" $S/cfg-ds.txt && grep -q "FirmwarePath = \"/storage/eternalos/state/ds/firmware.bin\"" $S/cfg-ds.txt && grep -q "BIOS9Path = \"/storage/eternalos/system/ds/bios9.bin\"" $S/cfg-ds.txt'
check "DSi config: console type 1, NAND + DSi BIOS/firmware paths" 'grep -q "ConsoleType = 1" $S/cfg-dsi.txt && grep -q "NANDPath = \"/storage/eternalos/state/dsi/nand.bin\"" $S/cfg-dsi.txt && grep -q "BIOS7Path = \"/storage/eternalos/system/dsi/bios7i.bin\"" $S/cfg-dsi.txt'
check "config env carries the sysbridge zone (TZ Asia/Tokyo)" 'grep -q "\"TZ\": \"Asia/Tokyo\"" $S/cfg-ds.txt'
check "render size follows gfx.resolution only on the OpenGL renderer (software stays 1x)" 'grep -q "ScaleFactor = 1" $S/cfg-ds.txt'

echo "== DS mode"; T0=$(now); gx -t 120 "$DM ds" | tail -1; D=$(both_up $T0)
echo "DS firmware menu on both panels: ${D}s"; check "DS mode reaches the firmware menu on both panels within ${MENU_WAIT}s" '[ "$D" != 999 ]'
check "both melonDS windows are fullscreen (menu bars hidden by melonDS's own toggle)" '[ "$(gx /opt/eternalos/tests/swayfs.py | tail -1 | tr -d "\r")" = 2 ]'
BOOT_DS=$D; shotpair ds
check "melonDS runs as the session user with the process TZ from sysbridge" '[ "$(mel_env TZ)" = "TZ=Asia/Tokyo" ]'
check "the generated config sits in the mode dir and names the DS files" 'gx "grep -c eternalos/system/ds /storage/eternalos/run/ds/xdg/melonDS/melonDS.toml" | tail -1 | grep -q "^2$"'
PID_DS=$(gx 'pgrep -u kiosk -x melonDS | head -1' | tail -1 | tr -d '\r')
echo "== HOME in DS mode (key B, what the system-key daemon taps)"; python3 tools/qmp.py $R/qmp.sock key b 150; sleep 12
PID_DS2=$(gx 'pgrep -u kiosk -x melonDS | head -1' | tail -1 | tr -d '\r'); P=$(panel Virtual-1)
check "HOME tap relaunches the DS firmware menu (new melonDS process, panel up)" '[ -n "$PID_DS2" ] && [ "$PID_DS2" != "$PID_DS" ] && nonblack "$P"'

check "sysbridge's mode file /run/eternalos/mode says ds" '[ "$(gx "cat /run/eternalos/mode" | tail -1 | tr -d "\r")" = ds ]'
echo "== switch ds -> dsi"; T0=$(now); gx -t 180 "$DM dsi" | tail -1; D=$(both_up $T0); BOOT_DSI=$D
echo "DSi Menu on both panels: ${D}s"; check "DSi mode reaches its menu on both panels within ${MENU_WAIT}s" '[ "$D" != 999 ]'; shotpair dsi
check "ds -> dsi stopped the DS emulator (one melonDS, ConsoleType 1 config in use)" '[ "$(gx "pgrep -u kiosk -x melonDS | wc -l" | tail -1 | tr -d "\r")" = 1 ] && gx "grep -q \"ConsoleType = 1\" /storage/eternalos/run/dsi/xdg/melonDS/melonDS.toml"'
LOGERR=$(gx 'grep -iE "could not|not found|failed|error" /storage/eternalos/log/melonds.log | grep -v ALSA | grep -vE "rtc.bin|firmware.mch" | grep -vE "Failed to open .*/saves/(ds|dsi)/[^ ]*[.]sav" | head -3'); [ -n "$LOGERR" ] && echo "melonDS log: $LOGERR"
# a game cart's save is created on its first run: melonDS tries to open it read-only first and logs that (the Games cart is DS mode's home)
check "melonDS did not report a missing file or a failed load" '[ -z "$LOGERR" ]'
echo "== HOME in DSi mode (key B -> DSi power button hotkey -> guest reset to the DSi Menu)"
PID_A=$(gx 'pgrep -u kiosk -x melonDS | head -1' | tail -1 | tr -d '\r'); sleep 5; R1=$(panel Virtual-1 "0 0 200 60"); python3 tools/qmp.py $R/qmp.sock key b 150; sleep 3; R2=$(panel Virtual-1 "0 0 640 480")
PID_B=$(gx 'pgrep -u kiosk -x melonDS | head -1' | tail -1 | tr -d '\r'); sleep 10; D=$(both_up $(now)); 
check "HOME tap in DSi mode keeps the emulator (same pid) and returns to a lit DSi Menu" '[ "$PID_A" = "$PID_B" ] && [ "$D" != 999 ]'

echo "== sleep: pause/resume (the hook exactly as systemd-sleep calls it)"
# QEMU's arm64 virt machine has no wakeable S3 state: QMP system_wakeup is refused and a real suspend can wedge the serial console.
# So the hook is run the way systemd does ("pre suspend" / "post suspend"); SLEEP_REAL=1 additionally tries a real suspend with an RTC alarm.
HOOK=/usr/lib/systemd/system-sleep/eternalos-modes
gx 'rm -f /run/eternalos-sleep.log'; PID=$(gx 'pgrep -u kiosk -x melonDS | head -1' | tail -1 | tr -d '\r')
gx "$HOOK pre suspend"; ST1=$(gx "awk '{print \$3}' /proc/$PID/stat" | tail -1 | tr -d '\r')
U1=$(gx "awk '{print \$14+\$15}' /proc/$PID/stat" | tail -1 | tr -d '\r'); sleep 4; U2=$(gx "awk '{print \$14+\$15}' /proc/$PID/stat" | tail -1 | tr -d '\r')
check "pre: melonDS is stopped (state $ST1) and uses no CPU while asleep ($U1 -> $U2)" '[ "$ST1" = T ] && [ "$U2" = "$U1" ]'
gx "$HOOK post suspend"; sleep 4; PID2=$(gx 'pgrep -u kiosk -x melonDS | head -1' | tail -1 | tr -d '\r')
V1=$(gx "awk '{print \$14+\$15}' /proc/$PID2/stat" | tail -1 | tr -d '\r'); sleep 4; V2=$(gx "awk '{print \$14+\$15}' /proc/$PID2/stat" | tail -1 | tr -d '\r')
check "post: the same melonDS process runs again (CPU time $V1 -> $V2)" '[ -n "$PID" ] && [ "$PID" = "$PID2" ] && [ "$V2" -gt "$V1" ]'
check "both panels are lit after resume" 'nonblack "$(panel Virtual-1)" && nonblack "$(panel Virtual-2)"'
if [ "${SLEEP_REAL:-0}" = 1 ]; then
  gx 'echo $(( $(date +%s) + 25 )) > /sys/class/rtc/rtc0/wakealarm; systemctl suspend --no-block; echo issued' | tail -1; sleep 45
  echo "real suspend log: $(gx -t 90 'cat /run/eternalos-sleep.log' | tr '\n' ' ')"
fi

echo "== state save and reload (the deep-sleep path: Shift+F8 / F8 through the virtual keyboard)"
gx 'rm -f /storage/eternalos/states/dsi/*.ml8'; OUT=$(gx -t 90 "$DM state save" | tail -1); echo "save: $OUT"
SZ=$(gx 'stat -c %s /storage/eternalos/states/dsi/firmware.ml8' | tail -1 | tr -d '\r')
check "save state wrote the reserved slot file (${SZ:-0} bytes)" '[ "${SZ:-0}" -gt 1000000 ]'
gx 'pkill -x melonDS' >/dev/null; sleep 3; T0=$(now); gx -t 180 "$DM dsi" | tail -1; both_up $T0 >/dev/null; sleep 6
OUT=$(gx -t 60 "$DM state load" | tail -1); sleep 3; echo "load: $OUT"
check "load state after a cold restart answers ok and melonDS stays up with no load error" '[ "$OUT" = ok ] && gx "pgrep -u kiosk -x melonDS" | tail -1 | grep -q "^[0-9]" && ! gx "grep -i \"Failed\" /storage/eternalos/log/melonds.log | grep -vE \"rtc.bin|firmware.mch\" | grep -ci state" | tail -1 | grep -qv "^0$"'
check "both panels are still lit after the load" 'nonblack "$(panel Virtual-1)" && nonblack "$(panel Virtual-2)"'

echo "== game boot: eternalos-mode ds --game <homebrew>"
gx -t 120 "$DM ds --game $GAME" | tail -1; sleep 8
check "a game passed with --game reaches melonDS as its argument and selects direct boot" 'gx "tr \"\\0\" \" \" < /proc/\$(pgrep -u kiosk -x melonDS | head -1)/cmdline" | grep -q "loop.nds" && gx "grep -q \"DirectBoot = true\" /storage/eternalos/run/ds/xdg/melonDS/melonDS.toml"'

echo "== back to 3DS"; gx -t 120 "$DM 3ds" | tail -1; sleep 15; A=$(panel Virtual-1); B=$(panel Virtual-2)
check "the mode file says 3ds after the switch back" '[ "$(gx "cat /run/eternalos/mode" | tail -1 | tr -d "\r")" = 3ds ]'
check "ds -> 3ds: melonDS gone, Azahar HOME on the top panel" '! gx "pgrep -u kiosk -x melonDS" | tail -1 | grep -q "^[0-9]" && gx "pgrep -u kiosk -x azahar" | tail -1 | grep -q "^[0-9]" && nonblack "$A"'
check "sysbridge's supervisor did not restart the session during the switches" '! gx "journalctl -u kiosk --no-pager | grep -c Started" | tail -1 | grep -qv "^${KS0:-1}$"'
echo "== sysbridge mode.current / mode.switch, and the session start (eternalos-boot -> eternalos-mode --boot)"
check "mode.current says 3ds and lists the three modes" 'bridge "{\"id\":3,\"cmd\":\"mode.current\"}" | tail -1 | grep -q "\"mode\": \"3ds\".*\"ds\"" '
T0=$(now); bridge '{"id":4,"cmd":"mode.switch","mode":"ds"}' >/dev/null; D=$(both_up $T0)
check "mode.switch ds from the bridge boots the DS menu on both panels (${D}s) and stores session.mode" '[ "$D" != 999 ] && bridge "{\"id\":5,\"cmd\":\"settings.get\",\"key\":\"session.mode\"}" | tail -1 | grep -q "\"ds\""'
check "mode.switch refuses an unknown system" 'bridge "{\"id\":6,\"cmd\":\"mode.switch\",\"mode\":\"psp\"}" | tail -1 | grep -q "\"ok\": false"'
gx 'systemctl restart kiosk' >/dev/null; T0=$(now); sleep 5; BOOT_SESSION=$(both_up $T0)
echo "session restart -> last-used system (DS) menu on both panels: ${BOOT_SESSION}s"
check "a session start boots the last-used system (DS), not 3DS" '[ "$BOOT_SESSION" != 999 ] && gx "pgrep -u kiosk -x melonDS" | tail -1 | grep -q "^[0-9]" && ! gx "pgrep -u kiosk -x azahar" | tail -1 | grep -q "^[0-9]"'
# eternalos-mode --boot returns after arrange() has sent melonDS's fullscreen hotkey (1.5 s settle after both windows map), but a session start is asynchronous:
# both panels lit is not "arranged". Wait for the fullscreen state (arrange waits up to 20 s), not a fixed moment.
check "the session start has both melonDS windows fullscreen" 'fs_both 30'
bridge '{"id":7,"cmd":"mode.switch","mode":"3ds"}' >/dev/null; sleep 20
check "mode.switch 3ds returns to Azahar" 'gx "pgrep -u kiosk -x azahar" | tail -1 | grep -q "^[0-9]" && ! gx "pgrep -u kiosk -x melonDS" | tail -1 | grep -q "^[0-9]"'

echo; echo "boot to menu in the VM: DS ${BOOT_DS}s, DSi ${BOOT_DSI}s (includes the emulator stop and config write)"
[ $FAILED = 0 ] && echo "modes: ALL PASS" || { echo "modes: FAILURES"; exit 1; }
