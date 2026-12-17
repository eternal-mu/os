#!/bin/bash
# Only in the throwaway image builder. Both inputs are read-only bind mounts.
set -euo pipefail
dest=/work/tree/system/dsi
mkdir "$dest" /work/tmp/sanitize
cd /work/tmp/sanitize
sha256sum /dsi/nand.bin > original
cp /dsi/{bios7i.bin,bios9i.bin,nand.bin} "$dest/"
chmod u+w "$dest/nand.bin"

# melonDS's FAT adapter hardcodes the system partition. Allow selecting the
# photo partition in this build only. Never modify the shared source tree.
test "$(grep -c 'baseaddr = 0x10EE00;' /melon/DSi_NAND.cpp)" = 2
sed 's/u64 baseaddr = 0x10EE00;/extern u64 showcaseBase; u64 baseaddr = showcaseBase;/' /melon/DSi_NAND.cpp > NAND.cpp
opts=(-I/melon -I/melon/fatfs -ffunction-sections -fdata-sections)
gcc "${opts[@]}" -c /melon/{sha1/sha1,tiny-AES-c/aes,fatfs/ff,fatfs/ffunicode}.c
g++ "${opts[@]}" -std=c++20 -Wl,--gc-sections -o sanitize /src/tools/showcase-dsi.cpp \
    NAND.cpp /melon/{FATIO,DSi_AES}.cpp ./*.o
./sanitize
sha256sum --check --status original
