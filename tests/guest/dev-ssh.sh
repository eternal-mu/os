#!/bin/bash
# In the guest: one SSH login with dropbear's client. usage: dev-ssh.sh <address> <password> [command]
# prints the remote output (or the client's error) and "rc=N". Password goes in through DROPBEAR_PASSWORD, host key is not pinned (-y -y).
A=$1; P=$2; shift 2
out=$(DROPBEAR_PASSWORD="$P" timeout 20 dbclient -y -y -p 22 "root@$A" "${*:-echo ssh-ok}" 2>&1 </dev/null); rc=$?
printf '%s\nrc=%s\n' "$out" "$rc"
