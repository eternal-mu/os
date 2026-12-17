#!/bin/bash
# Developer SSH in the VM: fresh image -> ssh works on the USB-equivalent link with the generated password; the Wi-Fi bind is refused until
# turned on, then works; a new password invalidates the old one; the host key survives a reboot.
# The VM has no USB gadget and no Wi-Fi radio here, so the test makes two dummy interfaces with the gadget's address (usb0, 169.254.170.2)
# and a LAN address (wlan0, 192.168.77.2) and logs in from inside the guest over them. profiles/qemu-vm.json "dev" names both.
cd "$(dirname "$0")/.." && source tests/lib.sh; FAILED=0
vm_up; sleep 8; confirm_off
USB=169.254.170.2; WIFI=192.168.77.2
gx -t 30 "ip link show usb0 >/dev/null 2>&1 || { ip link add usb0 type dummy; ip addr add $USB/16 dev usb0; ip link set usb0 up; }
          ip link show wlan0 >/dev/null 2>&1 || { ip link add wlan0 type dummy; ip addr add $WIFI/24 dev wlan0; ip link set wlan0 up; }" >/dev/null
sshc() { gx -t 40 "/opt/eternalos/tests/dev-ssh.sh $1 '$2' $3" | tr -d '\r'; }
field() { jq_ "d['result']$1"; }
waitbind() { for _ in $(seq 20); do bridge '{"id":9,"cmd":"dev.status"}' | grep -q "\"$1\": {[^}]*\"listening\": $2" && return 0; sleep 1; done; return 1; }

echo "== defaults"
S=$(bridge '{"id":1,"cmd":"settings.all"}')
check "SSH over USB defaults on, SSH over Wi-Fi off" '[ "$(echo "$S" | jq_ "(d[\"result\"][\"values\"][\"dev.ssh.usb\"], d[\"result\"][\"values\"][\"dev.ssh.wifi\"])")" = "(True, False)" ]'
check "dropbear is listening on the USB address" 'waitbind usb true'
PW=$(bridge '{"id":2,"cmd":"dev.password"}' | field '["password"]')
check "a random 12-character password was generated on first boot" '[ ${#PW} = 12 ]'
FP=$(bridge '{"id":3,"cmd":"dev.status"}' | field '["fingerprint"]')
check "host key fingerprint is reported" 'echo "$FP" | grep -q "^SHA256:"'
check "no password in dev.status or settings" '! bridge "{\"id\":4,\"cmd\":\"dev.status\"}" | grep -q "$PW" && ! echo "$S" | grep -q "$PW"'

echo "== USB link"
O=$(sshc $USB "$PW" 'echo ssh-ok')
check "ssh over the USB-equivalent link works with the generated password" 'echo "$O" | grep -q "^ssh-ok" && echo "$O" | grep -q "rc=0"'
check "the host key the server offered is the one dev.status reports" 'echo "$O" | grep -q "$FP"'
O=$(sshc $USB "wrong-password-1" 'echo ssh-ok')
check "a wrong password is refused" '! echo "$O" | grep -q "^ssh-ok"'

echo "== Wi-Fi bind"
O=$(sshc $WIFI "$PW" 'echo ssh-ok')
check "Wi-Fi address refused while SSH over Wi-Fi is off" '! echo "$O" | grep -q "^ssh-ok" && ! echo "$O" | grep -q "rc=0"'
bridge '{"id":5,"cmd":"settings.set","key":"dev.ssh.wifi","value":true}' >/dev/null; waitbind wifi true || echo "note: wifi listener not up"
O=$(sshc $WIFI "$PW" 'echo ssh-ok')
check "Wi-Fi address works once SSH over Wi-Fi is on" 'echo "$O" | grep -q "^ssh-ok" && echo "$O" | grep -q "rc=0"'
bridge '{"id":6,"cmd":"settings.set","key":"dev.ssh.wifi","value":false}' >/dev/null; waitbind wifi false
O=$(sshc $WIFI "$PW" 'echo ssh-ok')
check "and is refused again when turned back off" '! echo "$O" | grep -q "^ssh-ok"'

echo "== rotate"
NEW=$(bridge '{"id":7,"cmd":"dev.password.new"}' | field '["password"]')
check "a new password differs from the old one" '[ ${#NEW} = 12 ] && [ "$NEW" != "$PW" ]'
O=$(sshc $USB "$PW" 'echo ssh-ok'); check "the old password no longer works" '! echo "$O" | grep -q "^ssh-ok"'
O=$(sshc $USB "$NEW" 'echo ssh-ok'); check "the new password works" 'echo "$O" | grep -q "^ssh-ok"'

echo "== reboot"
B0=$(gx 'cat /proc/sys/kernel/random/boot_id' | tail -1 | tr -d '\r')
bridge '{"id":8,"cmd":"power.reboot"}' >/dev/null
B1=$B0; for _ in $(seq 40); do sleep 3; B1=$(gx -t 5 'cat /proc/sys/kernel/random/boot_id' 2>/dev/null | tail -1 | tr -d '\r'); [ -n "$B1" ] && [ "$B1" != "$B0" ] && break; done
check "guest rebooted" '[ -n "$B1" ] && [ "$B1" != "$B0" ]'
sleep 10
gx -t 30 "ip link show usb0 >/dev/null 2>&1 || { ip link add usb0 type dummy; ip addr add $USB/16 dev usb0; ip link set usb0 up; }" >/dev/null
waitbind usb true
FP2=$(bridge '{"id":10,"cmd":"dev.status"}' | field '["fingerprint"]')
check "host key fingerprint is the same after the reboot" '[ -n "$FP2" ] && [ "$FP2" = "$FP" ]'
for _ in 1 2 3 4 5 6; do gx -t 30 "ip link show usb0 >/dev/null 2>&1 || { ip link add usb0 type dummy; ip addr add $USB/16 dev usb0; ip link set usb0 up; }" >/dev/null 2>&1; O=$(sshc $USB "$NEW" 'echo ssh-ok'); echo "$O" | grep -q "^ssh-ok" && break; sleep 5; done  # the first gx after a reboot can time out on a loaded host, so the dummy link is (re)made inside the retry
check "the (rotated) password and the server's key both survive the reboot" 'echo "$O" | grep -q "^ssh-ok" && echo "$O" | grep -q "$FP"'
vm_down
[ $FAILED = 0 ] && echo "ssh: ALL PASS" || { echo "ssh: FAILURES"; exit 1; }
