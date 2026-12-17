#!/bin/bash
# for each preinstalled system app: copy vs0/app/<id> into ux0/app, boot it 12 s in Vita3K SDL frontend, summarise the log
cd ~/private/vita-spike; U=xdg/Vita3K/Vita3K; out=sysapps.txt; : > $out
for d in $U/vs0/app/NPXS*; do id=$(basename $d)
  [ -d $U/ux0/app/$id ] || cp -r $d $U/ux0/app/$id
  timeout 40 gamescope --backend headless -W 960 -H 544 -w 960 -h 544 -- bash -c './v3k.sh --frontend sdl -r '$id' & p=$!; sleep 12; kill $p' > sa_$id.log 2>&1
  t=$(grep -m1 'Title:' sa_$id.log | sed 's/.*Title: //'); st=$(grep -c 'Game started' sa_$id.log)
  paf=$(grep -c 'PAF PRX Loader\|libpaf' sa_$id.log); err=$(grep -m1 -E '\|[EC]\|' sa_$id.log | grep -v 'time.xml' | cut -c1-120)
  echo "$id|$t|started=$st|paf=$paf|$err" >> $out
done
