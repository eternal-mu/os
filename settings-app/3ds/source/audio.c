#include <3ds.h>
#include <stdio.h>
#include <string.h>
#include "applet.h"

#ifdef SILENT_BENCH
void audio_start(void) {}
void audio_end(void) {}
void audio_play(Cue cue)
{
    FILE *f = fopen("sdmc:/eternalos-cues.log", "a");
    if (f) {
        fprintf(f, "%s\n", (const char*[]){"move","ok","back","on","off","open","error","tick"}[cue]);
        fclose(f);
    }
}
#else
extern const u8 wav_move[],wav_ok[],wav_back[],wav_on[],wav_off[],wav_open[],wav_error[],wav_tick[];
static const u8 *const clips[] = {wav_move,wav_ok,wav_back,wav_on,wav_off,wav_open,wav_error,wav_tick};
static ndspWaveBuf waves[8];
static bool ready;

void audio_start(void)
{
    if (R_FAILED(ndspInit())) return;
    ready = true;
    for (int i=0; i<8; ++i) {
        // make-sfx.py emits canonical mono PCM WAV with a 44-byte header.
        u32 bytes;
        memcpy(&bytes, clips[i]+40, sizeof bytes);
        ndspWaveBuf *w = &waves[i];
        w->data_pcm16 = linearAlloc(bytes);
        if (!w->data_pcm16) continue;
        memcpy(w->data_pcm16, clips[i]+44, bytes);
        DSP_FlushDataCache(w->data_pcm16, bytes);
        w->nsamples = bytes/2;
        ndspChnSetFormat(i, NDSP_FORMAT_MONO_PCM16);
        ndspChnSetRate(i, 22050);
    }
}

void audio_play(Cue cue)
{
    // The system mixer owns volume and mute. Never override master volume.
    if (!ready || !waves[cue].data_pcm16) return;
    ndspChnWaveBufClear(cue);
    ndspChnWaveBufAdd(cue, &waves[cue]);
}

void audio_end(void)
{
    if (!ready) return;
    for (int i=0; i<8; ++i) ndspChnWaveBufClear(i);
    ndspExit();
    for (int i=0; i<8; ++i) if (waves[i].data_pcm16) linearFree(waves[i].data_pcm16);
}
#endif
