# Bounded waits and skip summaries shared by the tests/*-vm.sh suites (sourced, not run).
# Unit tests: tests/unit/test_vm_wait.py (they fake the probes and set VM_SLEEP=true).

# vm_poll TIMEOUT_S INTERVAL_S CMD...  -> 0 when CMD succeeds within TIMEOUT_S, 1 when the time is up
vm_poll() {
  local _t=$1 _i=$2 _n _k; shift 2; _n=$(( (_t + _i - 1) / _i ))
  for ((_k = 0; _k < _n; _k++)); do "$@" && return 0; ${VM_SLEEP:-sleep} "$_i"; done
  return 1
}

# vm_wait_home TIMEOUT_S  -> waits for HOME (probe: vm_home_up). 0 up; 3 not up and the 3DS system files are
# missing (SKIP, nothing to test); 1 not up although the files are there (FAIL). Prints the reason on 3 and 1.
vm_wait_home() {
  if vm_poll "${1:-120}" "${VM_POLL_INTERVAL:-3}" vm_home_up; then return 0; fi
  if vm_home_files; then echo "FAIL: HOME did not start within ${1:-120} s although the 3DS system files are present"; return 1; fi
  echo "SKIP: HOME needs the 3DS system files (none in the data partition; see image/build-data.sh)"; return 3
}

# vm_wait_home_drawn TIMEOUT_S  -> 0 once HOME has drawn (probe: vm_home_drawn), 1 when the time is up. A fixed sleep after boot is a guess: a slow host
# (Mac, llvmpipe, a busy machine) needs 80 s, a fast one 45.
vm_wait_home_drawn() { vm_poll "${1:-180}" "${VM_POLL_INTERVAL:-3}" vm_home_drawn; }

# vm_systems_summary NAME RAN SKIPPED  -> 0 and prints a SKIP line when no system ran (all skipped); 1 otherwise
vm_all_skipped() {
  [ "$2" = 0 ] || return 1
  echo "$1: SKIP (all $3 systems skipped: nothing in the image to test)"; return 0
}

# Default probes for the suites (gx = tools/gx.py wrapper defined by the suite); tests override them.
vm_home_up() { [ "$(gx 'pgrep -u kiosk -x azahar | head -1' | tr -d '\r\n')" != "" ]; }
# Azahar's own "HOME is ready" log line: what the mode transition and the boot splash wait for too (modes/common/runtime.py first_frame)
vm_home_drawn() { gx "grep -qa 'Service.NDM.*ResumeDaemons' /home/kiosk/.local/share/azahar-emu/log/azahar_log.txt && echo drawn" 2>/dev/null | grep -q drawn; }
# HOME's own title (00040030) is in the data partition only when the user's 3DS system files were put there
vm_home_files() { [ "$(gx 'ls -d /home/kiosk/.local/share/azahar-emu/sdmc/Nintendo*/*/*/title/00040030 /home/kiosk/.local/share/azahar-emu/nand/*/title/00040030 2>/dev/null | wc -l' | tail -1 | tr -d '\r\n ')" != 0 ]; }

# vm_home_or_exit NAME [TIMEOUT_S]  -> returns when HOME is up; otherwise prints the NAME summary and exits 0 (SKIP) or 1 (FAIL)
vm_home_or_exit() {
  vm_wait_home "${2:-120}"; case $? in 0) return 0;; 3) echo "$1: SKIP"; exit 0;; *) echo "$1: FAILURES"; exit 1;; esac
}
