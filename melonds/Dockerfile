# melonDS build environment for the arm64 guest: Debian trixie, same release as the guest rootfs (host/mac/Dockerfile.azahar), so the
# Qt/SDL libs it links are the ones apt installs in the guest. Source is bind-mounted; see melonds/build.sh.
FROM debian:trixie-slim
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential clang lld cmake ninja-build ccache git pkg-config ca-certificates patch file extra-cmake-modules \
    qt6-base-dev qt6-base-private-dev qt6-multimedia-dev qt6-svg-dev qt6-wayland qt6-wayland-dev libqt6opengl6-dev \
    libsdl2-dev libarchive-dev libzstd-dev libfaad-dev libenet-dev libcurl4-openssl-dev libpcap0.8-dev libglib2.0-dev \
    libgl-dev libegl-dev libx11-dev libwayland-dev libxkbcommon-dev libasound2-dev libpulse-dev \
  && apt-get clean && find /var/lib/apt/lists -mindepth 1 -delete
