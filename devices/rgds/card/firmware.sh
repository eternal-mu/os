#!/bin/bash
# Step 6: the RG DS needs only Realtek Wi-Fi/BT firmware (rk817 audio has none). From the pinned linux-firmware commit, unmodified,
# with the Realtek licence and WHENCE next to them. rtl_bt/rtl8821cs_config.bin is, per WHENCE, a link to rtl8761b_config.bin: shipped as a copy.
. "$(dirname "$0")/lib.sh"
R=$BUILD/fw-out; clean_dir "$R"; F=$R/usr/lib/firmware; L=$R/usr/share/licenses/linux-firmware-realtek
mkdir -p "$F/rtw88" "$F/rtl_bt" "$L"
cp "$(cached fw-rtw8821c)" "$F/rtw88/rtw8821c_fw.bin"; cp "$(cached fw-bt8821cs)" "$F/rtl_bt/rtl8821cs_fw.bin"; cp "$(cached fw-bt-config)" "$F/rtl_bt/rtl8821cs_config.bin"
cp "$(cached fw-licence)" "$L/LICENCE.rtlwifi-firmware.txt"; cp "$(cached fw-whence)" "$L/WHENCE"
(cd "$R/usr/lib/firmware" && find . -type f | sed 's|^\./||' | sort) > "$R/firmware.lst"
for f in $(cat "$R/firmware.lst"); do [ -s "$F/$f" ] || die "empty $f"; done
grep -q 'Realtek' "$L/LICENCE.rtlwifi-firmware.txt" || die "not the Realtek licence"
log "$(wc -l < "$R/firmware.lst") firmware files + licence"; cat "$R/firmware.lst"
