.section .rodata
.balign 4
.global atlas, atlas_end
atlas: .incbin "out/upstream.t3x"
atlas_end:

.macro cue name
.balign 4
.global wav_\name
wav_\name: .incbin "assets/sfx/\name\().wav"
.endm
cue move
cue ok
cue back
cue on
cue off
cue open
cue error
cue tick
