// EternalOS quick overlay, Qt frontend (see eternalos_overlay.h).
#include "citra_qt/eternalos_overlay.h"

#include <condition_variable>
#include <cstdio>
#include <cstdlib>
#include <deque>
#include <filesystem>
#include <fstream>
#include <sstream>
#include <memory>
#include <set>
#include <mutex>
#include <thread>
#include <QApplication>
#include <QDateTime>
#include <QPixmap>
#include <QFont>
#include <QFontMetrics>
#include <QKeyEvent>
#include <QMouseEvent>
#include <QPainter>
#include <QPainterPath>
#include <QSvgRenderer>
#include <QTimer>
#include <QWidget>
#include "citra_qt/eternalos_overlay_icons.h"
#include "citra_qt/bootmanager.h"
#include "common/file_util.h"
#include "common/param_package.h"
#include "common/settings.h"
#include "core/cheats/cheat_base.h"
#include "core/cheats/cheats.h"
#include "core/core.h"
#include "core/eternalos/mini_json.h"
#include "core/eternalos/overlay_trigger.h"
#include "core/eternalos/overlay_model.h"
#include "core/eternalos/overlay_style.h"
#include "core/eternalos/title_guard.h"
#include "core/eternalos/sb_client.h"
#include "core/eternalos/switch_rows.h"
#include "core/hle/service/hbldr/hbldr.h"
#include "core/frontend/input.h"
#include "core/loader/loader.h"
#include "input_common/main.h"

namespace EternalOS {
namespace {

// ---- sysbridge: one worker thread so the GUI never blocks on the socket -------------------------------------------
class Worker {
public:
    Worker() : thread_([this] { Loop(); }) {}
    ~Worker() {
        {
            std::scoped_lock l{m_};
            stop_ = true;
        }
        cv_.notify_all();
        thread_.join();
    }
    void Post(std::function<void()> f) {
        {
            std::scoped_lock l{m_};
            q_.push_back(std::move(f));
        }
        cv_.notify_one();
    }

private:
    void Loop() {
        for (;;) {
            std::function<void()> f;
            {
                std::unique_lock l{m_};
                cv_.wait(l, [&] { return stop_ || !q_.empty(); });
                if (stop_)
                    return;
                f = std::move(q_.front());
                q_.pop_front();
            }
            f();
        }
    }
    std::mutex m_;
    std::condition_variable cv_;
    std::deque<std::function<void()>> q_;
    bool stop_ = false;
    std::thread thread_;
};

std::optional<JVal> Request(const std::string& line) {
    auto r = ParseJson(SbRoundTrip(line, 800));
    if (!r || !r->Bool("ok"))
        return std::nullopt;
    return r;
}

std::string Scalar(const JVal& v) {
    switch (v.t) {
    case JVal::T::Bool: return v.b ? "true" : "false";
    case JVal::T::Num: return std::to_string(static_cast<long long>(v.n));
    case JVal::T::Str: return v.s;
    default: return {};
    }
}

QColor C(Rgba c) { return QColor(c.r, c.g, c.b, c.a); }

QString IconSvg(const std::string& id, const QColor& colour) {
    for (const auto& i : kIcons)
        if (id == i.id)
            return QString::fromUtf8(i.svg).replace(QStringLiteral("currentColor"), colour.name());
    return {};
}

class Overlay;
Overlay* g_overlay = nullptr;

// ---- the window ---------------------------------------------------------------------------------------------------
enum class Role { Top, Bottom, Both };

struct Hit {
    enum Kind { Row, Minus, Plus, Page, Option, TabA, TabB } kind;
    int arg;
    QRectF rect; ///< design coordinates of the bottom screen
};

class OverlayWindow : public QWidget {
public:
    OverlayWindow(Overlay& o, QWidget* parent_top_level, Role role);
    void Place(QWidget* over);

protected:
    void paintEvent(QPaintEvent*) override;
    void mousePressEvent(QMouseEvent* e) override;

private:
    struct Region {
        QRectF dest;
        bool top;
        double scale;
        QPointF origin;
    };
    std::vector<Region> Regions() const;
    void DrawTop(QPainter& p, const Style& s, const Palette& pal);
    void DrawBottom(QPainter& p, const Style& s, const Palette& pal, std::vector<Hit>& hits);
    void Text(QPainter& p, const QString& t, QRectF r, int px, const QColor& c, int flags, bool title = false, int weight = QFont::Medium);
    void Icon(QPainter& p, const std::string& id, QRectF r, const QColor& c);
    void Pill(QPainter& p, QRectF r, double radius, const QColor& fill);
    Overlay& o_;
    Role role_;
    std::vector<Hit> hits_;
};

// ---- the overlay --------------------------------------------------------------------------------------------------
class Overlay {
public:
    explicit Overlay(OverlayHost h) : host(std::move(h)) {
        poll.setInterval(1000);
        QObject::connect(&poll, &QTimer::timeout, qApp, [this] { PollConfig(); });
        poll.start();
        pad.setInterval(30);
        QObject::connect(&pad, &QTimer::timeout, qApp, [this] { PollPads(); });
        toggle_poll.setInterval(150);
        QObject::connect(&toggle_poll, &QTimer::timeout, qApp, [this] { PollToggle(); });
        toggle_poll.start();
        PollConfig();
    }
    ~Overlay() { CloseWindows(); }

