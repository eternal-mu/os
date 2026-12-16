#!/bin/bash
# In the guest: one SSH login with dropbear's client. usage: dev-ssh.sh <address> <password> [command]
# prints the remote output (or the client's error) and "rc=N". Password goes in through DROPBEAR_PASSWORD. One -y (accept unknown host keys) makes dbclient print the server's fingerprint, which
# the test compares with dev.status; -y -y prints nothing. A fresh HOME per call keeps known_hosts empty so the fingerprint is printed every time.
A=$1; P=$2; shift 2
H=$(mktemp -d); out=$(HOME="$H" DROPBEAR_PASSWORD="$P" timeout 20 dbclient -y -p 22 "root@$A" "${*:-echo ssh-ok}" 2>&1 </dev/null); rc=$?; find "$H" -mindepth 1 -delete; rmdir "$H"
printf '%s\nrc=%s\n' "$out" "$rc"
