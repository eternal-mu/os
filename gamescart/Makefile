# EternalOS Games cart (BlocksDS). Not run directly: build.sh stages the sources and runs this in the pinned image.
#   make VARIANT=ds|dsi
# DS: direct-booted as DS mode's one cart (eternalos-mode ds), lists the DS games. DSi: the DSi Menu's "All games" tile, lists DS and DSi games.
BLOCKSDS ?= /opt/wonderful/thirdparty/blocksds/core
VARIANT ?= ds
NAME := eternalos-games-$(VARIANT)
GAME_TITLE := EternalOS Games
# Banner lines on the DS/DSi home: name, what it does, and no author line (BlocksDS would print its own URL there). tests/unit/test_applet_banners.py pins them.
GAME_SUBTITLE := Your DS games
GAME_AUTHOR :=
GAME_ICON := icon.gif
SOURCEDIRS := source
INCLUDEDIRS := source
DEFINES :=
ifeq ($(VARIANT),dsi)
DEFINES += -DDSI_LOOK
GAME_SUBTITLE := Your DS and DSi games
# DSi-only unit code (TWL header), game code and title id: settings-app/titles.conf (dsi_games_cart).
NDSTOOL_ARGS := -uc 3 -g DUGC 00
endif
include $(BLOCKSDS)/sys/default_makefiles/rom_arm9/Makefile
