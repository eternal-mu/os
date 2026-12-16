# ds-os settings app (3DS). Build inside the eternalos-3ds-sdk container: settings-app/3ds/build.sh
# Needs devkitARM, libctru, citro2d (DEVKITPRO/DEVKITARM set by the image), makerom, bannertool.
TARGET   := eternalos-settings
SHARED   := ../shared
SRC      := source/main.c source/assets.S source/audio.c $(SHARED)/applet.c $(SHARED)/draw.c source/transport_eternalos.c $(SHARED)/model.c $(SHARED)/sbproto.c $(SHARED)/pages_gen.c
OUT      := out
CTRU     := $(DEVKITPRO)/libctru
PORT     := $(DEVKITPRO)/portlibs/3ds
ARCH     := -march=armv6k -mtune=mpcore -mfloat-abi=hard -mtp=soft
ifeq ($(SILENT_BENCH),1)
TARGET   := eternalos-settings-silent
CFLAGS   := -DSILENT_BENCH
endif
CFLAGS   += -std=gnu99 -g -Wall -O2 -mword-relocations -ffunction-sections $(ARCH) -D__3DS__ -I$(CTRU)/include -I$(PORT)/include -I$(SHARED) -Isource
LDFLAGS  := -specs=3dsx.specs -g $(ARCH) -Wl,--gc-sections -L$(CTRU)/lib -L$(PORT)/lib
LIBS     := -lcitro2d -lcitro3d -lctru -lm
CC       := $(DEVKITARM)/bin/arm-none-eabi-gcc

all: $(OUT)/$(TARGET).cia

$(OUT)/upstream.t3x: assets/upstream.png
	@mkdir -p $(OUT)
	tex3ds -f rgba8888 -z auto -o $@ $<

$(OUT)/$(TARGET).elf: Makefile $(SRC) $(OUT)/upstream.t3x $(wildcard assets/sfx/*.wav) $(wildcard source/*.h) $(wildcard $(SHARED)/*.h)
	@mkdir -p $(OUT)
	$(CC) $(CFLAGS) $(SRC) $(LDFLAGS) $(LIBS) -o $@

# icon + banner from the rendered mark (tools/render-icon.sh); a silent clip because a banner needs audio
$(OUT)/icon.icn: assets/icon48.png
	@mkdir -p $(OUT)
	bannertool makesmdh -s "ds-os Settings" -l "ds-os system settings" -p "ds-os" -i assets/icon48.png -o $@

$(OUT)/banner.bnr: assets/banner.png
	@mkdir -p $(OUT)
	python3 -c "import wave;w=wave.open('$(OUT)/silence.wav','wb');w.setnchannels(1);w.setsampwidth(2);w.setframerate(22050);w.writeframes(b'\0\0'*22050);w.close()"
	bannertool makebanner -i assets/banner.png -a $(OUT)/silence.wav -o $@

$(OUT)/$(TARGET).cia: $(OUT)/$(TARGET).elf $(OUT)/icon.icn $(OUT)/banner.bnr app.rsf
	makerom -f cia -o $@ -target t -elf $(OUT)/$(TARGET).elf -rsf app.rsf -icon $(OUT)/icon.icn -banner $(OUT)/banner.bnr

clean:
	find $(OUT) -mindepth 1 -delete
.PHONY: all clean