    OverlayHost host;
    OverlayModel model;
    RowSet base_rows;           ///< sysbridge's rows, before the per-open "Switch system" entry
    std::string cur_mode;       ///< mode.current: the running home ("hb" under the 3DS apps home)
    std::vector<Home> homes;    ///< homes.status
    ToggleWatcher watcher;
    bool open = false, dark = true;
    Worker worker;

    void Post(std::function<void()> gui) { QMetaObject::invokeMethod(qApp, std::move(gui), Qt::QueuedConnection); }

    // The overlay key arrives as sysbridge `overlay.toggle` (the system-key daemon); a rise of the `overlay.state` counter toggles us.
    void PollToggle() {
        worker.Post([this] {
            auto st = Request(R"({"id":4,"cmd":"overlay.state"})");
            if (!st || !st->Get("result"))
                return; // sysbridge unavailable or too old: no trigger
            const int64_t toggles = st->Get("result")->Int("toggles");
            Post([this, toggles] {
                if (watcher.Feed(toggles) > 0)
                    Toggle();
            });
        });
    }

    // sysbridge -> overlay.enabled, theme, rows
    void PollConfig() {
        worker.Post([this] {
            auto all = Request(R"({"id":1,"cmd":"settings.all"})");
            auto rows = model.Rows().empty() ? SbRoundTrip(R"({"id":3,"cmd":"overlay.rows"})", 800) : std::string();
            Post([this, all, rows] {
                if (!all)
                    return; // sysbridge unavailable: keep what we had
                if (const JVal* v = all->Get("result") ? all->Get("result")->Get("values") : nullptr) {
                    watcher.SetEnabled(v->Bool("overlay.enabled", true));
                    dark = v->Str("ui.appearance", "dark") != "light";
                    if (!watcher.Enabled() && open)
                        Close(); // turned off from Settings while open
                }
                if (!rows.empty())
                    if (auto rs = ParseRows(rows)) {
                        base_rows = *rs;
                        model.SetRows(std::move(*rs));
                    }
            });
        });
    }

    /// The rows with the "Switch system" entry the rule allows right now (docs/overlay.md): only at the Homebrew Launcher's own menu, never over an app.
    RowSet CurrentRows() const {
        RowSet rs = base_rows;
        ApplySwitchRow(rs, cur_mode, host.menu_in_front ? host.menu_in_front() : !Service::HBLDR::Chained(), homes);
        return rs;
    }

    /// The switch itself: a home that cannot tell menu from game saves a state first; if that fails the game goes on.
    void SwitchTo(const std::string& mode, bool save_first) {
        const bool plain = !mode.empty() && std::all_of(mode.begin(), mode.end(), [](char c) { return (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '_'; });
        if (!plain || (save_first && !(host.save_for_switch && host.save_for_switch()))) {
            Close();
            return;
        }
        worker.Post([this, line = R"({"id":1,"cmd":"mode.switch","mode":")" + mode + "\"}"] {
            auto r = ParseJson(SbRoundTrip(line, 5000));
            if (!r || !r->Bool("ok"))
                Post([this] { Close(); }); // refused (its files went away): back to what was running
        });
    }

    // refresh values shown on the rows (on open)
    void Refresh() {
        worker.Post([this] {
            auto all = Request(R"({"id":1,"cmd":"settings.all"})");
            auto wifi = Request(R"({"id":2,"cmd":"wifi.status"})");
            const std::string mode = SbRoundTrip(R"({"id":5,"cmd":"mode.current"})", 800);
            const std::string homes_reply = SbRoundTrip(R"({"id":6,"cmd":"homes.status"})", 800);
            Post([this, all, wifi, mode, homes_reply] {
                cur_mode = ParseCurrentMode(mode);
                homes = ParseHomes(homes_reply);
                if (open && !base_rows.rows.empty())
                    model.ReplaceRows(CurrentRows());
                if (all && all->Get("result") && all->Get("result")->Get("values"))
                    if (const JVal* vals = all->Get("result")->Get("values"))
                        for (size_t i = 0; i < vals->keys.size(); ++i)
                            model.SetValue(vals->keys[i], Scalar(vals->vals[i]));
                if (wifi && wifi->Get("result"))
                    model.SetValue("wifi.enable", wifi->Get("result")->Bool("enabled") ? "true" : "false");
                Repaint();
            });
        });
    }

    /// The state slots of the game (its own folder, else the emulator's list) and what blocks loading; the cheats and what blocks them.
    void RefreshStates() {
        std::vector<Slot> s;
        const std::string dir = host.states_dir ? host.states_dir() : std::string();
        if (!dir.empty()) {
            s = ListSlots(RealFs(), dir, [](long long t) {
                const QDateTime d = QDateTime::fromSecsSinceEpoch(t);
                return (d.date() == QDate::currentDate() ? QStringLiteral("Today ") + d.toString(QStringLiteral("HH:mm")) : d.toString(QStringLiteral("d MMM HH:mm"))).toStdString();
            }, host.naming ? host.naming() : Naming{});
        } else if (host.list_states) {
            s = host.list_states();
        }
        model.SetSlots(s);
        model.SetLoadBlock(host.load_blocked ? host.load_blocked() : std::string());
    }
    void RefreshCheats() {
        model.SetCheats(host.list_cheats ? host.list_cheats() : std::vector<CheatItem>{}, host.cheats_blocked ? host.cheats_blocked() : std::string());
    }

