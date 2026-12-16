#!/bin/bash
# VM check for first boot (docs/firstboot.md). Needs a PRIVATE image copy: it edits the image between boots (loop mount), so never point it at the shared one.
#   R=/mnt/build/eternalos-mine tests/firstboot.sh [walk|install|missing|nostorage|all]      (R/out/eternalos.img must already carry tools/imgsync.sh --pkgs --firstboot BIN)
# The user's own system files come from $PRIV (Linux /mnt/build/eternalos/private, Mac ~/eternalos/private-src): fixes/{sysdata,nand,sdmc} and america/*.cia.
# They are copied into the guest image's /storage/eternalos/system/3ds only; nothing of theirs enters the repo, a screenshot name or the output.
# The device has no EternalOS setup and never asks for system files (they come with the EternalOS Connect install, docs/native-onboarding.md): its only screens are the install progress and files-missing.
#   walk      primed image (HOME installed) + files: boots straight to HOME (no EternalOS screen), boot-health marker
#   install   HOME not installed, files incl. the user's nand/sdmc: install progress on the device -> HOME, no dialog
#   bare      like install but only sysdata + CIAs (no nand/sdmc): the dialogs HOME shows when nothing pre-answers them
#   missing   HOME gone, no files: the files-missing screen (set the card up again with Connect); it does not leave by itself; Retry with no files stays
#   nostorage same but the ETERNALOS volume is not mounted: the storage-not-ready screen
# The VM has no splash overlay or card volume: a stub unit stands in for the overlay's splash-done and need_mount is off except in `nostorage`.
set -u
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd); export R=${R:?set R to a private VM dir with out/eternalos.img}; source "$HERE/tests/lib.sh"
PRIV=${PRIV:-/mnt/build/eternalos/private}; M=$R/mnt; IMGF=$R/out/eternalos.img; FAILED=0; mkdir -p $S $M
AZ=/home/kiosk/.local/share/azahar-emu
# LOADX=n stretches every wait n times (keys, polls) for a loaded host: the VM's frames lag the injected keys by seconds at load 50
LOADX=${LOADX:-1}
key() { python3 $T/qmp.py $R/qmp.sock key "$1" 150 >/dev/null; sleep "$(awk -v a="${2:-1.2}" -v x="$LOADX" 'BEGIN{print a*x}')"; }
SC=x; snap() { TAPWAIT=1 tapseq "fb-$SC-$1" >/dev/null; }
phase() { gx 'python3 /opt/eternalos/sysbridge/firstboot.py phase' | tail -1; }
wait_for() { local i; for i in $(seq $(( ${2:-60} * LOADX ))); do gx "$1" >/dev/null 2>&1 && return 0; sleep 2; done; return 1; }   # wait_for '<guest test>' [tries]

img_edit() {   # img_edit '<shell run as root with $G = guest root>'
  local L; L=$(sudo losetup -fP --show $IMGF) || return 1; sudo mount ${L}p2 $M || { sudo losetup -d $L; return 1; }
  G=$M bash -c "$1"; local rc=$?; sync; sudo umount $M; sudo losetup -d $L; return $rc; }

