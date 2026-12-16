FROM debian:trixie-slim
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc libc6-dev pkg-config libdrm-dev libwlroots-0.18-dev libwayland-dev libwayland-bin wayland-protocols python3-pil \
    && apt-get clean && find /var/lib/apt/lists -mindepth 1 -delete
