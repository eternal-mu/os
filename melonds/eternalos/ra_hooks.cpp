// EternalOS RetroAchievements inside melonDS: see ra_hooks.h and docs/retroachievements.md. The rules and the rcheevos wrapper are ra_*.h/cpp
// (host-tested without melonDS); this file connects them to melonDS's RAM, to Qt's network and to the screens.
#include "ra_hooks.h"

#include <atomic>
#include <cmath>
#include <deque>
#include <filesystem>
#include <fstream>
#include <mutex>
#include <sys/stat.h>

#include <QApplication>
#include <QDir>
#include <QFile>
#include <QFontMetrics>
#include <QNetworkAccessManager>
#include <QNetworkReply>
#include <QNetworkRequest>
#include <QPainter>
#include <QPixmap>
#include <QThread>
#include <QTimer>
#include <QWidget>

#include "DSi.h"
#include "EmuInstance.h"
#include "EmuThread.h"
#include "NDS.h"
#include "NDSCart.h"

#include "core/eternalos/overlay_json.h"
#include "core/eternalos/overlay_style.h"
#include "ra_client.h"
#include "ra_mem.h"
#include "style_ds.h"

namespace EternalOS {
namespace {

std::string EnvOr(const char* k, const char* def) {
    const char* v = std::getenv(k);
    return v && *v ? v : def;
}
bool EnvOn(const char* k, bool def) {
    const std::string v = EnvOr(k, def ? "1" : "0");
    return v == "1" || v == "true" || v == "on";
}
double Secs() { return std::chrono::duration<double>(std::chrono::steady_clock::now().time_since_epoch()).count(); }
std::string Esc(const std::string& s) {
    std::string o;
    for (char c : s) {
        if (c == '"' || c == '\\') o += '\\', o += c;
        else if (static_cast<unsigned char>(c) < 0x20) o += ' ';
        else o += c;
    }
    return o;
}

// ---- network: one thread with its own event loop; answers come back through HttpDone from that thread -----------------------------------
class Net {
public:
    Net() {
        ctx_ = new QObject;
        ctx_->moveToThread(&th_);
        th_.start();
        QMetaObject::invokeMethod(ctx_, [this] { nam_ = new QNetworkAccessManager(ctx_); }, Qt::BlockingQueuedConnection);
    }
    ~Net() {
        QMetaObject::invokeMethod(ctx_, [this] { delete nam_; nam_ = nullptr; }, Qt::BlockingQueuedConnection);
        th_.quit();
        th_.wait();
        delete ctx_;
    }
    void Send(Ra::HttpRequest r, Ra::HttpDone done) {
        QMetaObject::invokeMethod(ctx_, [this, r = std::move(r), done = std::move(done)]() mutable {
            QNetworkRequest q{QUrl(QString::fromStdString(r.url))};
            q.setHeader(QNetworkRequest::UserAgentHeader, QString::fromStdString(r.user_agent));
            q.setTransferTimeout(20000);
            q.setAttribute(QNetworkRequest::RedirectPolicyAttribute, QNetworkRequest::NoLessSafeRedirectPolicy);
            QNetworkReply* rep;
            if (!r.body.empty()) {
                q.setHeader(QNetworkRequest::ContentTypeHeader, r.content_type.empty() ? QString("application/x-www-form-urlencoded")
                                                                                       : QString::fromStdString(r.content_type));
                rep = nam_->post(q, QByteArray::fromStdString(r.body));
            } else {
                rep = nam_->get(q);
            }
            std::fill(r.body.begin(), r.body.end(), '\0'); // the login request carried the password
            QObject::connect(rep, &QNetworkReply::finished, ctx_, [rep, done = std::move(done)] {
                const int st = rep->attribute(QNetworkRequest::HttpStatusCodeAttribute).toInt();
                const QByteArray body = rep->readAll();
                rep->deleteLater();
                done(st, body.toStdString()); // st == 0 when there was no answer (offline, timeout): rcheevos keeps the unlock and retries
            });
        }, Qt::QueuedConnection);
    }
    /// Download `url` to `path` unless it is there (badges). Fire and forget.
    void Fetch(const std::string& url, const std::string& path) {
        if (url.empty() || path.empty() || QFile::exists(QString::fromStdString(path))) return;
        Send({url, "", "", "EternalOS-melonDS"}, [path](int st, std::string body) {
            if (st != 200 || body.empty() || body.size() > (1u << 20)) return;
            std::error_code ec;
            std::filesystem::create_directories(std::filesystem::path(path).parent_path(), ec);
            std::ofstream f(path + ".part", std::ios::binary | std::ios::trunc);
            f.write(body.data(), static_cast<std::streamsize>(body.size()));
            f.close();
            std::filesystem::rename(path + ".part", path, ec);
        });
    }

private:
    QThread th_;
    QObject* ctx_ = nullptr;
    QNetworkAccessManager* nam_ = nullptr;
};

// ---- toasts: a small card at the top of the top-screen window, one at a time ---------------------------------------------------------------
class ToastWindow : public QWidget {
public:
    ToastWindow(QWidget* top, bool dsi, bool dark) : QWidget(top, Qt::ToolTip | Qt::FramelessWindowHint), top_(top), dsi_(dsi), dark_(dark) {
        setAttribute(Qt::WA_TranslucentBackground);
        setAttribute(Qt::WA_ShowWithoutActivating, true);
        setAttribute(Qt::WA_TransparentForMouseEvents, true);
        setWindowTitle(QStringLiteral("EternalOS achievement"));
        timer_.setSingleShot(true);
        QObject::connect(&timer_, &QTimer::timeout, this, [this] { Next(); });
    }
    void Push(Ra::Toast t, std::string badge_path) {
        q_.push_back({std::move(t), std::move(badge_path)});
        if (!timer_.isActive() && !isVisible()) Next();
    }

protected:
    void paintEvent(QPaintEvent*) override {
        const Style& s = StyleDs(dsi_);
        const Palette& pal = s.palette(dark_);
        auto C = [](Rgba c) { return QColor(c.r, c.g, c.b, c.a); };
        QPainter p(this);
        p.setRenderHint(QPainter::Antialiasing);
        const QRectF b(0.5, 0.5, width() - 1, height() - 1);
        p.setBrush(C(pal.bg)), p.setPen(QPen(C(pal.line), 1));
        p.drawRoundedRect(b, 10, 10);
        const bool bad = cur_.t.kind == Ra::Toast::Kind::Error;
        qreal x = 8;
        if (!pix_.isNull()) {
            p.drawPixmap(QRectF(x, (height() - 32) / 2.0, 32, 32), pix_, pix_.rect());
            x += 40;
        } else if (cur_.t.kind == Ra::Toast::Kind::Unlock || cur_.t.kind == Ra::Toast::Kind::Completed) {
            p.setBrush(C(pal.violet)), p.setPen(Qt::NoPen);
            p.drawRoundedRect(QRectF(x, (height() - 32) / 2.0, 32, 32), 6, 6);
            x += 40;
        } else {
            x += 4;
        }
        const qreal right = width() - 8 - (cur_.t.points ? 38 : 0);
        QFont f;
        f.setFamilies(QString::fromUtf8(s.fontBody).split(QStringLiteral(", ")));
        f.setPixelSize(13), f.setWeight(QFont::DemiBold);
        p.setFont(f), p.setPen(C(bad ? pal.accentInk : pal.ink));
        p.drawText(QRectF(x, 5, right - x, 18), Qt::AlignVCenter | Qt::AlignLeft, QFontMetrics(f).elidedText(QString::fromStdString(cur_.t.title), Qt::ElideRight, int(right - x)));
        f.setPixelSize(11), f.setWeight(QFont::Normal);
        p.setFont(f), p.setPen(C(pal.inkSoft));
        const QString sub = QString::fromStdString(cur_.t.text) + (cur_.t.hardcore && cur_.t.kind == Ra::Toast::Kind::Unlock ? QStringLiteral("  \xC2\xB7 Hardcore") : QString());
        p.drawText(QRectF(x, 23, right - x, 16), Qt::AlignVCenter | Qt::AlignLeft, QFontMetrics(f).elidedText(sub, Qt::ElideRight, int(right - x)));
        if (cur_.t.points) {
            f.setPixelSize(14), f.setWeight(QFont::Bold);
            p.setFont(f), p.setPen(C(pal.accentInk));
            p.drawText(QRectF(width() - 44, 0, 36, height()), Qt::AlignCenter, QString::number(cur_.t.points));
        }
    }

private:
    struct Item {
        Ra::Toast t;
        std::string badge;
    };
    void Next() {
        if (q_.empty() || !top_ || !top_->isVisible()) {
            hide();
            q_.clear();
            return;
        }
        cur_ = std::move(q_.front());
        q_.pop_front();
        pix_ = cur_.badge.empty() ? QPixmap() : QPixmap(QString::fromStdString(cur_.badge));
        QWidget* tl = top_->window();
        const int w = std::min(tl->width() - 16, 300), h = 44;
        resize(w, h);
        move(tl->mapToGlobal(QPoint((tl->width() - w) / 2, 8)));
        show(), raise(), update();
        timer_.start(cur_.t.kind == Ra::Toast::Kind::Error ? 5000 : 4000);
    }
    QWidget* top_;
    bool dsi_, dark_;
    std::deque<Item> q_;
    Item cur_;
    QPixmap pix_;
    QTimer timer_;
};

} // namespace

// ================================================================================================================================ Impl
struct RaHooks::Impl {
    EmuInstance* ei;
    EmuThread* et;
    const std::string dir = EnvOr("ETERNALOS_RA_DIR", "/storage/eternalos/ra");
    const bool test_hooks = EnvOn("ETERNALOS_TEST_HOOKS", false);
    Net net;
    std::unique_ptr<Ra::Client> c; // emulation thread only
    ToastWindow* toast = nullptr;  // GUI thread only
    melonDS::NDS* cur = nullptr;   // valid for the length of a Tick (and the rcheevos calls inside it)
    const void* cart = nullptr;
    uint32_t cart_len = 0, last_frames = 0;
    double next_idle = 0, next_pub = 0;
    std::atomic<uint64_t> frames{0}, toasts_shown{0};
    mutable std::mutex m;
    std::string summary, json = "{\"enabled\":false}";
    bool dsi = false;

