# DSperate cross-build environment: Debian trixie (the guest rootfs' release) on the x86 builder, aarch64 GCC, the arm64 dev packages of what the SDL frontend links.
# Same recipe as the spike in docs/performance.md 8.1. Source is bind-mounted.
FROM debian:trixie-slim
ENV DEBIAN_FRONTEND=noninteractive
RUN dpkg --add-architecture arm64 && apt-get update && apt-get install -y --no-install-recommends \
    build-essential cmake ninja-build pkg-config ca-certificates git python3 g++-aarch64-linux-gnu \
    libsdl2-dev:arm64 libwayland-dev:arm64 libasound2-dev:arm64 libgbm-dev:arm64 libdrm-dev:arm64 libvulkan-dev:arm64 libegl-dev:arm64 libgles-dev:arm64 \
  && apt-get clean && find /var/lib/apt/lists -mindepth 1 -delete
