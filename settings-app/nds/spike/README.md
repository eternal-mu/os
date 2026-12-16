# DSi Menu spike (D3)

Question: does the DSi Menu list and launch an unsigned title imported into a NAND copy? Result: see
`docs/ds-dsi-applets.md` section 1. No Nintendo files live here; the NAND, BIOS and firmware are the user's own
and are only ever used as a **copy in a private scratch dir outside the repo**.

1. `./build.sh` builds `eternalos-spike.nds` (pinned BlocksDS image, DSi-only unit code, title category 00030004).
2. `tools/import-title.cpp` + `tools/plat.cpp` import it with melonDS' own `NANDMount::ImportTitle`, linked against the
   pinned melonDS builder's `libcore.a` (`068ef39`), with an unsigned TMD synthesised in the tool (optional SHA-1 arg).
3. `Dockerfile.run` adds Xvfb/xdotool/ImageMagick to the builder image; `run-spike.sh <nand> <tag> <launch 0|1>` boots
   melonDS headless (`melonDS.toml.example`, paths under `/w`), taps through the health screen, scrolls the DSi Menu to
   the end of the list and screenshots; with `launch=1` it selects the tile and launches it.
