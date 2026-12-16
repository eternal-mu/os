"""Synthesize a 2.6 s stereo glass-key chord, with no samples or external synth."""
import math
import struct
import sys
import wave

rate = 32000
# A paired rising figure resolves on the octave. Last note leaves room for the tail.
notes = [(0, 62, .57, -.2), (.19, 69, .44, .2), (.38, 73, .37, -.12),
         (.63, 76, .31, .22), (.90, 66, .32, -.2), (.90, 74, .52, .08)]


def key(t, midi):
    phase = math.tau * 440 * 2 ** ((midi - 69) / 12) * t
    body = math.sin(phase) + .23 * math.sin(phase * 2.002)
    tine = .20 * math.sin(phase * 3.98) * math.exp(-10 * t)
    return (body + tine) * (1 - math.exp(-220 * t)) * math.exp(-2.9 * t)


def synth():
    frames = bytearray()
    for i in range(int(rate * 2.6)):
        t = i / rate
        l = r = 0
        for start, midi, gain, pan in notes:
            if t >= start:
                v = gain * key(t - start, midi)
                l += v * (1 - pan)
                r += v * (1 + pan)
        gain = 23000 * min(1, (2.6 - t) * 5)
        frames.extend(struct.pack('<hh', round(l * gain), round(r * gain)))
    return frames


if __name__ == '__main__':
    with wave.open(sys.argv[1], 'wb') as f:
        f.setparams((2, 2, rate, 0, 'NONE', ''))
        f.writeframes(synth())