    void Open() {
        if (open || !host.game_running || !host.game_running() || model.Rows().empty())
            return;
        open = true;
        keys.o = this;
        keys.swallowed.clear();
        qApp->installEventFilter(&keys);
        host.pause(true);
        if (!base_rows.rows.empty())
            model.SetRows(CurrentRows());
        model.Reset();
        RefreshStates();
        RefreshCheats();
        QWidget* top = host.top_window();
        QWidget* bottom = host.bottom_window ? host.bottom_window() : nullptr;
        if (bottom) {
            windows.push_back(new OverlayWindow(*this, top->window(), Role::Top));
            windows.back()->Place(top);
            windows.push_back(new OverlayWindow(*this, bottom->window(), Role::Bottom));
            windows.back()->Place(bottom);
        } else {
            windows.push_back(new OverlayWindow(*this, top->window(), Role::Both));
            windows.back()->Place(top);
        }
        BindPads();
        pad.start();
        Refresh();
    }

    // A popup takes no keyboard focus, so keys are taken at the application while the overlay is open. A press is swallowed (the game
    // never sees it); the release of a key pressed before opening passes through, so nothing stays held in the game.
    struct KeyFilter : QObject {
        Overlay* o = nullptr;
        std::set<int> swallowed;
        bool eventFilter(QObject*, QEvent* e) override {
            if (e->type() == QEvent::KeyPress) {
                auto* k = static_cast<QKeyEvent*>(e);
                swallowed.insert(k->key());
                if (auto in = o->MapKey(k->key()))
                    o->Nav(*in);
                o->Repaint();
                return true;
            }
            if (e->type() == QEvent::KeyRelease)
                return swallowed.erase(static_cast<QKeyEvent*>(e)->key()) > 0;
            return false;
        }
    } keys;

    void Close() {
        if (!open)
            return;
        open = false;
        qApp->removeEventFilter(&keys);
        pad.stop();
        pads.clear();
        CloseWindows();
        host.pause(false);
    }

    void Toggle() { open ? Close() : Open(); }

    void Repaint() {
        for (auto* w : windows)
            w->update();
    }

    // model effects -> sysbridge / emulator
    void Run(const std::vector<Effect>& effects) {
        for (const auto& e : effects) {
            switch (e.type) {
            case Effect::Type::SetKey: {
                const std::string line = R"({"id":1,"cmd":"settings.set","key":")" + e.key + R"(","value":)" + e.json + "}";
                worker.Post([line] { SbRoundTrip(line, 800); });
                if (e.key == "ui.appearance") {
                    dark = e.json != "\"light\"";
                }
                break;
            }
            case Effect::Type::SbCmd: {
                std::string line = R"({"id":1,"cmd":")" + e.cmd + "\"";
                if (!e.arg.empty())
                    line += ",\"" + e.arg + "\":" + e.json;
                worker.Post([line = line + "}"] { SbRoundTrip(line, 5000); });
                break;
            }
            case Effect::Type::Native:
                if (e.id == "state.save" && host.save_state) {
                    host.save_state(e.slot);
                    if (host.save_thumb)
                        host.save_thumb(e.slot);
                    for (const int ms : {400, 1500}) // the emulator writes the state (and the capture its picture) a little later
                        QTimer::singleShot(ms, qApp, [this] { RefreshStates(); Repaint(); });
                } else if (e.id == "state.delete" && host.delete_state) {
                    host.delete_state(e.slot);
                    RefreshStates();
                } else if (e.id == "cheat.toggle" && host.set_cheat) {
                    host.set_cheat(e.slot - 1, e.json == "true");
                } else if (e.id == "state.load" && host.load_state) {
                    host.load_state(e.slot);
                } else if (e.id == "fast.forward" && host.fast_forward) {
                    host.fast_forward(e.json == "true");
                } else if (e.id == "screenshot" && host.screenshot) {
                    host.screenshot();
                } else if (e.id == "switch.system") {
                    SwitchTo(e.json, e.arg == "save");
                    return;
                } else if (e.id == "home.return") {
                    Close();
                    if (host.return_home)
                        host.return_home();
                    return;
                }
                break;
            case Effect::Type::Close:
                Close();
                return;
            }
        }
        Repaint();
    }

    void Nav(Input in) {
        if (open)
            Run(model.Press(in));
    }

    std::optional<Input> MapKey(int key) const {
        for (const auto& [k, i] : keymap)
            if (k == key)
                return i;
        switch (key) {
        case Qt::Key_Up: return Input::Up;
        case Qt::Key_Down: return Input::Down;
        case Qt::Key_Left: return Input::Left;
        case Qt::Key_Right: return Input::Right;
        case Qt::Key_Return:
        case Qt::Key_Enter: return Input::A;
        case Qt::Key_Escape:
        case Qt::Key_Backspace: return Input::B;
        }
        return std::nullopt;
    }

    std::vector<OverlayWindow*> windows;
    std::vector<std::pair<int, Input>> keymap;
    QTimer poll, pad, toggle_poll;

private:
    struct Pad {
        std::unique_ptr<::Input::ButtonDevice> dev;
        Input in;
        bool armed = false, was = false;
    };
    std::vector<Pad> pads;