    Impl(EmuInstance* e, EmuThread* t) : ei(e), et(t) {
        dsi = ei->getGlobalConfig().GetInt("Emu.ConsoleType") == 1;
        ::mkdir(dir.c_str(), 0700); // the token lives here: owner only
        ::chmod(dir.c_str(), 0700);
    }

    std::string BadgePath(const std::string& url) {
        std::string name;
        for (char ch : url.substr(url.find_last_of('/') == std::string::npos ? 0 : url.find_last_of('/') + 1))
            if (std::isalnum(static_cast<unsigned char>(ch)) || ch == '.' || ch == '_' || ch == '-') name += ch;
        return name.empty() || name.find("..") != std::string::npos ? std::string() : dir + "/badges/" + name;
    }

    void ShowToasts() {
        for (Ra::Toast& t : c->TakeToasts()) {
            const std::string badge = BadgePath(t.badge_url);
            net.Fetch(t.badge_url, badge);
            ++toasts_shown;
            QMetaObject::invokeMethod(qApp, [this, t = std::move(t), badge]() mutable {
                if (!toast) {
                    QWidget* top = ei->getWindow(0);
                    if (!top) return;
                    toast = new ToastWindow(top, dsi, EnvOr("ETERNALOS_DARK", "1") != "0");
                }
                toast->Push(std::move(t), badge);
            }, Qt::QueuedConnection);
        }
    }

