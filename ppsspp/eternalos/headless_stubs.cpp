// EternalOS: PPSSPPHeadless (the firmware-install test hook, `--install-firmware`) links Core, whose RetroAchievements.cpp calls into UI/eternalos/ra_host.cpp (patch 0004).
// Headless has no UI library, no sign-in and no game session, so these are the no-RetroAchievements answers. PPSSPPSDL links the real ra_host.cpp, never this file.
#include "UI/eternalos/ra_host.h"

namespace EternalOS {
std::string RaRedact(const char *line) { return line ? line : ""; }
void RaOnBoot() {}
}  // namespace EternalOS
