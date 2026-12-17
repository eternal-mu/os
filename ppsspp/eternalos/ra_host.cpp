// EternalOS RetroAchievements for PPSSPP (ppsspp/eternalos/ra.h has the pure parts and the tests). Never contacts anything itself: rcheevos does, through PPSSPP's own
// client, exactly as upstream. The password is never read or kept here: a sign-in done in PPSSPP's own screen goes straight to rcheevos, and only the returned
// token comes back through NativeSaveSecret, which this file writes to the shared <ETERNALOS_RA_DIR>/token.json (0600).
#include "UI/eternalos/ra_host.h"
#include "UI/eternalos/ra.h"

#include <cstdlib>

#include "Common/Log.h"
#include "Common/System/OSD.h"
#include "Common/TimeUtil.h"
#include "Core/Config.h"
#include "Core/RetroAchievements.h"
#include "ext/rcheevos/include/rc_client.h"

namespace EternalOS {
namespace {
Ra::Settings g_settings = Ra::ReadSettings([](const char *k) { return std::getenv(k); });
Ra::Session g_session(false);
double g_lastPoll = 0.0;
constexpr const char *kTokenSecret = "retroachievements";   // RA_TOKEN_SECRET_NAME in Core/RetroAchievements.cpp
Ra::TokenStore Store() { return Ra::TokenStore(g_settings.dir); }
}  // namespace

bool RaActive() { return g_settings.active(); }

void RaInit() {
	if (!RaActive()) return;
	const Ra::Login l = Store().Load();
	// the launch decides, never the ini: ra.enabled and ra.hardcore live in EternalOS's settings, so PPSSPP's own copies are not saved
	g_Config.DoNotSaveSetting(&g_Config.bAchievementsEnable);
	g_Config.DoNotSaveSetting(&g_Config.bAchievementsHardcoreMode);
	g_Config.DoNotSaveSetting(&g_Config.sAchievementsUserName);
	g_Config.bAchievementsEnable = g_settings.enabled;
	g_session = Ra::Session(g_settings.hardcore && l.ok());   // hardcore needs the shared sign-in
	g_Config.bAchievementsHardcoreMode = g_session.Hardcore();
	g_Config.sAchievementsUserName = l.user;   // empty when signed out: PPSSPP then shows signed out and never looks for a token
	g_Config.sAchievementsToken.clear();       // the config's own manual-token field is not ours to use
	INFO_LOG(Log::Achievements, "EternalOS RetroAchievements: %s, %s, %s", g_settings.enabled ? "on" : "off", l.ok() ? "signed in" : "signed out", g_session.Hardcore() ? "hardcore" : "softcore");
}

void RaTick() {
	if (!RaActive()) return;
	const double now = time_now_d();
	if (!Ra::PollDue((int64_t)(g_lastPoll * 1000), (int64_t)(now * 1000), 2000)) return;
	g_lastPoll = now;
	if (Ra::SignOutNeeded(Achievements::IsLoggedIn(), Store().Exists())) {
		INFO_LOG(Log::Achievements, "EternalOS RetroAchievements: signed out in Settings, signing out here");
		g_session = Ra::Session(false);
		Achievements::Logout();   // clears PPSSPP's state; its NativeClearSecret finds the shared file already gone
	}
}

bool RaLoadSecret(const std::string &name, std::string *out) {
	if (!RaActive() || name != kTokenSecret) return false;
	*out = Store().Load().token;
	return true;
}

bool RaSaveSecret(const std::string &name, const std::string &data, bool *ok) {
	if (!RaActive() || name != kTokenSecret) return false;
	if (data.empty()) {
		*ok = Store().Clear();   // sign-out in PPSSPP is a sign-out everywhere
	} else {
		// PPSSPP signed in on its own screen: written back to the shared file, so the DS and DSi homes use the same account
		*ok = Store().Save({g_Config.sAchievementsUserName, data});
		if (!*ok) WARN_LOG(Log::Achievements, "EternalOS RetroAchievements: the sign-in could not be stored (odd characters)");
	}
	return true;
}

std::string RaRedact(const char *line) {
	std::vector<std::string> secrets;
	if (RaActive()) {
		const Ra::Login l = Store().Load();
		secrets = {l.token, l.user};
	}
	return Ra::Redact(line ? line : "", secrets);
}

void RaOnBoot() {
	if (!RaActive()) return;
	g_session.Reset();
	g_Config.bAchievementsHardcoreMode = g_session.Hardcore();
	if (rc_client_t *c = Achievements::GetClient()) rc_client_set_hardcore_enabled(c, g_session.Hardcore() ? 1 : 0);
}

void RaResumeSoftcore() {
	if (!RaActive()) return;
	g_session.ResumeLoad();
	g_Config.bAchievementsHardcoreMode = false;
	if (rc_client_t *c = Achievements::GetClient()) rc_client_set_hardcore_enabled(c, 0);
}

bool RaBlockFrameAdvance() {
	if (!Achievements::HardcoreModeActive()) return false;
	g_OSD.Show(OSDType::MESSAGE_WARNING, Ra::BlockedText(Ra::Feature::FrameAdvance), 3.0f);
	return true;
}

}  // namespace EternalOS