    void Init() {
        Ra::Env env;
        env.token_path = dir + "/token.json";
        env.user_agent = Ra::UserAgent(EnvOr("ETERNALOS_VERSION", "0.1.0"), "rcheevos/12.5");
        env.host = EnvOr("ETERNALOS_RA_HOST", "");
        env.http = [this](Ra::HttpRequest r, Ra::HttpDone d) { net.Send(std::move(r), std::move(d)); };
        env.read = [this](uint32_t a, uint8_t* b, uint32_t n) -> uint32_t {
            if (!cur) return 0;
            return Ra::ReadMem({cur->MainRAM, cur->MainRAMMask + 1, cur->ARM9.DTCM, 0x4000}, a, b, n);
        };
        env.log = [](const std::string& l) { std::fprintf(stderr, "ra: %s\n", l.c_str()); }; // already redacted by the client
        env.now_ms = [] { return static_cast<uint64_t>(Secs() * 1000.0); };
        env.reset_game = [this] { et->emuReset(); };
        c = std::make_unique<Ra::Client>(std::move(env));
        c->SetEnabled(EnvOn("ETERNALOS_RA_ENABLED", true));
        c->SetHardcoreAllowed(EnvOn("ETERNALOS_RA_HARDCORE_ALLOWED", false)); // the build/profile flag; absent = softcore only
        c->SetHardcore(EnvOn("ETERNALOS_RA_HARDCORE", false));
        c->SignInWithStoredToken();
    }

