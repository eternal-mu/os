# DS and DSi settings applets (BlocksDS). Not run directly: build.sh stages the sources and runs this in the pinned image.
#   make VARIANT=ds|dsi [SELFTEST=1]
BLOCKSDS ?= /opt/wonderful/thirdparty/blocksds/core
VARIANT ?= ds
NAME := eternalos-settings-$(VARIANT)
GAME_TITLE := EternalOS Settings
GAME_SUBTITLE := $(VARIANT)
GAME_ICON := icon.gif
SOURCEDIRS := source
INCLUDEDIRS := source
DEFINES :=
ifeq ($(VARIANT),dsi)
DEFINES += -DDSI_LOOK
# DSi-only unit code (TWL header): the DSi-mode build. The -selftest builds keep the default (runs on a DS console too), so the VM test can use FreeBIOS.
ifneq ($(SELFTEST),1)
NDSTOOL_ARGS := -uc 3
endif
endif
ifeq ($(SELFTEST),1)
DEFINES += -DSELFTEST
NAME := $(NAME)-selftest
endif
include $(BLOCKSDS)/sys/default_makefiles/rom_arm9/Makefile
