#!/bin/bash
# Build the first-boot client in Azahar's build environment (Debian trixie, the Qt that Azahar's AppImage bundles), so it runs against
# /opt/azahar/usr/lib in the image. Output: $R/firstboot-build/eternalos-firstboot (stripped copy: eternalos-firstboot.stripped).
#   firstboot/build.sh            build client + run the two headless tests (model, pad map)
#   firstboot/build.sh --test     only the tests, on the host compiler (no container)
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd); R=${R:-/mnt/build/eternalos}; B=$R/firstboot-build
if [ "${1:-}" = --test ]; then
  g++ -std=c++17 -Wall -Wextra -I"$HERE/src" "$HERE/test/model_test.cpp" -o /tmp/fb-model-test && /tmp/fb-model-test
  g++ -std=c++17 -Wall -Wextra -I"$HERE/src" "$HERE/test/pad_test.cpp" -o /tmp/fb-pad-test && /tmp/fb-pad-test; exit
fi
python3 "$HERE/../tools/gen-firstboot-icons.py" --check || { echo "firstboot/src/icons.h is stale: run tools/gen-firstboot-icons.py"; exit 1; }
mkdir -p "$B"
# The environment has Qt 6.8 (the image's version) but no Qt6Svg headers: install them in the throwaway container, build as root, hand the files back.
docker run --rm -e HOME=/tmp -v "$HERE/..:/src:ro" -v "$B:/build" -w /build opensauce04/azahar-build-environment:latest \
  bash -c 'apt-get update -qq >/dev/null && apt-get install -y -qq --no-install-recommends libqt6svg6-dev >/dev/null &&
    cmake -S /src/firstboot -B /build -G Ninja -DCMAKE_BUILD_TYPE=Release >/dev/null && ninja -j"$1" && ./firstboot-model-test && ./firstboot-pad-test &&
    strip -s -o eternalos-firstboot.stripped eternalos-firstboot; rc=$?; chown -R "$2" /build; exit $rc' _ "${1:-4}" "$(id -u):$(id -g)"
ls -la "$B/eternalos-firstboot.stripped"