    void CloseWindows() {
        for (auto* w : windows) {
            w->hide();
            w->deleteLater();
        }
        windows.clear();
    }
    void BindPads() {
        pads.clear();
        keymap.clear();
        const std::pair<int, Input> map[] = {{Settings::NativeButton::A, Input::A}, {Settings::NativeButton::B, Input::B},
                                             {Settings::NativeButton::Up, Input::Up}, {Settings::NativeButton::Down, Input::Down},
                                             {Settings::NativeButton::Left, Input::Left}, {Settings::NativeButton::Right, Input::Right}};
        for (const auto& [btn, in] : map) {
            const std::string& cfgstr = Settings::values.current_input_profile.buttons[btn];
            Common::ParamPackage pp(cfgstr);
            if (pp.Get("engine", "") == "keyboard") {
                keymap.emplace_back(pp.Get("code", 0), in); // the user's own keyboard bindings navigate too
                continue;
            }
            Pad p;
            p.dev = ::Input::CreateDevice<::Input::ButtonDevice>(cfgstr);
            p.in = in;
            if (p.dev)
                pads.push_back(std::move(p));
        }
    }
    // controller buttons: a button held when the overlay opened has to be let go once before it counts
    void PollPads() {
        for (auto& p : pads) {
            const bool now = p.dev->GetStatus();
            if (!now)
                p.armed = true;
            if (p.armed && now && !p.was)
                Nav(p.in);
            p.was = now;
        }
    }
};

// ---- window implementation ----------------------------------------------------------------------------------------
OverlayWindow::OverlayWindow(Overlay& o, QWidget* parent_top_level, Role role)
    // A tooltip-type child is an xdg_popup on Wayland. A transient xdg_toplevel never got a configure from cage (WAYLAND_DEBUG on the VM:
    // surface committed, no reply, nothing ever drawn); a popup is placed by the compositor on top of its parent in any compositor.
    : QWidget(parent_top_level, Qt::ToolTip | Qt::FramelessWindowHint), o_(o), role_(role) {
    setAttribute(Qt::WA_TranslucentBackground);
    setAttribute(Qt::WA_ShowWithoutActivating, true);
    setWindowTitle(QStringLiteral("EternalOS quick overlay"));
}

void OverlayWindow::Place(QWidget* over) {
    QWidget* tl = over->window();
    resize(tl->size());
    move(tl->mapToGlobal(QPoint(0, 0)));
    show();
    raise();
}

std::vector<OverlayWindow::Region> OverlayWindow::Regions() const {
    const Style& s = Style3ds();
    auto fit = [](QRectF area, int dw, int dh, bool top) {
        const double sc = std::min(area.width() / dw, area.height() / dh);
        const QPointF org(area.left() + (area.width() - dw * sc) / 2, area.top() + (area.height() - dh * sc) / 2);
        return Region{QRectF(org, QSizeF(dw * sc, dh * sc)), top, sc, org};
    };
    const QRectF all(0, 0, width(), height());
    if (role_ == Role::Top)
        return {fit(all, s.topW, s.topH, true)};
    if (role_ == Role::Bottom)
        return {fit(all, s.botW, s.botH, false)};
    const double half = height() / 2.0;
    return {fit(QRectF(0, 0, width(), half), s.topW, s.topH, true), fit(QRectF(0, half, width(), half), s.botW, s.botH, false)};
}

void OverlayWindow::Text(QPainter& p, const QString& t, QRectF r, int px, const QColor& c, int flags, bool title, int weight) {
    QFont f;
    f.setFamilies(QString::fromUtf8(title ? Style3ds().fontTitle : Style3ds().fontBody).split(QStringLiteral(", ")));
    f.setPixelSize(px);
    f.setWeight(static_cast<QFont::Weight>(weight));
    p.setFont(f);
    p.setPen(c);
    const QString text = flags & Qt::TextWordWrap
                             ? t
                             : QFontMetrics(f).elidedText(t, Qt::ElideRight, static_cast<int>(r.width()));
    p.drawText(r, flags, text);
}

void OverlayWindow::Icon(QPainter& p, const std::string& id, QRectF r, const QColor& c) {
    QSvgRenderer svg(IconSvg(id, c).toUtf8());
    if (svg.isValid())
        svg.render(&p, r);
}

void OverlayWindow::Pill(QPainter& p, QRectF r, double radius, const QColor& fill) {
    p.setPen(Qt::NoPen);
    p.setBrush(fill);
    p.drawRoundedRect(r, radius, radius);
}

void OverlayWindow::paintEvent(QPaintEvent*) {
    QPainter p(this);
    p.setRenderHints(QPainter::Antialiasing | QPainter::TextAntialiasing | QPainter::SmoothPixmapTransform);
    p.setCompositionMode(QPainter::CompositionMode_Source);
    p.fillRect(rect(), Qt::transparent);
    p.setCompositionMode(QPainter::CompositionMode_SourceOver);
    const Style& s = Style3ds();
    const Palette& pal = s.palette(o_.dark);
    p.fillRect(rect(), C(pal.shade));
    hits_.clear();
    for (const Region& r : Regions()) {
        p.save();
        p.translate(r.origin);
        p.scale(r.scale, r.scale);
        if (r.top)
            DrawTop(p, s, pal);
        else
            DrawBottom(p, s, pal, hits_);
        p.restore();
    }
}

// The thumbnail of the focused state slot, reloaded when the slot's file changes (the cache holds one picture).
QPixmap SlotThumb(const std::string& path, long long mtime) {
    static QString key;
    static QPixmap pix;
    const QString k = QString::fromStdString(path) + QLatin1Char('@') + QString::number(mtime);
    if (k != key) {
        key = k;
        pix = QPixmap(QString::fromStdString(path));
    }
    return pix;
}

void OverlayWindow::DrawTop(QPainter& p, const Style& s, const Palette& pal) {
    const auto& m = o_.model;
    const QRectF card(s.cardL, s.cardT, s.topW - s.cardL - s.cardR, s.topH - s.cardT - s.cardB);
    Pill(p, card, s.cardRadius, C(pal.bg));
    p.setPen(QPen(C(pal.line), 1));
    p.setBrush(Qt::NoBrush);
    p.drawRoundedRect(card, s.cardRadius, s.cardRadius);
    const QString title = m.GetMode() == OverlayModel::Mode::Rows || m.GetMode() == OverlayModel::Mode::Modal || !m.Active()
                              ? QStringLiteral("Quick Settings")
                              : QString::fromStdString(m.Active()->label);
    QFont tf;
    tf.setFamilies(QString::fromUtf8(s.fontTitle).split(QStringLiteral(", ")));
    tf.setPixelSize(s.titleSize);
    tf.setWeight(QFont::DemiBold);
    const double tw = QFontMetrics(tf).horizontalAdvance(title);
    const double markW = 28, total = markW + 6 + tw;
    const double ty = card.top() + 8;
    Icon(p, "mark", QRectF(card.center().x() - total / 2, ty, markW, markW), C(pal.icon));
    Text(p, title, QRectF(card.center().x() - total / 2 + markW + 6, ty, tw + 4, markW), s.titleSize, C(pal.ink), Qt::AlignVCenter | Qt::AlignLeft, true, QFont::DemiBold);
    const double ly = ty + markW + 8;
    p.setPen(QPen(C(pal.line), 1));
    p.drawLine(QPointF(card.left() + 16, ly), QPointF(card.right() - 16, ly));
    const QRectF panel(card.left() + 8, ly + 8, card.width() - 16, card.bottom() - 8 - (ly + 8));
    Pill(p, panel, 12, C(pal.surface));
    QString body = QString::fromStdString(m.Describe());
    QString extra;
    if (const Row* r = m.GetMode() == OverlayModel::Mode::Rows ? (m.Selected() >= 0 ? &m.Rows()[m.Selected()] : nullptr) : nullptr) {
        if (r->kind == "slider")
            extra = QStringLiteral("Level %1 of %2").arg(m.Level(*r)).arg(r->steps);
    }
    if (m.GetMode() == OverlayModel::Mode::Choice && m.Active()) {
        const auto& r = *m.Active();
        extra = QStringLiteral("Current setting: %1").arg(QString::fromStdString(m.ValueText(r)));
    }
    QPixmap thumb;
    if (m.GetMode() == OverlayModel::Mode::Slots && m.Selected() >= 0 && m.Selected() < static_cast<int>(m.Slots().size()) && !m.Slots()[m.Selected()].thumb.empty())
        thumb = SlotThumb(m.Slots()[m.Selected()].thumb, m.Slots()[m.Selected()].mtime);
    if (!thumb.isNull()) { // the slot's picture above its time
        const QRectF area = panel.adjusted(10, 6, -10, -34);
        const QSizeF sz = QSizeF(thumb.size()).scaled(area.size(), Qt::KeepAspectRatio);
        p.drawPixmap(QRectF(area.center().x() - sz.width() / 2, area.top(), sz.width(), sz.height()), thumb, QRectF(thumb.rect()));
        extra = QString::fromStdString(m.Describe());
        body = QString();
    }
    const QRectF body_r = panel.adjusted(10, 6, -10, extra.isEmpty() ? -6 : -26);
    Text(p, body, body_r, s.bodySize, C(pal.ink), Qt::AlignCenter | Qt::TextWordWrap, false, QFont::Normal);
    if (!extra.isEmpty())
        Text(p, extra, QRectF(panel.left(), panel.bottom() - 26, panel.width(), 20), 13, C(pal.accentInk), Qt::AlignCenter, false, QFont::DemiBold);
    const QString hint = QString::fromUtf8("Paused \xC2\xB7 Hold HOME or B to resume");
    QFont hf;
    hf.setFamilies(QString::fromUtf8(s.fontBody).split(QStringLiteral(", ")));
    hf.setPixelSize(s.hintSize);
    const double hw = QFontMetrics(hf).horizontalAdvance(hint) + 24;
    const QRectF pill((s.topW - hw) / 2, s.topH - s.hintBottom - s.hintH + 4, hw, s.hintH);
    Pill(p, pill, s.hintH / 2.0, C(pal.hintBg));
    Text(p, hint, pill, s.hintSize, C(pal.hintInk), Qt::AlignCenter);
}

void OverlayWindow::DrawBottom(QPainter& p, const Style& s, const Palette& pal, std::vector<Hit>& hits) {
    const auto& m = o_.model;
    using Mode = OverlayModel::Mode;
    const QRectF sheet(s.sheetInset, s.sheetInset, s.botW - 2 * s.sheetInset, s.botH - s.sheetInset + s.sheetRadius);
    Pill(p, sheet, s.sheetRadius, C(pal.bg));
    p.setPen(QPen(C(pal.line), 1));
    p.setBrush(Qt::NoBrush);
    p.drawRoundedRect(sheet, s.sheetRadius, s.sheetRadius);
    auto focusRing = [&](QRectF r, double rad) {
        p.setBrush(Qt::NoBrush);
        p.setPen(QPen(C(pal.glow), 6));
        p.drawRoundedRect(r.adjusted(-2, -2, 2, 2), rad + 2, rad + 2);
        p.setPen(QPen(C(pal.bg), 2));
        p.drawRoundedRect(r.adjusted(-1, -1, 1, 1), rad + 1, rad + 1);
        p.setPen(QPen(C(pal.focus), s.focusRing));
        p.drawRoundedRect(r.adjusted(-3, -3, 3, 3), rad + 3, rad + 3);
    };
    auto rowLabel = [&](const Row& r, QRectF box, bool dim, bool onViolet) {
        const QColor ink = onViolet ? C(pal.onViolet) : dim ? C(pal.inkDim) : C(pal.ink);
        Icon(p, r.icon, QRectF(box.left() + 10, box.center().y() - 10, 20, 20), onViolet ? C(pal.onViolet) : dim ? C(pal.inkDim) : C(pal.icon));
        return ink;
    };
    const double x = s.rowX, w = s.rowW;
    double y = s.rowsY;
    if (m.GetMode() == Mode::Modal) {
        Text(p, QString::fromStdString(m.ModalText()), QRectF(x, 50, w, 110), 17, C(pal.ink), Qt::AlignCenter | Qt::TextWordWrap, false, QFont::Medium);
    } else if (m.GetMode() == Mode::Choice || m.GetMode() == Mode::Slots || m.GetMode() == Mode::Cheats) {
        const Row& r = *m.Active();
        Text(p, QString::fromStdString(r.label), QRectF(x, 12, w, 22), 15, C(pal.inkSoft), Qt::AlignCenter, false, QFont::DemiBold);
        const bool cheats = m.GetMode() == Mode::Cheats;
        const int total = m.GetMode() == Mode::Slots ? OverlayModel::kSlots : cheats ? static_cast<int>(m.Cheats().size()) : static_cast<int>(r.choices.size());
        const int n = cheats ? std::min(total, 5) : total, first = cheats ? m.CheatsTop(5) : 0; // a long cheat list scrolls with the selection
        const double oh = n > 4 ? 26 : s.pillH, gap = n > 4 ? 6 : s.pillGap;
        p.setPen(Qt::NoPen);
        Pill(p, QRectF(x - 6, y - 6, w + 12, n * oh + (n - 1) * gap + 12), 14, C(pal.surface));
        for (int k = 0; k < n; ++k) {
            const int i = first + k;
            const QRectF b(x + 4, y + k * (oh + gap), w - 8, oh);
            const bool chosen = i == m.Selected();
            Pill(p, b, 11, chosen ? C(pal.violet) : C(pal.surface2));
            QString label = m.GetMode() == Mode::Slots
                                ? QStringLiteral("State %1 \u00B7 %2").arg(i + 1).arg(m.Slots()[i].used ? QString::fromStdString(m.Slots()[i].when) : QStringLiteral("Empty"))
                                : cheats ? QStringLiteral("%1  %2").arg(m.Cheats()[i].on ? QStringLiteral("ON ") : QStringLiteral("OFF")).arg(QString::fromStdString(m.Cheats()[i].name))
                                         : QString::fromStdString(r.choices[i].label);
            const bool grey = m.GetMode() == Mode::Choice && r.choices[i].disabled; // a home without its files
            Text(p, label, b, s.rowFont + 2, grey ? C(pal.inkDim) : chosen ? C(pal.onViolet) : C(pal.inkSoft), Qt::AlignCenter, false, chosen ? QFont::DemiBold : QFont::Medium);
            hits.push_back({Hit::Option, i, b});
        }
    } else {
        const int pages = m.PageCount();
        const double dots_w = pages * s.dotSize + (pages - 1) * 6;
        for (int i = 0; i < pages; ++i) {
            const QRectF d((s.botW - dots_w) / 2 + i * (s.dotSize + 6), s.dotsY + s.sheetInset, s.dotSize, s.dotSize);
            Pill(p, d, s.dotSize / 2.0, i == m.Page() ? C(pal.violet) : C(pal.surface2));
            Text(p, QString::number(i + 1), d, 11, i == m.Page() ? C(pal.onViolet) : C(pal.inkSoft), Qt::AlignCenter, false, QFont::DemiBold);
            hits.push_back({Hit::Page, i, d.adjusted(-3, -3, 3, 3)});
        }
        const auto pr = m.PageRows();
        for (size_t pos = 0; pos < pr.size(); ++pos) {
            const int idx = pr[pos];
            const Row& r = m.Rows()[idx];
            const bool dim = !m.Disabled(r).empty(), focus = static_cast<int>(pos) == m.Focus();
            if (r.kind == "primary") {
                const QRectF b(x, y, w, s.primaryH);
                Pill(p, b, s.primaryRadius, C(pal.violet));
                Icon(p, r.icon, QRectF(b.center().x() - 60, b.center().y() - 11, 22, 22), C(pal.onViolet));
                Text(p, QString::fromStdString(r.label), b.adjusted(24, 0, 0, 0), s.primaryFont, C(pal.onViolet), Qt::AlignCenter, true, QFont::DemiBold);
                if (focus)
                    focusRing(b, s.primaryRadius);
                hits.push_back({Hit::Row, idx, b});
                y += s.primaryH + s.primaryGap;
            } else if (r.kind == "slider") {
                const QRectF b(x, y, w, s.sliderH);
                Pill(p, b, 11, C(pal.surface));
                const QColor ink = rowLabel(r, b, dim, false);
                Text(p, QString::fromStdString(r.label), QRectF(b.left() + 36, b.top(), 120, b.height()), s.rowFont, ink, Qt::AlignVCenter | Qt::AlignLeft);
                const double barsW = 5 * s.barW + 4 * 3, minusX = b.right() - 14 - barsW - 12 - 20 - 6;
                const double gap = std::min(3.0, barsW / (2 * r.steps));
                const double barW = (barsW - (r.steps - 1) * gap) / r.steps;
                const QRectF minus(minusX, b.center().y() - 10, 20, 20), plus(b.right() - 30, b.center().y() - 10, 20, 20);
                for (const auto& [rc, ch] : {std::pair{minus, QStringLiteral("\u2212")}, {plus, QStringLiteral("+")}})
                    Text(p, ch, rc, 18, C(pal.accentInk), Qt::AlignCenter, false, QFont::Bold);
                const int level = m.Level(r);
                for (int k = 1; k <= r.steps; ++k) {
                    const QRectF bar(minus.right() + 8 + (k - 1) * (barW + gap), b.center().y() - s.barH / 2.0, barW, s.barH);
                    Pill(p, bar, std::min(3.0, barW / 2), k <= level ? C(pal.violet) : C(pal.surface3));
                }
                if (focus)
                    focusRing(b, 11);
                hits.push_back({Hit::Row, idx, b});
                hits.push_back({Hit::Minus, idx, minus.adjusted(-6, -6, 4, 6)});
                hits.push_back({Hit::Plus, idx, plus.adjusted(-4, -6, 6, 6)});
                y += s.sliderH + s.sliderGap;
            } else {
                const QRectF b(x, y, w, s.pillH);
                Pill(p, b, s.pillRadius, C(pal.surface));
                const QColor ink = rowLabel(r, b, dim, false);
                Text(p, QString::fromStdString(r.label), QRectF(b.left() + 36, b.top(), w - 120, b.height()), s.rowFont, ink, Qt::AlignVCenter | Qt::AlignLeft);
                const std::string v = dim ? "None" : m.ValueText(r);
                if (!v.empty())
                    Text(p, QString::fromStdString(v), QRectF(b.right() - 90, b.top(), 78, b.height()), s.valueFont, dim ? C(pal.inkDim) : C(pal.accentInk),
                         Qt::AlignVCenter | Qt::AlignRight, false, QFont::DemiBold);
                if (focus)
                    focusRing(b, s.pillRadius);
                hits.push_back({Hit::Row, idx, b});
                y += s.pillH + s.pillGap;
            }
        }
    }
    // the button tabs along the bottom edge
    const bool cancellable = m.GetMode() == Mode::Choice || m.GetMode() == Mode::Slots || m.GetMode() == Mode::Cheats || (m.GetMode() == Mode::Modal && m.ModalCancellable());
    struct Tab { QString key, label; bool right; Hit::Kind kind; };
    std::vector<Tab> tabs;
    if (m.GetMode() == Mode::Rows)
        tabs.push_back({QStringLiteral("B"), QStringLiteral("Resume"), true, Hit::TabB});
    else {
        if (cancellable)
            tabs.push_back({QStringLiteral("B"), QStringLiteral("Cancel"), false, Hit::TabB});
        tabs.push_back({QStringLiteral("A"), m.GetMode() == Mode::Cheats ? QStringLiteral("Toggle") : QStringLiteral("OK"), true, Hit::TabA});
    }
    for (const Tab& t : tabs) {
        const double tw = 104;
        const QRectF b(t.right ? s.botW - s.sheetInset - tw : s.sheetInset, s.botH - s.tabH, tw, s.tabH);
        QPainterPath path;
        path.addRoundedRect(b.adjusted(0, 0, 0, s.tabH), 14, 14);
        p.fillPath(path, C(pal.tab));
        const QRectF key(b.left() + 14, b.center().y() - 8, 16, 16);
        p.setPen(QPen(C(pal.icon), 1.5));
        p.setBrush(Qt::NoBrush);
        p.drawEllipse(key);
        Text(p, t.key, key, 10, C(pal.icon), Qt::AlignCenter, false, QFont::Bold);
        Text(p, t.label, QRectF(key.right() + 8, b.top(), tw - 40, b.height() - 2), s.tabFont, C(pal.tabInk), Qt::AlignVCenter | Qt::AlignLeft);
        hits.push_back({t.kind, 0, b});
    }
}

void OverlayWindow::mousePressEvent(QMouseEvent* e) {
    for (const Region& r : Regions()) {
        if (r.top || !r.dest.contains(e->position()))
            continue;
        const QPointF d((e->position().x() - r.origin.x()) / r.scale, (e->position().y() - r.origin.y()) / r.scale);
        // later hits sit on top of earlier ones (slider +/- over its row)
        for (auto it = hits_.rbegin(); it != hits_.rend(); ++it) {
            if (!it->rect.contains(d))
                continue;
            auto& m = o_.model;
            switch (it->kind) {
            case Hit::Row: o_.Run(m.TapRow(it->arg)); break;
            case Hit::Minus: o_.Run(m.TapRow(it->arg, -1)); break;
            case Hit::Plus: o_.Run(m.TapRow(it->arg, +1)); break;
            case Hit::Page: m.TapPage(it->arg); break;
            case Hit::Option: {
                const bool again = m.GetMode() == OverlayModel::Mode::Cheats && m.Selected() == it->arg; // a second tap on a cheat switches it
                m.TapOption(it->arg);
                if (again)
                    o_.Run(m.Press(Input::A));
                break;
            }
            case Hit::TabA: o_.Run(m.Press(Input::A)); break;
            case Hit::TabB: o_.Run(m.Press(Input::B)); break;
            }
            o_.Repaint();
            return;
        }
    }
}

} // namespace

