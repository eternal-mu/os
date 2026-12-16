# EternalOS Games cart (BlocksDS). Not run directly: build.sh stages the sources and runs this in the pinned image.
#   make VARIANT=ds|dsi
# DS: direct-booted as DS mode's one cart (eternalos-mode ds), lists the DS games. DSi: the DSi Menu's "All games" tile, lists DS and DSi games.
BLOCKSDS ?= /opt/wonderful/thirdparty/blocksds/core
VARIANT ?= ds
NAME := eternalos-games-$(VARIANT)
GAME_TITLE := EternalOS Games
GAME_SUBTITLE := $(VARIANT)
GAME_ICON := icon.bmp
SOURCEDIRS := source
INCLUDEDIRS := source
DEFINES :=
ifeq ($(VARIANT),dsi)
DEFINES += -DDSI_LOOK
# DSi-only unit code (TWL header), game code and title id: settings-app/titles.conf (dsi_games_cart).
NDSTOOL_ARGS := -uc 3 -g DUGC 00
endif
include $(BLOCKSDS)/sys/default_makefiles/rom_arm9/Makefile
