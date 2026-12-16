# RetroArch + libretro cores cross-compile environment: x86_64 Debian trixie host toolchain, arm64 (aarch64) libraries from the same release as the
# guest rootfs (host/mac/Dockerfile.azahar, melonds/Dockerfile), so what the binaries link is what the image installs. No qemu: everything runs native
# x86_64 and emits aarch64. Source is bind-mounted; see retroarch/build.sh.
FROM debian:trixie-slim
ENV DEBIAN_FRONTEND=noninteractive
RUN dpkg --add-architecture arm64 && apt-get update && apt-get install -y --no-install-recommends \
    build-essential gcc-aarch64-linux-gnu g++-aarch64-linux-gnu binutils-aarch64-linux-gnu cmake ninja-build ccache git pkg-config ca-certificates \
    patch file python3 libwayland-bin wayland-protocols \
    libasound2-dev:arm64 libpulse-dev:arm64 libwayland-dev:arm64 libegl-dev:arm64 libgles-dev:arm64 libgl-dev:arm64 \
    libxkbcommon-dev:arm64 libdrm-dev:arm64 libgbm-dev:arm64 zlib1g-dev:arm64 libsdl2-dev:arm64 libudev-dev:arm64 libfreetype-dev:arm64 \
    libusb-1.0-0-dev:arm64 libpng-dev:arm64 \
  && apt-get clean && find /var/lib/apt/lists -mindepth 1 -delete
