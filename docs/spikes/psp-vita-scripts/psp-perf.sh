#!/bin/bash
# XMB perf on the Deck: FPS counter in the screenshot + CPU% of the emulator process, sampled in a gamescope headless nest
cd ~/private/psp-spike
timeout 90 gamescope --backend headless -W 960 -H 544 -w 960 -h 544 -- bash -c '
 ( sleep 12; for i in 1 2 3 4 5 6; do ps -eo pcpu,rss,comm --sort=-pcpu | grep -m1 PPSSPPSDL; sleep 3; done ) > /tmp/perf-cpu.txt &
 exec flatpak --user run --filesystem=$HOME/private --command=/app/bin/PPSSPPSDL org.ppsspp.PPSSPP --vsh --nand=$HOME/private/psp-spike/nand --appendconfig=$HOME/private/psp-spike/fps.ini --screenshot-save=$HOME/private/psp-spike-shots/perf1.png --screenshot-delay=30' > perf.log 2>&1
