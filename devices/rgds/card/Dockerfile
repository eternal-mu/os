# Builder for the RG DS card image (docs/rgds-card-boot.md section 4). Debian 13, pinned by digest.
# Native on arm64 hosts (Apple silicon via colima); on x86 hosts the scripts use the aarch64 cross compiler.
FROM debian:13@sha256:3cda3ca472ce45507a5109c6a3907093e24d9ae67d55954c9a07a45665dafba2
ENV DEBIAN_FRONTEND=noninteractive LANG=C.UTF-8
RUN dpkg --add-architecture arm64 && apt-get update && apt-get install -y --no-install-recommends \
      build-essential gcc-aarch64-linux-gnu g++-aarch64-linux-gnu libwayland-dev:arm64 libdrm-dev:arm64 bc bison flex swig libssl-dev libgnutls28-dev libelf-dev libncurses-dev \
      python3 python3-dev python3-setuptools python3-pyelftools python3-cryptography device-tree-compiler \
      cpio rsync kmod git curl ca-certificates xz-utils zstd patch file \
      u-boot-tools squashfs-tools dosfstools exfatprogs mtools e2fsprogs fdisk gdisk busybox-static binutils \
      meson ninja-build pkg-config patchelf unzip libdrm-dev libwayland-dev \
      cmake wayland-protocols \
 && find /var/lib/apt/lists -mindepth 1 -delete
WORKDIR /work