namespace {
// ---- save-state slots per game and cheats, on Azahar's own engines (core/eternalos/states_cheats.h; docs/overlay.md "States and cheats").
// Layout: <root>/states/3ds/<title id>/ holds Core's own <TID>.NN.cst files (Core and the sleep keeper only get their StatesDir pointed here, nothing
// else changes), <root>/cheats/3ds/<title id>.txt is Azahar's Gateway file (Core reads it itself: CheatsDir points there).
std::string AzRoot() {
    const char* e = std::getenv("ETERNALOS_STORAGE_DIR");
    return e && *e ? e : "/storage/eternalos";
}
std::string AzTid() {   // never touches the app loader while no title runs (title_guard.h)
    auto& sys = Core::System::GetInstance();
    return RunningTitleHex([&sys] { return sys.IsPoweredOn(); }, [&sys](u64& pid) {
        return sys.GetAppLoader().ReadProgramId(pid) == Loader::ResultStatus::Success;
    });
}
std::string AzStatesDir() { return StatesDir(AzRoot(), "3ds", AzTid()); }

std::vector<CheatItem> AzCheats() {
    std::vector<CheatItem> out;
    for (const auto& c : Core::System::GetInstance().CheatEngine().GetCheats())
        out.push_back({c->GetName(), c->IsEnabled()});
    return out;
}

/// The titles's saved toggles replace the file's own flags (the file is the user's and is never written by us).
void AzApplyToggles(const std::string& tid) {
    std::ifstream f(EnabledPath(AzRoot(), "3ds", tid), std::ios::binary);
    if (!f)
        return;
    std::stringstream ss;
    ss << f.rdbuf();
    const std::set<std::string> saved = ParseEnabled(ss.str());
    auto items = AzCheats();
    ApplyEnabled(items, &saved);
    const auto cheats = Core::System::GetInstance().CheatEngine().GetCheats();
    for (size_t i = 0; i < cheats.size() && i < items.size(); ++i)
        cheats[i]->SetEnabled(items[i].on);
}

/// Called every 100 ms on the GUI thread: when a new title runs, its state folder becomes Core's StatesDir (before the sleep keeper's 500 ms poll
/// can save) and its saved cheat toggles apply.
void AzSync() {
    static std::string cur;
    const std::string tid = AzTid();
    if (tid.empty() || tid == cur)
        return;
    cur = tid;
    if (const std::string dir = AzStatesDir(); !dir.empty() && FileUtil::CreateFullPath(dir + "/"))
        FileUtil::UpdateUserPath(FileUtil::UserPath::StatesDir, dir);
    AzApplyToggles(tid);
}

void FillAzahar(OverlayHost& h) {
    // cheats: the user's files live on the card; Core loads <CheatsDir><TID>.txt itself at boot
    const std::string cdir = AzRoot() + "/cheats/3ds";
    if (FileUtil::CreateFullPath(cdir + "/"))
        FileUtil::UpdateUserPath(FileUtil::UserPath::CheatsDir, cdir);
    h.states_dir = AzStatesDir;
    h.naming = [] { return AzaharNaming(AzTid()); };
    h.delete_state = [](int slot) {
        const std::string tid = AzTid();
        DeleteSlot(RealFs(), AzRoot(), "3ds", tid, slot, AzaharNaming(tid));
    };
    h.save_thumb = [top = h.top_window](int slot) {
        auto* w = top ? dynamic_cast<GRenderWindow*>(top()) : nullptr;
        const std::string p = ThumbPath(AzStatesDir(), slot, AzaharNaming(AzTid()));
        if (!w || p.empty())
            return;
        w->CaptureScreenshot(1, QString::fromStdString(p));
        Core::System::GetInstance().frame_limiter.AdvanceFrame(); // the capture is taken from the next frame
    };
    h.list_cheats = AzCheats;
    h.cheats_blocked = [] { return CheatsBlockedReason(false, false); }; // no RetroAchievements in Azahar
    h.set_cheat = [](int i, bool on) {
        const auto cheats = Core::System::GetInstance().CheatEngine().GetCheats();
        const std::string tid = AzTid();
        if (i < 0 || i >= static_cast<int>(cheats.size()) || tid.empty())
            return;
        cheats[i]->SetEnabled(on);
        const std::string p = EnabledPath(AzRoot(), "3ds", tid);
        if (p.empty())
            return;
        std::error_code ec;
        std::filesystem::create_directories(std::filesystem::path(p).parent_path(), ec);
        std::ofstream(p, std::ios::binary | std::ios::trunc) << FormatEnabled(AzCheats());
    };
    auto* t = new QTimer(qApp);
    QObject::connect(t, &QTimer::timeout, qApp, [] { AzSync(); });
    t->start(100);
}
} // namespace

void InstallQuickOverlay(OverlayHost host) {
    if (!g_overlay) {
        FillAzahar(host);
        g_overlay = new Overlay(std::move(host)); // lives as long as the process
    }
}

} // namespace EternalOS
