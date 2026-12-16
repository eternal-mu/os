// ds-os quick overlay, Qt frontend (see eternalos_overlay.h).
#include "citra_qt/eternalos_overlay.h"

#include <condition_variable>
#include <deque>
#include <memory>
#include <mutex>
#include <thread>
#include <QApplication>
#include <QFont>
#include <QFontMetrics>
#include <QKeyEvent>
#include <QKeySequence>
#include <QMouseEvent>
#include <QPainter>
#include <QPainterPath>
#include <QSvgRenderer>
#include <QTimer>
#include <QWidget>
#include "citra_qt/eternalos_overlay_icons.h"
#include "common/param_package.h"
#include "common/settings.h"
#include "core/eternalos/mini_json.h"
#include "core/eternalos/overlay_chord.h"
#include "core/eternalos/overlay_model.h"
#include "core/eternalos/overlay_style.h"
#include "core/eternalos/sb_client.h"
#include "core/frontend/input.h"
#include "input_common/keyboard.h"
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

std::string ChordLabel(const std::vector<std::string>& chord) {
    std::string out;
    for (const auto& t : chord) {
        std::string n = t.rfind("pad:", 0) == 0 ? t.substr(4) : t;
        if (!n.empty())
            n[0] = static_cast<char>(std::toupper(static_cast<unsigned char>(n[0])));
        if (n.size() > 1 && n[0] == 'F' && std::isdigit(static_cast<unsigned char>(n[1])))
            n = "F" + n.substr(1);
        out += (out.empty() ? "" : " + ") + n;
    }
    return out;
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
    void keyPressEvent(QKeyEvent* e) override;
    void keyReleaseEvent(QKeyEvent* e) override;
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
        PollConfig();
    }
    ~Overlay() { CloseWindows(); }

    OverlayHost host;
    OverlayModel model;
    ChordMatcher chord;
    ChordConfig cfg;
    bool open = false, dark = true;
    Worker worker;

    void Post(std::function<void()> gui) { QMetaObject::invokeMethod(qApp, std::move(gui), Qt::QueuedConnection); }

    // sysbridge -> chord config, rows, theme
    void PollConfig() {
        worker.Post([this] {
            auto all = Request(R"({"id":1,"cmd":"settings.all"})");
            auto res = Request(R"({"id":2,"cmd":"profile.reserved_keys"})");
            auto rows = model.Rows().empty() ? SbRoundTrip(R"({"id":3,"cmd":"overlay.rows"})", 800) : std::string();
            Post([this, all, res, rows] {
                if (!all)
                    return; // sysbridge unavailable: keep what we had
                const JVal* v = all->Get("result") ? all->Get("result")->Get("values") : nullptr;
                ChordConfig n = cfg;
                if (v) {
                    n.enabled = v->Bool("overlay.enabled", true);
                    n.hotkey = v->Str("overlay.hotkey", "default");
                    dark = v->Str("ui.appearance", "dark") != "light";
                }
                if (res && res->Get("result") && res->Get("result")->Get("keys")) {
                    n.reserved.clear();
                    for (const auto& k : res->Get("result")->Get("keys")->a)
                        if (k.t == JVal::T::Str && k.s != "default")
                            n.reserved.push_back(k.s);
                }
                if (n.enabled != cfg.enabled || n.hotkey != cfg.hotkey || n.reserved != cfg.reserved || chord.Chord().empty()) {
                    cfg = n;
                    chord.Configure(cfg); // re-read both keys
                }
                if (!rows.empty())
                    if (auto rs = ParseRows(rows))
                        model.SetRows(std::move(*rs));
            });
        });
    }

    // refresh values shown on the rows (on open)
    void Refresh() {
        worker.Post([this] {
            auto all = Request(R"({"id":1,"cmd":"settings.all"})");
            auto wifi = Request(R"({"id":2,"cmd":"wifi.status"})");
            Post([this, all, wifi] {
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

    void Open() {
        if (open || !host.game_running || !host.game_running() || model.Rows().empty())
            return;
        open = true;
        host.pause(true);
        model.Reset();
        model.SetSlots(host.list_states());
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

    void Close() {
        if (!open)
            return;
        open = false;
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
                    QTimer::singleShot(400, qApp, [this] { model.SetSlots(host.list_states()); Repaint(); });
                } else if (e.id == "state.load" && host.load_state) {
                    host.load_state(e.slot);
                } else if (e.id == "fast.forward" && host.fast_forward) {
                    host.fast_forward(e.json == "true");
                } else if (e.id == "screenshot" && host.screenshot) {
                    host.screenshot();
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

    // keys from a window of ours (or from a game window while the overlay is closed)
    bool Key(int qt_key, bool pressed, bool auto_repeat) {
        const std::string tok = QKeySequence(qt_key).toString(QKeySequence::PortableText).toLower().toStdString();
        const auto r = chord.OnKey(tok, pressed);
        if (r == ChordMatcher::Result::Fired && !auto_repeat)
            Toggle();
        return r != ChordMatcher::Result::Ignored;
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
    QTimer poll, pad;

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
    : QWidget(parent_top_level, Qt::Window | Qt::FramelessWindowHint | Qt::WindowStaysOnTopHint), o_(o), role_(role) {
    setAttribute(Qt::WA_TranslucentBackground);
    setAttribute(Qt::WA_ShowWithoutActivating, false);
    setWindowTitle(QStringLiteral("ds-os quick overlay"));
    setFocusPolicy(Qt::StrongFocus);
}

void OverlayWindow::Place(QWidget* over) {
    QWidget* tl = over->window();
    resize(tl->size());
    move(tl->mapToGlobal(QPoint(0, 0)));
    show();
    raise();
    activateWindow();
    setFocus();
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
    p.drawText(r, flags, QFontMetrics(f).elidedText(t, Qt::ElideRight, static_cast<int>(r.width())));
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
    const QRectF body_r = panel.adjusted(10, 6, -10, extra.isEmpty() ? -6 : -26);
    Text(p, body, body_r, s.bodySize, C(pal.ink), Qt::AlignCenter | Qt::TextWordWrap, false, QFont::Normal);
    if (!extra.isEmpty())
        Text(p, extra, QRectF(panel.left(), panel.bottom() - 26, panel.width(), 20), 13, C(pal.accentInk), Qt::AlignCenter, false, QFont::DemiBold);
    const QString hint = QStringLiteral("Paused \xC2\xB7 %1 or B to resume").arg(QString::fromStdString(ChordLabel(o_.chord.Chord())));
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
    } else if (m.GetMode() == Mode::Choice || m.GetMode() == Mode::Slots) {
        const Row& r = *m.Active();
        Text(p, QString::fromStdString(r.label), QRectF(x, 12, w, 22), 15, C(pal.inkSoft), Qt::AlignCenter, false, QFont::DemiBold);
        const int n = m.GetMode() == Mode::Slots ? OverlayModel::kSlots : static_cast<int>(r.choices.size());
        const double oh = n > 4 ? 26 : s.pillH, gap = n > 4 ? 6 : s.pillGap;
        p.setPen(Qt::NoPen);
        Pill(p, QRectF(x - 6, y - 6, w + 12, n * oh + (n - 1) * gap + 12), 14, C(pal.surface));
        for (int i = 0; i < n; ++i) {
            const QRectF b(x + 4, y + i * (oh + gap), w - 8, oh);
            const bool chosen = i == m.Selected();
            Pill(p, b, 11, chosen ? C(pal.violet) : C(pal.surface2));
            QString label = m.GetMode() == Mode::Slots
                                ? QStringLiteral("Slot %1 \xC2\xB7 %2").arg(i + 1).arg(m.Slots()[i].used ? QString::fromStdString(m.Slots()[i].when) : QStringLiteral("Empty"))
                                : QString::fromStdString(r.choices[i].label);
            Text(p, label, b, s.rowFont + 2, chosen ? C(pal.onViolet) : C(pal.inkSoft), Qt::AlignCenter, false, chosen ? QFont::DemiBold : QFont::Medium);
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
                const QRectF minus(minusX, b.center().y() - 10, 20, 20), plus(b.right() - 30, b.center().y() - 10, 20, 20);
                for (const auto& [rc, ch] : {std::pair{minus, QStringLiteral("\xE2\x88\x92")}, {plus, QStringLiteral("+")}})
                    Text(p, ch, rc, 18, C(pal.accentInk), Qt::AlignCenter, false, QFont::Bold);
                const int level = m.Level(r);
                for (int k = 1; k <= r.steps; ++k) {
                    const QRectF bar(minus.right() + 8 + (k - 1) * (s.barW + 3), b.center().y() - s.barH / 2.0, s.barW, s.barH);
                    Pill(p, bar, 3, k <= level ? C(pal.violet) : C(pal.surface3));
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
    const bool cancellable = m.GetMode() == Mode::Choice || m.GetMode() == Mode::Slots || (m.GetMode() == Mode::Modal && m.ModalCancellable());
    struct Tab { QString key, label; bool right; Hit::Kind kind; };
    std::vector<Tab> tabs;
    if (m.GetMode() == Mode::Rows)
        tabs.push_back({QStringLiteral("B"), QStringLiteral("Resume"), true, Hit::TabB});
    else {
        if (cancellable)
            tabs.push_back({QStringLiteral("B"), QStringLiteral("Cancel"), false, Hit::TabB});
        tabs.push_back({QStringLiteral("A"), QStringLiteral("OK"), true, Hit::TabA});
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
            case Hit::Option: m.TapOption(it->arg); break;
            case Hit::TabA: o_.Run(m.Press(Input::A)); break;
            case Hit::TabB: o_.Run(m.Press(Input::B)); break;
            }
            o_.Repaint();
            return;
        }
    }
}

void OverlayWindow::keyPressEvent(QKeyEvent* e) {
    if (o_.Key(e->key(), true, e->isAutoRepeat()))
        return;
    if (auto in = o_.MapKey(e->key()))
        o_.Nav(*in);
    o_.Repaint();
}

void OverlayWindow::keyReleaseEvent(QKeyEvent* e) {
    if (o_.Key(e->key(), false, false))
        return;
    // the game never saw the release of a key let go while the overlay had the focus: clear it so nothing stays pressed on resume
    InputCommon::GetKeyboard()->ReleaseKey(e->key());
}

} // namespace

void InstallQuickOverlay(OverlayHost host) {
    if (!g_overlay)
        g_overlay = new Overlay(std::move(host)); // lives as long as the process
}

bool QuickOverlayKey(int qt_key, bool pressed, bool auto_repeat) {
    return g_overlay && g_overlay->Key(qt_key, pressed, auto_repeat);
}

} // namespace EternalOS
