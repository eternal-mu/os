# source this (or let the host/mac scripts do it). One place for the Mac's path settings.
#   ETERNALOS_WORK     everything the build produces: image, VM sockets, screenshots, Azahar source/binary, caches (default ~/eternalos/work)
#   ETERNALOS_PRIVATE  the user's own 3DS system files + game, Linux layout (fixes/ america/*.cia game/game.3ds). Read-only input, never copied
#                 anywhere but into the local image. Must sit under a colima mount (build.sh mounts it when it starts colima).
export ETERNALOS_WORK=${ETERNALOS_WORK:-$HOME/eternalos/work}
export ETERNALOS_PRIVATE=${ETERNALOS_PRIVATE:-$HOME/eternalos/private-src/mnt/build/eternalos/private}
export R=${R:-$ETERNALOS_WORK}                      # run.sh, tools/*.py, tests/lib.sh all key off $R (image at $R/out/eternalos.img)
export PATH="$(brew --prefix 2>/dev/null || echo /opt/homebrew)/bin:$PATH"
