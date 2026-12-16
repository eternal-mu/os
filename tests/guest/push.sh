#!/bin/bash
# push.sh <local file> <guest path>: copy one small file into the running VM over the serial shell (tty lines are limited, so in 2 KB chunks).
# Dev aid for iterating on modes/ without rebuilding the data disk. Needs R and tools/gx.py.
f=$1; dst=$2; T=$(cd "$(dirname "$0")/../../tools" && pwd)
b=$(base64 < "$f" | tr -d '\n'); python3 $T/gx.py ": > $dst.b64" >/dev/null
while [ -n "$b" ]; do c=${b:0:2000}; b=${b:2000}; python3 $T/gx.py "printf %s $c >> $dst.b64" >/dev/null; done
python3 $T/gx.py "base64 -d $dst.b64 > $dst; rm -f $dst.b64; chmod --reference=$dst $dst 2>/dev/null; echo pushed $dst"
