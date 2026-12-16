// EternalOS RetroAchievements: see ra_client.h and docs/retroachievements.md.
#include "ra_client.h"

#include <cstdlib>
#include <algorithm>
#include <cstring>

#ifndef RC_CLIENT_SUPPORTS_HASH
#define RC_CLIENT_SUPPORTS_HASH 1 // the hash entry points (identify by ROM data); the rhash sources are built with the same define
#endif
#include "rc_api_request.h"
#include "rc_client.h"
#include "rc_consoles.h"
#include "rc_error.h"

namespace EternalOS::Ra {

struct Client::Shared {
    std::mutex m;
    std::deque<std::function<void()>> q;
    bool alive = true;
};

/// rcheevos' C callbacks; a friend of Client so they can reach it through the rc_client userdata.
struct Cb {
    static Client* Self(const rc_client_t* rc) { return static_cast<Client*>(rc_client_get_userdata(rc)); }

    static uint32_t Read(uint32_t address, uint8_t* buffer, uint32_t n, rc_client_t* rc) {
        Client* c = Self(rc);
        return c->env_.read ? c->env_.read(address, buffer, n) : 0;
    }
    static rc_clock_t Now(const rc_client_t* rc) {
        Client* c = Self(rc);
        return c->env_.now_ms ? c->env_.now_ms() : 0;
    }
    static void Server(const rc_api_request_t* req, rc_client_server_callback_t cb, void* cbdata, rc_client_t* rc) {
        Client* c = Self(rc);
        HttpRequest r;
        r.url = req->url ? req->url : "";
        r.body = req->post_data ? req->post_data : "";
        r.content_type = req->content_type ? req->content_type : "";
        r.user_agent = c->env_.user_agent;
        auto sh = c->sh_;
        HttpDone done = [sh, cb, cbdata](int status, std::string body) {
            std::scoped_lock l{sh->m};
            if (!sh->alive) return;
            sh->q.push_back([cb, cbdata, status, body = std::move(body)] {
                rc_api_server_response_t resp{};
                resp.body = body.c_str();
                resp.body_length = body.size();
                resp.http_status_code = status > 0 ? status : RC_API_SERVER_RESPONSE_RETRYABLE_CLIENT_ERROR;
                cb(&resp, cbdata);
            });
        };
        if (c->env_.http) c->env_.http(std::move(r), std::move(done));
        else done(0, {});
    }
    static void Event(const rc_client_event_t* e, rc_client_t* rc) {
        Client* c = Self(rc);
        Toast t;
        switch (e->type) {
        case RC_CLIENT_EVENT_ACHIEVEMENT_TRIGGERED: {
            t.kind = Toast::Kind::Unlock;
            t.title = e->achievement->title ? e->achievement->title : "";
            t.text = e->achievement->description ? e->achievement->description : "";
            t.points = e->achievement->points;
            t.hardcore = c->HardcoreOn();
            char url[256];
            if (rc_client_achievement_get_image_url(e->achievement, RC_CLIENT_ACHIEVEMENT_STATE_UNLOCKED, url, sizeof url) == RC_OK) t.badge_url = url;
            break;
        }
        case RC_CLIENT_EVENT_GAME_COMPLETED: {
            const rc_client_game_t* g = rc_client_get_game_info(rc);
            t.kind = Toast::Kind::Completed;
            t.title = c->HardcoreOn() ? "Mastered" : "Completed";
            t.text = g && g->title ? g->title : "";
            t.hardcore = c->HardcoreOn();
            break;
        }
        case RC_CLIENT_EVENT_SERVER_ERROR:
            t.kind = Toast::Kind::Error;
            t.title = "RetroAchievements";
            t.text = e->server_error && e->server_error->error_message ? e->server_error->error_message : "server error";
            break;
        case RC_CLIENT_EVENT_DISCONNECTED:
            c->offline_ = true;
            t.title = "Offline", t.text = "Unlocks are kept and sent when you are back online.";
            break;
        case RC_CLIENT_EVENT_RECONNECTED:
            c->offline_ = false;
            t.title = "Back online", t.text = "Unlocks sent.";
            break;
        case RC_CLIENT_EVENT_RESET: c->pending_reset_ = true; return;
        default: return;
        }
        t.text = Redact(t.text, {c->secret_pw_, c->secret_tok_});
        c->toasts_.push_back(std::move(t));
    }
    static void LogMsg(const char* msg, const rc_client_t* rc) {
        Client* c = Self(rc);
        c->Log(msg ? msg : "");
    }
    static void LoginDone(int result, const char* error, rc_client_t* rc, void* ud) {
        Self(rc)->FinishLogin(result, error, ud != nullptr);
    }
    static void GameDone(int result, const char* error, rc_client_t* rc, void*) { Self(rc)->FinishGame(result, error); }
};

Client::Client(Env env) : env_(std::move(env)), store_(env_.token_path), sh_(std::make_shared<Shared>()) {
    rc_ = rc_client_create(Cb::Read, Cb::Server);
    rc_client_set_userdata(rc_, this);
    rc_client_set_event_handler(rc_, Cb::Event);
    rc_client_set_get_time_millisecs_function(rc_, Cb::Now);
    rc_client_enable_logging(rc_, std::getenv("ETERNALOS_RA_VERBOSE") ? RC_CLIENT_LOG_LEVEL_VERBOSE : RC_CLIENT_LOG_LEVEL_WARN, Cb::LogMsg); // ETERNALOS_RA_VERBOSE: for debugging
    if (!env_.host.empty()) rc_client_set_host(rc_, env_.host.c_str());
    Apply();
}

Client::~Client() {
    {
        std::scoped_lock l{sh_->m};
        sh_->alive = false;
        sh_->q.clear();
    }
    rc_client_destroy(rc_);
}

void Client::Log(const std::string& s) {
    if (env_.log) env_.log(Redact(s, {secret_pw_, secret_tok_}));
}

// ------------------------------------------------------------------------------------------------------ settings
bool Client::HardcoreOn() const { return hc_allowed_ && enabled_ && want_hc_ && !session_soft_ && !console_blocked_; }

void Client::Apply() { rc_client_set_hardcore_enabled(rc_, HardcoreOn() ? 1 : 0); }

void Client::SetEnabled(bool on) {
    if (on == enabled_) return;
    enabled_ = on;
    if (!on) GameUnloaded();
    Apply();
}

void Client::SetHardcore(bool on) {
    if (on && !hc_allowed_) return; // softcore only in this release
    if (on == want_hc_ && !(on && session_soft_)) return;
    want_hc_ = on;
    if (on) session_soft_ = false, softcore_reason_.clear(); // switching back on is a fresh start: rcheevos asks for the reset (EndReset)
    Apply();
}

// ------------------------------------------------------------------------------------------------------ account
void Client::SignIn(const std::string& user, const std::string& password) {
    if (login_ == Status::Login::Pending || user.empty() || password.empty()) return;
    login_ = Status::Login::Pending, err_.clear();
    secret_pw_ = password;
    rc_client_begin_login_with_password(rc_, user.c_str(), password.c_str(), Cb::LoginDone, nullptr);
}

void Client::SignInWithStoredToken() {
    if (login_ != Status::Login::SignedOut) return;
    const Login l = store_.Load();
    if (!l.ok()) return;
    login_ = Status::Login::Pending, err_.clear();
    secret_tok_ = l.token;
    rc_client_begin_login_with_token(rc_, l.user.c_str(), l.token.c_str(), Cb::LoginDone, this /* non-null: from the token */);
}

void Client::FinishLogin(int result, const char* error, bool from_token) {
    if (result == RC_OK) {
        const rc_client_user_t* u = rc_client_get_user_info(rc_);
        if (!u) return;
        secret_tok_ = u->token ? u->token : "";
        user_ = u->display_name ? u->display_name : (u->username ? u->username : "");
        if (!from_token) store_.Save({u->username ? u->username : "", secret_tok_}); // the password is not an input of Save
        login_ = Status::Login::SignedIn;
        toasts_.push_back({Toast::Kind::Info, "Signed in", user_, "", 0, false});
    } else {
        login_ = Status::Login::Failed;
        const bool bad = result == RC_INVALID_CREDENTIALS || result == RC_EXPIRED_TOKEN;
        err_ = bad ? (from_token ? "Your sign-in expired. Sign in again." : "Wrong user name or password.")
                   : Redact(error && *error ? error : "Could not sign in.", {secret_pw_, secret_tok_});
        if (bad && from_token) store_.Clear(); // a revoked token is useless; an offline start keeps it
        secret_tok_.clear();
        if (from_token && !bad) login_ = Status::Login::SignedOut; // offline start: the saved token is still there, try again next launch
        toasts_.push_back({Toast::Kind::Error, "RetroAchievements", err_, "", 0, false});
    }
    std::fill(secret_pw_.begin(), secret_pw_.end(), '\0'); // the password lived only for this call
    secret_pw_.clear();
}

void Client::SignOut() {
    GameUnloaded();
    rc_client_logout(rc_);
    store_.Clear();
    login_ = Status::Login::SignedOut, user_.clear(), err_.clear(), secret_tok_.clear();
    std::fill(secret_pw_.begin(), secret_pw_.end(), '\0');
    secret_pw_.clear();
    offline_ = false;
}

// ------------------------------------------------------------------------------------------------------ game
void Client::GameLoaded(const uint8_t* data, size_t len, int console, bool running_dsi) {
    GameUnloaded();
    session_soft_ = false, softcore_reason_.clear();
    console_blocked_ = !HardcorePossible(console, running_dsi);
    if (console_blocked_ && enabled_ && want_hc_) softcore_reason_ = "This game needs a DS, not a DSi";
    Apply();
    if (!enabled_ || login_ == Status::Login::SignedOut || login_ == Status::Login::Failed || !data || !len) return;
    rc_client_begin_identify_and_load_game(rc_, static_cast<uint32_t>(console), nullptr, data, len, Cb::GameDone, nullptr);
}

void Client::FinishGame(int result, const char* error) {
    if (result == RC_OK) {
        game_loaded_ = game_known_ = true;
        const rc_client_game_t* g = rc_client_get_game_info(rc_);
        rc_client_user_game_summary_t sum{};
        rc_client_get_user_game_summary(rc_, &sum);
        std::string mode = HardcoreOn() ? "Hardcore" : "Softcore";
        toasts_.push_back({Toast::Kind::Info, g && g->title ? g->title : "", mode + " \xC2\xB7 " + std::to_string(sum.num_unlocked_achievements) + "/" +
                                                                                 std::to_string(sum.num_core_achievements), g && g->badge_url ? g->badge_url : "", 0, HardcoreOn()});
    } else if (result == RC_NO_GAME_LOADED) {
        game_loaded_ = true, game_known_ = false; // not in RA's database (homebrew): nothing to track, nothing to complain about
    } else if (result != RC_ABORTED) {
        Log(std::string("game load failed: ") + (error ? error : ""));
        toasts_.push_back({Toast::Kind::Error, "RetroAchievements", Redact(error && *error ? error : "Could not load this game's achievements.", {secret_pw_, secret_tok_}), "", 0, false});
    }
}

void Client::GameUnloaded() {
    if (game_loaded_ || rc_client_get_load_game_state(rc_) != RC_CLIENT_LOAD_GAME_STATE_NONE) rc_client_unload_game(rc_);
    game_loaded_ = game_known_ = false, console_blocked_ = false, session_soft_ = false, softcore_reason_.clear();
    Apply();
}

void Client::Reset() {
    session_soft_ = false, softcore_reason_.clear();
    if (game_loaded_) rc_client_reset(rc_);
    Apply();
}

void Client::EndReset() {
    if (!pending_reset_) return;
    pending_reset_ = false;
    if (env_.reset_game) env_.reset_game();
    rc_client_reset(rc_);
}

void Client::Frame() {
    ++frames_;
    if (!enabled_) return;
    rc_client_do_frame(rc_);
    EndReset();
}

void Client::Idle() {
    if (!enabled_) return;
    rc_client_idle(rc_);
    EndReset();
}

void Client::Pump() {
    std::deque<std::function<void()>> todo;
    {
        std::scoped_lock l{sh_->m};
        todo.swap(sh_->q);
    }
    for (auto& f : todo) f();
    EndReset();
}

// ------------------------------------------------------------------------------------------------------ gate and status
bool Client::Allow(Feature f) const {
    if (!HardcoreOn() || AllowedInHardcore(f)) return true;
    // hardcore only matters once an account is involved and a game that has something to earn (rcheevos: processing required)
    if (login_ == Status::Login::SignedOut || login_ == Status::Login::Failed) return true;
    if (game_loaded_ && !rc_client_is_processing_required(rc_)) return true;
    return false;
}

void Client::DropToSoftcore(const std::string& why) {
    if (!HardcoreOn()) return;
    session_soft_ = true, softcore_reason_ = why;
    Apply();
    toasts_.push_back({Toast::Kind::Info, "Hardcore ended", why, "", 0, false});
}

bool Client::CanPause(uint32_t* frames) {
    if (!enabled_ || !game_loaded_ || !HardcoreOn()) return true;
    return rc_client_can_pause(rc_, frames) != 0;
}

Status Client::GetStatus() const {
    Status s;
    s.login = login_, s.user = user_, s.error = err_, s.enabled = enabled_, s.hardcore_wanted = want_hc_ && hc_allowed_;
    s.hardcore_active = HardcoreOn() && login_ == Status::Login::SignedIn;
    s.offline = offline_, s.softcore_reason = want_hc_ && hc_allowed_ ? softcore_reason_ : "";
    s.game_loaded = game_loaded_, s.game_known = game_known_;
    if (game_known_) {
        if (const rc_client_game_t* g = rc_client_get_game_info(rc_)) s.game_title = g->title ? g->title : "";
        rc_client_user_game_summary_t sum{};
        rc_client_get_user_game_summary(rc_, &sum);
        s.achievements = sum.num_core_achievements, s.unlocked = sum.num_unlocked_achievements;
        s.points = sum.points_core, s.points_unlocked = sum.points_unlocked;
    }
    return s;
}

std::string Client::Summary() const {
    if (!enabled_ || login_ != Status::Login::SignedIn || !game_known_) return {};
    const Status s = GetStatus();
    if (!s.achievements) return {};
    return "Achievements " + std::to_string(s.unlocked) + "/" + std::to_string(s.achievements) + (s.hardcore_active ? " \xC2\xB7 Hardcore" : " \xC2\xB7 Softcore");
}

std::vector<Toast> Client::TakeToasts() {
    std::vector<Toast> out(toasts_.begin(), toasts_.end());
    toasts_.clear();
    return out;
}

void Client::PushToast(Toast t) { toasts_.push_back(std::move(t)); }

} // namespace EternalOS::Ra
