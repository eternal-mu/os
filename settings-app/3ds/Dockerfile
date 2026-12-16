# Build environment for the 3DS settings app: devkitARM + libctru + citro2d (from devkitpro/devkitarm), plus makerom (CIA) and
# bannertool, built from source (both MIT-licensed, not packaged by devkitPro). Used by settings-app/3ds/build.sh.
FROM devkitpro/devkitarm
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates make g++ gcc libc6-dev cmake \
 && git clone --depth 1 https://github.com/3DSGuy/Project_CTR /tmp/ctr \
 && (make -C /tmp/ctr/makerom deps -j4 >/dev/null 2>&1 || true) \
 && make -C /tmp/ctr/makerom -j4 >/dev/null \
 && install -m755 /tmp/ctr/makerom/bin/makerom /usr/local/bin/makerom \
 && git clone --depth 1 --recurse-submodules https://github.com/carstene1ns/3ds-bannertool /tmp/bt \
 && (cd /tmp/bt && cmake -S . -B build >/dev/null && cmake --build build -j4 >/dev/null && install -m755 build/bannertool /usr/local/bin/bannertool || true) \
 && apt-get clean && find /tmp -mindepth 1 -delete
