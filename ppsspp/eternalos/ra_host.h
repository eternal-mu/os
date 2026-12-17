// EternalOS RetroAchievements: the PPSSPP side (ra_host.cpp), over the pure parts in ra.h. Patch 0004 calls these; docs/retroachievements.md "PSP".
#pragma once
#include <string>

namespace EternalOS {

/// True when the launch gave an RA directory (ETERNALOS_RA_DIR). Everything below does nothing otherwise, so a stock run keeps PPSSPP's own sign-in.
bool RaActive();
/// After the config is loaded, before Achievements::Initialize: ra.enabled / ra.hardcore from the launch, the signed-in user from the shared token file.
void RaInit();
/// Once per frame: notices a sign-out done elsewhere (Settings deletes the shared file) and signs PPSSPP out too.
void RaTick();
/// PPSSPP's own token secret ("retroachievements") lives in the shared file instead of ppsspp_retroachievements.dat. `name` is not ours: returns false.
bool RaLoadSecret(const std::string &name, std::string *out);
bool RaSaveSecret(const std::string &name, const std::string &data, bool *ok);
/// rcheevos' log lines, with the token, user name and password parameters scrubbed.
std::string RaRedact(const char *line);
/// A game boots or resets: hardcore is what the launch asked for again.
void RaOnBoot();
/// For the deep-sleep resume (its patch calls this right before it loads the saved state): the session continues as softcore. RaOnBoot restores hardcore.
void RaResumeSoftcore();
/// Hardcore refuses frame advance (upstream PPSSPP blocks load state, cheats, rewind and slow motion already). True = blocked, the toast was shown.
bool RaBlockFrameAdvance();

}  // namespace EternalOS
