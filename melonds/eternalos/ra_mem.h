// ds-os RetroAchievements: RA's address space for the DS and DSi (rcheevos consoleinfo.c, "Nintendo DS"/"Nintendo DSi"): main RAM from 0 (4 MB on a DS,
// 16 MB on a DSi), ARM9 data TCM at 0x1000000 (16 KB). Anything else, and any read that crosses a region's end, is "not readable" (0 bytes).
#pragma once
#include <cstdint>
#include <cstring>

namespace EternalOS::Ra {

struct MemMap {
    const uint8_t* ram = nullptr;
    uint32_t ram_size = 0; ///< 0x400000 (DS) or 0x1000000 (DSi): melonDS' MainRAMMask + 1
    const uint8_t* dtcm = nullptr;
    uint32_t dtcm_size = 0x4000;
};

constexpr uint32_t kDtcmBase = 0x1000000;

inline uint32_t ReadMem(const MemMap& m, uint32_t addr, uint8_t* out, uint32_t n) {
    if (!n) return 0;
    if (m.ram && addr < m.ram_size && n <= m.ram_size - addr) return std::memcpy(out, m.ram + addr, n), n;
    if (m.dtcm && addr >= kDtcmBase && addr - kDtcmBase < m.dtcm_size && n <= m.dtcm_size - (addr - kDtcmBase))
        return std::memcpy(out, m.dtcm + (addr - kDtcmBase), n), n;
    return 0;
}

} // namespace EternalOS::Ra