    void Publish(double now) {
        if (now < next_pub) return;
        next_pub = now + 0.5;
        const Ra::Status s = c->GetStatus();
        const char* st[] = {"signed_out", "pending", "signed_in", "failed"};
        std::string text = !s.enabled ? "Achievements are off" : s.login == Ra::Status::Login::SignedOut ? "Not signed in"
                           : s.login == Ra::Status::Login::Pending ? "Signing in..." : s.login == Ra::Status::Login::Failed ? "Sign-in failed: " + s.error : s.user;
        if (s.enabled && s.login == Ra::Status::Login::SignedIn) {
            if (s.game_known) text += ", " + std::to_string(s.unlocked) + "/" + std::to_string(s.achievements) + " achievements";
            text += s.hardcore_active ? ", hardcore" : s.hardcore_wanted ? ", softcore (" + (s.softcore_reason.empty() ? std::string("no points game") : s.softcore_reason) + ")" : "";
            if (s.offline) text += ", offline";
        }
        std::string j = std::string("{\"enabled\":") + (s.enabled ? "true" : "false") + ",\"state\":\"" + st[static_cast<int>(s.login)] + "\",\"user\":\"" + Esc(s.user) +
                        "\",\"error\":\"" + Esc(s.error) + "\",\"hardcore_wanted\":" + (s.hardcore_wanted ? "true" : "false") +
                        ",\"hardcore\":" + (s.hardcore_active ? "true" : "false") + ",\"softcore_reason\":\"" + Esc(s.softcore_reason) +
                        "\",\"offline\":" + (s.offline ? "true" : "false") + ",\"game\":\"" + Esc(s.game_title) + "\",\"game_known\":" + (s.game_known ? "true" : "false") +
                        ",\"achievements\":" + std::to_string(s.achievements) + ",\"unlocked\":" + std::to_string(s.unlocked) +
                        ",\"points\":" + std::to_string(s.points) + ",\"points_unlocked\":" + std::to_string(s.points_unlocked) +
                        ",\"frames\":" + std::to_string(c->Frames()) + ",\"toasts\":" + std::to_string(toasts_shown.load()) + ",\"text\":\"" + Esc(text) + "\"}";
        std::scoped_lock l{m};
        json = std::move(j), summary = c->Summary();
    }

