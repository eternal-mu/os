# Runtime for the PSP home's deep-sleep proof: the build image's runtime packages (ppsspp/build.sh output runtime-packages.txt) + software Vulkan + a headless sway.
FROM debian:trixie-slim
ARG PKGS
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends $PKGS mesa-vulkan-drivers libgl1-mesa-dri sway grim python3 procps ca-certificates \
  && apt-get clean && find /var/lib/apt/lists -mindepth 1 -delete
