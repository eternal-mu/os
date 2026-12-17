# PPSSPP build environment: Debian trixie, same release as the guest rootfs (melonds/Dockerfile), so the SDL/Vulkan libs it links are the ones apt
# installs in the guest. Native build on each arch (arm64 on the arm64 builder, amd64 on x86): PPSSPP ships its own ffmpeg for both. Source is bind-mounted.
FROM debian:trixie-slim
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential cmake ninja-build ccache git pkg-config ca-certificates patch file python3 \
    libsdl3-dev libsdl3-ttf-dev libfribidi-dev libgl-dev libegl-dev libgles-dev libvulkan-dev libglu1-mesa-dev libx11-dev libwayland-dev libxkbcommon-dev \
    libasound2-dev libpulse-dev libdrm-dev libzstd-dev zlib1g-dev libpng-dev libcurl4-openssl-dev libfontconfig-dev \
  && apt-get clean && find /var/lib/apt/lists -mindepth 1 -delete
