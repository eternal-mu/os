# Azahar's own build environment plus what our patches need: Qt6Svg headers (patch 0004, the overlay).
# build.sh builds this on demand (docker layer cache makes it a no-op afterwards); override with IMGNAME.
FROM opensauce04/azahar-build-environment:latest
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends libqt6svg6-dev && find /var/lib/apt/lists -mindepth 1 -delete