    void Tick(melonDS::NDS* nds, bool running) {
        if (!c) Init();
        cur = nds;
        const double now = Secs();
        c->Pump();
        // a new cart (or none): identify it. The ROM buffer is the emulator's own; rcheevos hashes it before returning.
        const melonDS::NDSCart::CartCommon* cc = nds->NDSCartSlot.GetCart();
        const uint32_t len = cc ? cc->GetROMLength() : 0;
        if (cc != cart || len != cart_len) {
            cart = cc, cart_len = len, last_frames = nds->NumFrames;
            if (cc && cc->GetROM()) c->GameLoaded(cc->GetROM(), len, Ra::ConsoleForUnitCode(cc->GetHeader().UnitCode), nds->ConsoleType == 1);
            else c->GameUnloaded();
        }
        if (running) {
            if (nds->NumFrames != last_frames) { // one emulated frame ran since the last pass
                last_frames = nds->NumFrames;
                ++frames;
                c->Frame();
            }
        } else if (now >= next_idle) {
            next_idle = now + 1.0;
            c->Idle();
        }
        if (!nds->AREngine.Cheats.empty() && !c->Allow(Ra::Feature::Cheats)) {
            nds->AREngine.Cheats.clear(); // cheats loaded before hardcore came on, or by a path that skips enableCheats
            c->PushToast({Ra::Toast::Kind::Info, "Hardcore", Ra::BlockedText(Ra::Feature::Cheats), "", 0, true});
        }
        ShowToasts();
        Publish(now);
        cur = nullptr;
    }
};

RaHooks::RaHooks(EmuInstance* ei, EmuThread* et) : d(std::make_unique<Impl>(ei, et)) {}
RaHooks::~RaHooks() = default;

void RaHooks::Tick(melonDS::NDS* nds, bool running) { d->Tick(nds, running); }

bool RaHooks::Allow(Ra::Feature f) {
    if (!d->c || d->c->Allow(f)) return true;
    d->c->PushToast({Ra::Toast::Kind::Info, "Hardcore", Ra::BlockedText(f), "", 0, true});
    return false;
}

bool RaHooks::Permits(Ra::Feature f) const {
    return !d->c || d->c->Allow(f);
}

void RaHooks::OnReset() {
    if (d->c) d->c->Reset();
}
void RaHooks::ResumedFromState() {
    if (d->c) d->c->DropToSoftcore("Resumed from sleep: this session is softcore.");
}
void RaHooks::SetHardcore(bool on) {
    if (d->c) d->c->SetHardcore(on);
}
void RaHooks::TestUnlock() {
    if (d->test_hooks && d->c) d->c->PushToast({Ra::Toast::Kind::Unlock, "Test achievement", "Fake unlock (test hook)", "", 5, false});
}

std::string RaHooks::Summary() const {
    std::scoped_lock l{d->m};
    return d->summary;
}
std::string RaHooks::StatusJson() const {
    std::scoped_lock l{d->m};
    return d->json;
}

// The settings applet's side (docs/ds-dsi-applets.md, RetroAchievements page): sign in, sign out, state. Requests are the same JSON lines as every
// sysbridge call; these three never leave this process, so the password goes nowhere but the login request to RetroAchievements.
bool RaHooks::Mailbox(const std::string& req, std::string& reply) {
    if (req.find("\"ra.") == std::string::npos) return false;
    auto j = ParseJson(req);
    if (!j) return false;
    const std::string cmd = j->Str("cmd");
    if (cmd.rfind("ra.", 0) != 0) return false;
    if (!d->c) d->Init();
    const int id = j->Int("id");
    auto ok = [&](const std::string& result) { return "{\"v\":1,\"id\":" + std::to_string(id) + ",\"ok\":true,\"result\":" + result + "}"; };
    if (cmd == "ra.login") {
        std::string user = j->Str("user"), pw = j->Str("password");
        d->c->SignIn(user, pw);
        std::fill(pw.begin(), pw.end(), '\0');
        reply = ok("{\"state\":\"pending\"}");
    } else if (cmd == "ra.logout") {
        d->c->SignOut();
        reply = ok("{\"state\":\"signed_out\"}");
    } else if (cmd == "ra.status") {
        d->next_pub = 0;
        d->Publish(Secs());
        reply = ok(StatusJson());
    } else {
        reply = "{\"v\":1,\"id\":" + std::to_string(id) + ",\"ok\":false,\"error\":\"unknown_cmd\"}";
    }
    return true;
}

} // namespace EternalOS
