// EternalOS RetroAchievements: a small, emulator-free wrapper around rcheevos' rc_client (docs/retroachievements.md). Everything the emulator or the
// network provides comes in through Env (so the host tests drive it with a fake server and a fake RAM); nothing here knows melonDS or Qt.
// Threading: every method runs on the emulation thread. Env::http may complete from any thread: the answer is queued and delivered by Pump().
#pragma once
#include <cstdint>
#include <deque>
#include <functional>
#include <memory>
#include <mutex>
#include <string>
#include <vector>

#include "ra_rules.h"
#include "ra_token.h"

struct rc_client_t;

namespace EternalOS::Ra {

struct HttpRequest {
    std::string url, body, content_type, user_agent;
};
/// status: HTTP status, or <= 0 for "no answer" (offline, timeout): rcheevos then retries unlocks later.
using HttpDone = std::function<void(int status, std::string body)>;

struct Env {
    std::function<void(HttpRequest, HttpDone)> http;               ///< start a request; call `done` once, from any thread
    std::function<uint32_t(uint32_t, uint8_t*, uint32_t)> read;    ///< RA address space -> bytes (emulator RAM); returns bytes read, 0 = not readable
    std::function<uint64_t()> now_ms;                              ///< monotonic milliseconds (rcheevos' retry timers)
    std::function<void()> reset_game;                              ///< hardcore was switched on mid-game: reset the emulated console now
    std::function<void(const std::string&)> log;                   ///< diagnostics, already redacted
    std::string token_path;                                        ///< where the user name + token live (empty = never stored)
    std::string user_agent;                                        ///< UserAgent()
    std::string host;                                              ///< empty = retroachievements.org; tests point it at a local fake
};

struct Toast {
    enum class Kind { Unlock, Completed, Info, Error } kind = Kind::Info;
    std::string title, text, badge_url;
    unsigned points = 0;
    bool hardcore = false;
};

struct Status {
    enum class Login { SignedOut, Pending, SignedIn, Failed } login = Login::SignedOut;
    std::string user, error;   ///< display name; the last sign-in error (never contains the password or token)
    bool enabled = false, hardcore_wanted = false, hardcore_active = false, offline = false;
    std::string softcore_reason; ///< why hardcore is not active though it was asked for ("" = it is, or was not asked)
    bool game_loaded = false, game_known = false;
    std::string game_title;
    unsigned achievements = 0, unlocked = 0, points = 0, points_unlocked = 0;
};

class Client {
public:
    explicit Client(Env env);
    ~Client();
    Client(const Client&) = delete;
    Client& operator=(const Client&) = delete;

    // ---- settings (`ra.enabled`, `ra.hardcore`)
    void SetEnabled(bool on);
    /// Turning hardcore on with a game loaded makes rcheevos ask for a reset: Env::reset_game runs at the end of the next Frame()/Pump().
    void SetHardcore(bool on);
    /// The build/profile flag `ra.hardcore_allowed` (sysbridge/schema.py RA_HARDCORE_ALLOWED). False (the default, and in the beta): SetHardcore(true)
    /// is ignored, so hardcore is never requested from rcheevos whatever a stored setting or control line says.
    void SetHardcoreAllowed(bool allowed) { hc_allowed_ = allowed; if (!allowed) SetHardcore(false); }

    // ---- account
    /// Username + password, once. The password goes into the login request and nowhere else; the token is stored, the password is not kept.
    void SignIn(const std::string& user, const std::string& password);
    /// At start-up: sign in with the stored token (silently; an expired or revoked token is deleted).
    void SignInWithStoredToken();
    void SignOut(); ///< forgets the user, unloads the game's achievements, deletes the token file

    // ---- game
    /// `data` is the whole ROM; `console` is RA's id (ConsoleForUnitCode). `running_dsi`: the emulated console (DS-only games are softcore on DSi).
    void GameLoaded(const uint8_t* data, size_t len, int console, bool running_dsi);
    void GameUnloaded();
    void Reset();         ///< the emulated console was reset
    void Frame();         ///< one emulated frame ran
    void Idle();          ///< paused / overlay open (call about once a second; cheap)
    void Pump();          ///< deliver finished HTTP answers; call every loop pass

    // ---- hardcore gate
    /// False when hardcore applies and forbids `f`; the caller refuses and shows BlockedText(f).
    bool Allow(Feature f) const;
    bool HardcoreOn() const; ///< hardcore is what rules the session right now
    /// A state was loaded for a reason that is not the player's (hybrid-sleep resume): hardcore ends for this session (RA: "quick resume ... must drop to Casual").
    void DropToSoftcore(const std::string& why);
    /// rc_client_can_pause: false in hardcore while the player pauses too often (`frames` = frames still to wait).
    bool CanPause(uint32_t* frames = nullptr);

    // ---- what to show
    Status GetStatus() const;
    std::vector<Toast> TakeToasts();
    void PushToast(Toast t); ///< for the host's own messages (blocked feature, fake unlock in tests)
    uint64_t Frames() const { return frames_; }
    /// "Achievements 12/40" + mode, "" when there is nothing to show
    std::string Summary() const;

private:
    struct Shared;
    friend struct Cb; // rcheevos' C callbacks (ra_client.cpp)
    void Apply();
    void Log(const std::string& s);
    void OnEvent(int type, const Toast* t);
    void FinishLogin(int result, const char* error, bool from_token);
    void FinishGame(int result, const char* error);
    void EndReset();

    Env env_;
    TokenStore store_;
    rc_client_t* rc_ = nullptr;
    std::shared_ptr<Shared> sh_;
    bool enabled_ = false, want_hc_ = true, session_soft_ = false, console_blocked_ = false, pending_reset_ = false, hc_allowed_ = false;
    bool game_loaded_ = false, game_known_ = false, offline_ = false;
    std::string softcore_reason_, err_, user_, secret_pw_, secret_tok_;
    Status::Login login_ = Status::Login::SignedOut;
    std::deque<Toast> toasts_;
    uint64_t frames_ = 0;
};

} // namespace EternalOS::Ra
