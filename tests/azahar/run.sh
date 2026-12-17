#!/bin/bash
# Host-built unit tests for the pure ds-os Azahar headers (no Azahar needed): cfg_live_test (the live 3DS CFG answer), states_cheats_test (state slot paths, safe delete, cheat files, RA gate), hbldr_test (hb:ldr paths and chain state), eternalos_test (autores, layout_fit, mini_json) and
# localplay_room_test (local play: room nicknames, addresses, the checked room commands), net_poll_test (NetBridge's polling schedule), overlay_test (quick overlay: JSON reader, chord matcher, row model, style; reads overlay_rows.json = sysbridge's `overlay.rows`).
set -euo pipefail
H=$(cd "$(dirname "$0")/../.." && pwd); T=$(mktemp -d); D=$H/azahar/overlay/src
trap 'find "${T:?}" -mindepth 1 -delete; rmdir "${T:?}"' EXIT
${CXX:-c++} -std=c++20 -Wall -Wextra -I"$D/core/eternalos" "$H/tests/azahar/eternalos_test.cpp" -o "$T/t"
${CXX:-c++} -std=c++20 -Wall -Wextra -I"$D" "$H/tests/azahar/states_cheats_test.cpp" -o "$T/s"
"$T/s"
"$T/t"
${CXX:-c++} -std=c++20 -Wall -Wextra -I"$D" -I"$D/core/eternalos" "$H/tests/azahar/overlay_test.cpp" -o "$T/o"
"$T/o" "$H/tests/azahar/overlay_rows.json"
${CXX:-c++} -std=c++20 -Wall -Wextra -I"$D/core/hle/service/hbldr" "$H/tests/azahar/hbldr_test.cpp" -o "$T/h"
${CXX:-c++} -std=c++20 -Wall -Wextra -I"$D/core/eternalos" "$H/tests/azahar/localplay_room_test.cpp" -o "$T/l"
"$T/l"
"$T/h"
${CXX:-c++} -std=c++20 -Wall -Wextra -I"$D/core/eternalos" "$H/tests/azahar/net_poll_test.cpp" -o "$T/n"
${CXX:-c++} -std=c++20 -Wall -Wextra -I"$D/core/hle/service/eternalos" "$H/tests/azahar/eternalos_sb_policy_test.cpp" -o "$T/p"
${CXX:-c++} -std=c++20 -Wall -Wextra -I"$D/core/eternalos" "$H/tests/azahar/sb_guest_test.cpp" -o "$T/g"
${CXX:-c++} -std=c++20 -Wall -Wextra -I"$D/core/eternalos" "$H/tests/azahar/cfg_live_test.cpp" -o "$T/c"
"$T/c"
"$T/g"
"$T/p"
"$T/n"

# Mali image-size-query patch (azahar/patches/0009): Azahar's own fragment shader generators, built on the host against an Azahar tree that carries the patch
# (AZAHAR_SRC, default $ETERNALOS_WORK/azahar-src, with its externals checked out): Mali mode has no image size query (GLSL and SPIR-V), normal mode is
# byte-identical to the unpatched pin (git HEAD of that tree). Skipped, not failed, when there is no such tree. glslangValidator/spirv-val run on the output when installed.
AZ=${AZAHAR_SRC:-${ETERNALOS_WORK:-$HOME/eternalos/work}/azahar-src}; G=src/video_core/shader/generator; X=$AZ/externals
if [ -f "$AZ/$G/image_size_constants.h" ] && [ -d "$X/sirit/sirit/src" ] && [ -f "$X/xxHash/xxhash.h" ]; then
  T2=$(mktemp -d); trap 'find "${T:?}" "${T2:?}" -mindepth 1 -delete; rmdir "${T:?}" "${T2:?}"' EXIT
  SIR=$X/sirit/sirit
  build_iq() { # build_iq <src dir> <out> [extra flags]
    local S=$1/src o=$2; shift 2
    ${CXX:-c++} -std=c++20 -O0 -w -DFMT_HEADER_ONLY -DXXH_INLINE_ALL "$@" -I"$S" -I"$X/boost" -I"$X/fmt/include" -I"$SIR/include" -I"$SIR/src" \
      -I"$X/spirv-headers/include" -I"$X/xxHash" "$H/tests/azahar/image_query_test.cpp" "$S/video_core/shader/generator/glsl_fs_shader_gen.cpp" \
      "$S/video_core/shader/generator/spv_fs_shader_gen.cpp" "$S/video_core/shader/generator/pica_fs_config.cpp" "$SIR/src/sirit.cpp" "$SIR/src/stream.cpp" \
      "$SIR"/src/instructions/*.cpp -o "$o"
  }
  build_iq "$AZ" "$T2/iq"
  mkdir -p "$T2/out"; "$T2/iq"; "$T2/iq" --out "$T2/out" >/dev/null; "$T2/iq" --dump > "$T2/patched.txt"
  if git -C "$AZ" rev-parse --verify -q HEAD >/dev/null; then
    mkdir -p "$T2/pristine"; git -C "$AZ" archive HEAD src | tar -x -C "$T2/pristine"
    build_iq "$T2/pristine" "$T2/iq0" -DPRISTINE; "$T2/iq0" --dump > "$T2/pristine.txt"
    diff -u "$T2/pristine.txt" "$T2/patched.txt" && echo "image_query_test: normal-mode shaders identical to the unpatched pin ($(wc -l < "$T2/pristine.txt") shaders)"
  fi
  if command -v spirv-val >/dev/null; then for f in "$T2"/out/*.spv; do spirv-val --target-env vulkan1.1 "$f"; done; echo "image_query_test: spirv-val ok"; fi
else
  echo "image_query_test: skipped (no patched Azahar tree with externals at AZAHAR_SRC=$AZ)"
fi
