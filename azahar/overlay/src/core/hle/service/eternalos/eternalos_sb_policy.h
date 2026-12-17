// ds-os: which 3DS titles may use eos:sb (docs/security-review.md SR-04). The service hands a title's JSON line to sysbridge, which can
// reveal the root SSH password, turn on SSH and USB debugging, send reports and more, so a downloaded game or homebrew must not reach it.
// Only our own titles may: the settings app and the other applets (unique ids 0D5B0..0D5BF) and the forwarders (0D5C0..0D5FF),
// i.e. title ids 00040000 00D5B000 .. 00D5FFFF (settings-app/titles.conf). Pure, so tests/azahar/eternalos_sb_policy_test.cpp builds it on the host.
#pragma once
#include <cstdint>

namespace EternalOS {

constexpr std::uint64_t kFirstOwnTitle = 0x0004000000D5B000ULL;
constexpr std::uint64_t kLastOwnTitle = 0x0004000000D5FFFFULL;

inline bool TitleMayUseSysbridge(std::uint64_t program_id) {
    return program_id >= kFirstOwnTitle && program_id <= kLastOwnTitle;
}

} // namespace EternalOS
