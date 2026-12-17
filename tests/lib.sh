# Shared helpers for the headless VM checks. source this. Everything drives the VM over QMP (taps) and serial (guest shell).
export R=${R:-${ETERNALOS_WORK:-/mnt/build/eternalos}}; HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd); T=$HERE/tools; S=$R/shots
gx() { python3 $T/gx.py "$@"; }                           # guest shell command
vm_up() { "$HERE/run.sh" --headless --keep | tail -1; }
# SR-06: the bench has nobody to hold L + R, so it switches the on-device confirmation off (root-owned marker on /run, gone at reboot; sysbridge/confirm.py)
confirm_off() { gx 'install -m 0600 /dev/null /run/eternalos-confirm-bypass' >/dev/null; }
vm_down() { local p; [ -f $R/qemu.pid ] || return 0; read -r p < $R/qemu.pid; kill "$p" 2>/dev/null; for _ in $(seq 20); do kill -0 "$p" 2>/dev/null || break; sleep 1; done; }
shot() { n=$1; shift; TAPWAIT=${TAPWAIT:-3} $T/ui.sh "$@" ; }
tapseq() { TAPWAIT=${TAPWAIT:-3} $T/ui.sh "$@"; }          # tapseq <name> tap X Y ... -> screenshot $S/<name>.png
bridge() { gx "printf '%s\\n' '$1' | python3 -c \"import socket,sys; s=socket.socket(socket.AF_UNIX); s.connect('/run/sysbridge.sock'); s.send(sys.stdin.read().encode()); print(s.makefile().readline().strip())\""; }
fixture_up() { gx '/opt/eternalos/tests/wifi-fixture.sh up && sleep 8 && echo fixture-ready'; }
# 3DS UI coordinates (1280x800 screen, bottom screen below y=400)
settings_open() { TAPWAIT=${NAVWAIT:-15} tapseq nav-settings tap 500 664 tap 768 779 >/dev/null; }
inet_settings() { TAPWAIT=3 tapseq nav-inet tap 515 552 >/dev/null; }
check() { if eval "$2"; then echo "PASS  $1"; else echo "FAIL  $1"; FAILED=1; fi; }
# fresh image state (no connection saved): Settings > Internet Settings > Connection Settings > New Connection > Manual Setup > Search for Access Point
nav_search_ap() { settings_open; TAPWAIT=${NAVTAP:-5} tapseq nav-ap tap 515 552 tap 640 773 tap 640 773 tap 640 773 tap 640 493 tap 640 485 tap 527 663 tap 640 485 >/dev/null; }
aclog() { gx "grep -a 'Service.AC\|Service <Error>.*ac:' /home/kiosk/.local/share/azahar-emu/log/azahar_log.txt | tail -${1:-8} | cut -c1-260"; }
# status-bar Internet pill colour from a screenshot: blue = Internet, grey = Enabled/Disabled
pill() { python3 -c "
from PIL import Image; import sys
p=Image.open('$S/$1.png').convert('RGB').getpixel((360,8)); print('internet' if p[2]>200 and p[0]<100 else 'idle')"; }
jq_() { python3 -c "import sys,json; d=json.loads(sys.stdin.read().strip().splitlines()[-1]); print(eval(sys.argv[1]))" "$1"; }
aclog_unimpl() { gx "grep -a 'unimplemented function' /home/kiosk/.local/share/azahar-emu/log/azahar_log.txt | grep -a \"port='ac:\|port='frd:u\" | cut -c1-200"; }
blue() { python3 -c "
from PIL import Image
p=Image.open('$S/$1.png').convert('RGB').getpixel(($2,$3)); print('blue' if p[2]>200 and p[0]<120 else 'other')"; }
# colour class of a screenshot pixel: blue | orange | other
hue() { python3 -c "
from PIL import Image
r,g,b=Image.open('$S/$1.png').convert('RGB').getpixel(($2,$3)); print('blue' if b>200 and r<120 else 'orange' if r>200 and 80<g<170 and b<100 else 'other')"; }
# Settings > Other Settings > Date & Time > Current Time (fresh HOME)
nav_current_time() { TAPWAIT=8 tapseq nav-a tap 500 664 >/dev/null; TAPWAIT=25 tapseq nav-b tap 768 779 >/dev/null; TAPWAIT=10 tapseq nav-c tap 761 680 >/dev/null
  TAPWAIT=12 tapseq nav-dt tap 664 599 >/dev/null; TAPWAIT=8 tapseq nav-ct tap 640 660 >/dev/null; }
consoleclock() { gx -t 40 "grep -a 'ConsoleClock rebased' /home/kiosk/.local/share/azahar-emu/log/azahar_log.txt | tail -1" | sed -n 's/.*host: \([0-9:]*\).*/\1/p'; }
