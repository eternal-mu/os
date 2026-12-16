FROM debian:trixie-slim
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
    systemd systemd-sysv dbus udev kmod linux-image-amd64 initramfs-tools \
    grub-efi-amd64-bin grub2-common \
    cage sway swaybg jq xwayland seatd libseat1 \
    libgl1 libegl1 libgbm1 libgles2 libglx-mesa0 libgl1-mesa-dri libegl-mesa0 mesa-vulkan-drivers libvulkan1 \
    libxkbcommon0 libxkbcommon-x11-0 libxcb-cursor0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 libxcb-render-util0 libxcb-xinerama0 libxcb-xkb1 libxcb-shape0 libxcb-randr0 libxcb-xfixes0 libxcb-shm0 libxcb-sync1 \
    libwayland-client0 libwayland-egl1 libwayland-cursor0 libfontconfig1 libfreetype6 libdbus-1-3 libglib2.0-0t64 libxi6 libasound2t64 libpulse0 libudev1 libusb-1.0-0 libsdl2-2.0-0 \
    libfribidi0 libharfbuzz0b libjack-jackd2-0 libopengl0 libxcb-xinput0 libxcb-util1 libxcb-glx0 libxcb-present0 libxcb-dri3-0 libx11-xcb1 libpam-systemd dbus-user-session login passwd util-linux kbd grim e2fsprogs fonts-dejavu-core xvfb xauth ca-certificates procps iproute2 \
  && apt-get clean && find /var/lib/apt/lists -mindepth 1 -delete
