"""Original short, pitched UI cues. Mono PCM16, no source recordings."""
import math
import struct
import sys
import wave
from pathlib import Path

RATE = 22050
# (note length in ms, peak gain, pitches in Hz). Overlap consecutive notes.
CUES = {
    "move": (48, .12, [988]),
    "ok": (92, .16, [784, 1175]),
    "back": (82, .14, [740, 494]),
    "on": (76, .15, [880, 1319]),
    "off": (76, .14, [988, 659]),
    "open": (104, .14, [659, 831, 988]),
    "error": (115, .12, [330, 311]),
    "tick": (27, .085, [1397]),
}


def synth(ms, gain, notes):
    length = RATE * ms // 1000
    gap = length // 2
    samples = [0.] * (length + gap * (len(notes) - 1))
    for i, hz in enumerate(notes):
        for n in range(length):
            t = n / RATE
            phase = 2 * math.pi * hz * t
            envelope = min(1., t / .004) * (1 - n / length) ** 2
            tone = math.sin(phase) + .17 * math.sin(2.005 * phase) + .05 * math.sin(3 * phase)
            samples[i * gap + n] += gain * envelope * tone
    return struct.pack("<%dh" % len(samples), *(round(x * 32767) for x in samples))


if __name__ == "__main__":
    out = Path(sys.argv[1])
    out.mkdir(exist_ok=True, parents=True)
    for name, spec in CUES.items():
        with wave.open(str(out / (name + ".wav")), "wb") as f:
            f.setparams((1, 2, RATE, 0, "NONE", ""))
            f.writeframes(synth(*spec))
