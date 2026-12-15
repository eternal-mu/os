#!/bin/bash
# Cold-boot time to the first HOME frame, interleaved so host load hits every variant alike: the baseline image single-screen,
# this image single-screen (cage fallback) and this image two-screen. Prints per-run seconds (wall, guest uptime) and the medians.
#   R=<build root> BASE=<baseline image> [IMG=<image>] [OUT=<file>] tools/boottime-compare.sh [N=5]
set -uo pipefail
R=${R:-/mnt/build/eternalos}; HERE=$(cd "$(dirname "$(readlink -f "$0")")" && pwd); N=${1:-5}; NEW=${IMG:-$R/out/eternalos.img}
: "${BASE:?baseline image}"
one() { # image, extra run.sh flag -> "<wall s> <guest uptime s>"
  IMG=$1 $HERE/../run.sh --headless --keep ${2:-} | sed -n 's/^power-on to first HOME frame: \([0-9.]*\)s (guest uptime \([0-9.]*\)s.*/\1 \2/p'
  local pid; pid=$(cat $R/qemu.pid); kill $pid; for _ in $(seq 1 100); do [ -d /proc/$pid ] || break; sleep 0.2; done
}
for i in $(seq 1 $N); do
  echo "base-single $(one $BASE)"; echo "new-single $(one $NEW)"; echo "new-two $(one $NEW --two-screens)"
done | tee ${OUT:-/dev/null} | awk '
  function med(s,  a,n,i,j,x) { n=split(s,a," "); for(i=1;i<=n;i++)for(j=i+1;j<=n;j++)if(a[j]+0<a[i]+0){x=a[i];a[i]=a[j];a[j]=x} return a[int((n+1)/2)] }
  { t[$1]=t[$1]" "$2; u[$1]=u[$1]" "$3; print }
  END { for (k in t) print "median", k, "wall(s)", med(t[k]), "guest-uptime(s)", med(u[k]) }'
