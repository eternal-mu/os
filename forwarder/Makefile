# EternalOS forwarder template (3DS). Build inside the eternalos-3ds-sdk container: forwarder/build.sh (devkitARM + libctru + makerom + bannertool).
# Output: out/forwarder.cxi = ONE decrypted NCCH with an uncompressed .code (games/forwarder.py patches its marker, title id and icon per game).
TARGET   := forwarder
S3DS     := ../settings-app/3ds/source
SHARED   := ../settings-app/shared
SRC      := source/main.c $(S3DS)/transport_eternalos.c $(SHARED)/sbproto.c
OUT      := out
CTRU     := $(DEVKITPRO)/libctru
PORT     := $(DEVKITPRO)/portlibs/3ds
ARCH     := -march=armv6k -mtune=mpcore -mfloat-abi=hard -mtp=soft
CFLAGS   := -std=gnu99 -g -Wall -O2 -mword-relocations -ffunction-sections $(ARCH) -D__3DS__ -I$(CTRU)/include -I$(PORT)/include -I$(SHARED) -I$(S3DS)
LDFLAGS  := -specs=3dsx.specs -g $(ARCH) -Wl,--gc-sections -L$(CTRU)/lib -L$(PORT)/lib
LIBS     := -lctru -lm
CC       := $(DEVKITARM)/bin/arm-none-eabi-gcc

all: $(OUT)/$(TARGET).cxi

$(OUT)/$(TARGET).elf: Makefile $(SRC) $(wildcard source/*.h) $(wildcard $(SHARED)/*.h) $(S3DS)/transport_eternalos.h
	@mkdir -p $(OUT)
	$(CC) $(CFLAGS) $(SRC) $(LDFLAGS) $(LIBS) -o $@

$(OUT)/icon.icn: assets/icon48.png
	@mkdir -p $(OUT)
	bannertool makesmdh -s "EternalOS Game" -l "EternalOS game launcher" -p "EternalOS" -i assets/icon48.png -o $@

# banner.bnr: the animated Fold banner without a title (a game is not "EternalOS Settings"), installed by build.sh from assets/banner/fold.bnr
$(OUT)/$(TARGET).cxi: $(OUT)/$(TARGET).elf $(OUT)/icon.icn $(OUT)/banner.bnr app.rsf
	makerom -f cxi -o $@ -target t -elf $(OUT)/$(TARGET).elf -rsf app.rsf -icon $(OUT)/icon.icn -banner $(OUT)/banner.bnr

clean:
	find $(OUT) -mindepth 1 -delete
.PHONY: all clean
