#pragma once
// EternalOS DSi Menu launch hook (docs/ds-dsi-applets.md section 1).
//
// The DSi Menu lists a title imported without Nintendo's signatures but refuses to launch it: on START it re-reads the
// title's TMD and the first block of its .app, its launch-prep job fails, and it shows "An error has occurred". It never
// writes a launch request or resets first. So the hook watches that read pattern on the emulated NAND (melonDS sees
// every block the console reads; this works with the JIT and on any DSi Menu version) and, for a title EternalOS imported
// itself, direct-boots the .nds the title maps to instead. Everything else behaves as stock.
//
// Scope: a title triggers only if ALL hold:
//   - its ID is in the EternalOS range (category 00030004, game code "ZD??"),
//   - it has an entry in the map file our importer writes (tools/dsi-import),
//   - the content SHA-1 in its TMD on the NAND equals the entry's SHA-1, and the .nds file the entry names has it too,
//   - the reads are the Menu's launch pattern: its TMD and its .app header within a short window, with no other
//     title's TMD read in that window (list building reads every title's TMD in one burst).
// Off switch: melonDS config key EternalOS.DsiLaunchHook (default true).
#include <cstdint>
#include <memory>
#include <string>
#include <vector>

class EmuInstance;

namespace EternalOS {

constexpr uint32_t kEternalosCategory = 0x00030004;        ///< installed-DSiWare category
inline bool InEternalosRange(uint32_t category, uint32_t titleLo)
{
    return category == kEternalosCategory && (titleLo >> 16) == 0x5A44; // game code "ZD??" (the bytes 'Z','D' as in the title dir name)
}

struct DsiMapEntry
{
    uint32_t titleLo = 0;
    std::string sha1;  ///< 40 lowercase hex chars, of the .nds (= the TMD content hash)
    std::string path;  ///< the .nds to direct-boot
    std::string name;
};

/// Parse the map file (TSV: title-lo hex, sha1, path, name; '#' comments). Lines that do not parse, or whose title is
/// outside the EternalOS range, are skipped.
std::vector<DsiMapEntry> ParseDsiMap(const std::string& text);
std::string DsiMapPathFor(const std::string& nandPath); ///< <dir of the NAND>/eternalos-titles.tsv

class DsiLaunch
{
public:
    explicit DsiLaunch(EmuInstance* ei);
    ~DsiLaunch();
    void Tick(); ///< emu thread, every pass: (re)arm on a new console, act on a pending launch
    /// True while `nds` is the console whose ROM Tick() booted from the map (an EternalOS applet launched from the DSi Menu; launch.json does not name it).
    bool BootedOwnTitle(const void* nds) const;
private:
    struct Impl;
    std::unique_ptr<Impl> d;
};

/// `melonDS --eternalos-dsi-nand <list|import|remove|twlcfg-get|twlcfg-put> --nand <nand.bin> --bios7 <biosdsi7.bin> [arg]`: the NAND half of
/// tools/dsi-import. Returns -1 if argv is not this command (normal start), else the exit code.
int DsiNandCli(int argc, char** argv);

} // namespace EternalOS