prep() {   # prep <scenario>: fresh first-boot state + fixture on the image, VM off
  local sc=$1 need=false; [ $sc = nostorage ] && need=true
  export sc PRIV need AZ
  img_edit '
    set -e; sudo=sudo
    $sudo rm -f $G/var/lib/eternalos/firstboot.json; $sudo mkdir -p $G/var/lib/eternalos
    $sudo bash -c "printf %s \"{\\\"storage\\\":{\\\"path\\\":\\\"/storage/eternalos\\\",\\\"need_mount\\\":$need}}\" > $G/etc/eternalos/firstboot.json"
    $sudo rm -rf --one-file-system $G/storage/eternalos; $sudo mkdir -p $G/storage/eternalos
    # nand/sdmc/sysdata back to what the image was primed with, then take HOME away where the scenario needs it
    [ -d $G$AZ/nand.primed ] || $sudo cp -a $G$AZ/nand $G$AZ/nand.primed
    $sudo rm -rf --one-file-system $G$AZ/nand; $sudo cp -a $G$AZ/nand.primed $G$AZ/nand
    case $sc in walk) ;; *) $sudo rm -rf --one-file-system $G$AZ/nand; $sudo mkdir -p $G$AZ/nand; $sudo chown 1000:1000 $G$AZ/nand;; esac
    case $sc in
      missing|nostorage) $sudo bash -c "printf %s \"{\\\"schema\\\":1,\\\"done\\\":true,\\\"language_pending\\\":null}\" > $G/var/lib/eternalos/firstboot.json";; esac
    F=$G/storage/eternalos/system/3ds
    if [ $sc = walk ] || [ $sc = install ] || [ $sc = bare ]; then
      $sudo mkdir -p $F/firmware $F/sysdata
      $sudo cp $PRIV/fixes/sysdata/aes_keys.txt $F/sysdata/
      $sudo cp $PRIV/america/*.cia $F/firmware/
      if [ $sc != bare ]; then $sudo cp -a $PRIV/fixes/nand $F/nand; $sudo cp -a $PRIV/fixes/sdmc $F/sdmc; fi
    fi
    # stand-in for the splash overlay (not in this image): it creates /run/eternalos and signals splash-done once the fade was requested
    $sudo tee $G/usr/local/bin/fb-splash-stub >/dev/null <<\U
#!/bin/bash
mkdir -p /run/eternalos; chmod 777 /run/eternalos
until [ -e /run/eternalos/fade ]; do sleep .2; done
touch /run/eternalos/splash-done; chmod 666 /run/eternalos/* 2>/dev/null
U
    $sudo chmod 755 $G/usr/local/bin/fb-splash-stub
    [ -f $G/etc/eternalos/splash.conf ] || echo "Virtual-1 0 0" | $sudo tee $G/etc/eternalos/splash.conf >/dev/null   # firstframe probes this output
    $sudo tee $G/etc/systemd/system/fb-splash-stub.service >/dev/null <<\U
[Unit]
Description=test stand-in for the splash overlay
Before=kiosk.service
[Service]
ExecStart=/usr/local/bin/fb-splash-stub
[Install]
WantedBy=multi-user.target
U
    $sudo ln -sf /etc/systemd/system/fb-splash-stub.service $G/etc/systemd/system/multi-user.target.wants/fb-splash-stub.service
    $sudo chown -R 1000:1000 $G$AZ/nand $G/home/kiosk/.local 2>/dev/null || true
  ' || { echo "prep $sc failed"; FAILED=1; return 1; }
}

boot() { T0=$(date +%s.%N); BOOT_TIMEOUT=${BOOT_TIMEOUT:-20} "$HERE/run.sh" --headless --keep >/dev/null 2>&1; true; }
up_s() { python3 -c "print('%.1f' % ($(date +%s.%N) - $T0))"; }
run_walk() { SC=walk
  prep walk || return; boot
  check "fresh boot goes straight to HOME (phase, no EternalOS screen)" "[ \"\$(phase)\" = home ]"
  check "HOME started (azahar runs)" "wait_for 'pgrep -x azahar >/dev/null' 40"
  check "no EternalOS client frame was drawn" "! gx 'test -e /run/eternalos/firstboot-frame'"
  check "HOME drew its first frame (marker)" "wait_for 'test -e /run/eternalos/home-frame' 90"
  echo "boot to HOME's first frame: $(up_s)s"; sleep 8; snap home
  vm_down
}
run_install() { local sc=$1; SC=$1
  prep $sc || return; boot
  check "[$sc] fresh boot shows the install progress (phase)" "[ \"\$(phase)\" = install ]"
  check "[$sc] files check sees the user's files in /storage/eternalos/system/3ds" "[ \"\$(bridge '{\"v\":1,\"cmd\":\"firstboot.files\"}' | jq_ 'd[\"result\"][\"ready\"]')\" = True ]"
  check "[$sc] install screen is up" "wait_for 'test -e /run/eternalos/firstboot-frame' 10"
  snap setup
  check "[$sc] install finished (HOME Menu data present)" "wait_for 'python3 /opt/eternalos/sysbridge/firstboot.py home-app | grep -q .app' 300"
  snap setup2   # the client exits by itself when the install is done
  check "[$sc] phase home after the install" "wait_for '[ \"\$(python3 /opt/eternalos/sysbridge/firstboot.py phase)\" = home ]' 20"
  own=$(gx "find $AZ/nand $AZ/sysdata $AZ/sdmc -not -user kiosk | head -3")
  check "[$sc] everything installed belongs to the kiosk user ${own:+(not: $own)}" "[ -z \"\$own\" ]"
  check "[$sc] HOME drew its first frame" "wait_for 'test -e /run/eternalos/home-frame' 120"
  sleep 10; snap home; sleep 5; snap home2; vm_down
}
run_dialogs() { local sc=bare; SC=dialogs   # lists HOME's first-run dialogs: only the user's sysdata + packages, then A on each (screenshots fb-dialogs-d*.png)
  prep bare || return; boot
  wait_for 'python3 /opt/eternalos/sysbridge/firstboot.py home-app | grep -q .app' 300
  wait_for 'test -e /run/eternalos/home-frame' 120 || echo "no HOME frame"
  local i; for i in 1 2 3 4 5 6 7 8; do sleep 4; snap d$i; key a 2; done; vm_down
}
run_missing() { local sc=$1; SC=$1
  prep $sc || return; boot
  check "[$sc] phase is missing" "[ \"\$(phase)\" = missing ]"
  check "[$sc] the client drew its first frame" "wait_for 'test -e /run/eternalos/firstboot-frame' 30"
  sleep 3; snap screen   # copy to check by eye: "System files missing" / "set the card up again with EternalOS Connect", Retry + Power Off, no add-files flow
  if [ $sc = missing ]; then
    key ret 2; snap retry   # Retry with no files: a notice, the screen stays (nothing polls, nothing exits by itself)
    check "[$sc] still on the missing screen after Retry" "gx 'pgrep -f eternalos-firstboot >/dev/null' && [ \"\$(phase)\" = missing ]"
  fi
  if [ $sc = nostorage ]; then
    check "[$sc] storage reported not ready" "[ \"\$(bridge '{\"v\":1,\"cmd\":\"firstboot.files\"}' | jq_ 'd[\"result\"][\"storage\"]')\" = False ]"
    check "[$sc] nothing was created on the system partition" "! gx 'test -e /storage/eternalos/system'"
  fi
  vm_down
}

case "${1:-all}" in
  walk) run_walk;; install) run_install install;; bare) run_install bare;; missing) run_missing missing;; nostorage) run_missing nostorage;; dialogs) run_dialogs;;
  all) run_walk; run_install install; run_missing missing; run_missing nostorage;;
esac
echo "screenshots: $S/fb-*.png"
[ $FAILED = 0 ] && echo "firstboot: ALL PASS" || echo "firstboot: FAILURES"
exit $FAILED
