// EternalOS first-boot client: a fullscreen Qt app that runs before Azahar (session script: stage/overlay/usr/local/bin/eternalos-azahar).
// Two windows (top 400x240, bottom 320x240 design pixels) when the compositor has two outputs, one stacked window otherwise.
// All logic lives in model.h; sysbridge does everything on the system (docs/firstboot.md).  usage: eternalos-firstboot wizard|install|missing
#include <QApplication>
#include <QDateTime>
#include <QFile>
#include <QFont>
#include <QFontMetrics>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QKeyEvent>
#include <QMouseEvent>
#include <QPainter>
#include <QPainterPath>
#include <QRadialGradient>
#include <QScreen>
#include <QSvgRenderer>
#include <QTimer>
#include <QWidget>
#include <map>
#include <memory>

#include "core/eternalos/overlay_style.h"
#include "core/eternalos/sb_client.h"
#include "evdev_pad.h"
#include "icons.h"
#include "model.h"

using namespace Fb;

// ---------------- sysbridge backend ----------------
class SysbridgeBackend : public Backend {
public:
    static QJsonObject call(const QString& cmd, QJsonObject args = {}, int timeoutMs = 4000) {
        args["v"] = 1; args["cmd"] = cmd;
        const std::string reply = EternalOS::SbRoundTrip(QJsonDocument(args).toJson(QJsonDocument::Compact).toStdString(), timeoutMs);
        return QJsonDocument::fromJson(QByteArray::fromStdString(reply)).object();
    }
    static QJsonObject res(const QJsonObject& r) { return r["result"].toObject(); }
    static QString err(const QJsonObject& r) { return r["ok"].toBool() ? QString() : r["error"].toString("unavailable"); }

    std::vector<Lang> languages() override {
        std::vector<Lang> o; for (auto v : res(call("firstboot.options"))["languages"].toArray()) { auto l = v.toObject(); o.push_back({l["id"].toInt(), l["name"].toString().toStdString(), l["english"].toString().toStdString()}); }
        if (o.empty()) o.push_back({1, "English", "English"});
        return o;
    }
    std::vector<Zone> zones() override {
        std::vector<Zone> o; for (auto v : res(call("firstboot.options"))["zones"].toArray()) { auto z = v.toObject(); o.push_back({z["zone"].toString().toStdString(), z["city"].toString().toStdString(), z["label"].toString().toStdString()}); }
        if (o.empty()) o.push_back({"UTC", "UTC", "UTC+0 · Universal"});
        return o;
    }
    bool wifiEnabled() override { return res(call("wifi.status"))["enabled"].toBool(true); }
    void wifiEnable() override { call("wifi.enable", {{"enabled", true}}, 8000); }
    std::vector<Net> scan() override {
        std::vector<Net> o; for (auto v : res(call("wifi.scan", {{"fresh", true}}, 15000))["networks"].toArray()) { auto n = v.toObject(); if (!n["ssid"].toString().isEmpty()) o.push_back({n["ssid"].toString().toStdString(), n["security"].toString().toStdString(), n["signal"].toInt()}); }
        std::sort(o.begin(), o.end(), [](const Net& a, const Net& b) { return a.signal > b.signal; });
        return o;
    }
    std::string connect(const Net& n, const std::string& pw) override {
        QJsonObject slot{{"slot", 1}, {"ssid", QString::fromStdString(n.ssid)}, {"security", QString::fromStdString(n.security)}, {"passphrase", QString::fromStdString(pw)}};
        if (auto e = err(call("wifi.slot_set", slot)); !e.isEmpty()) return e.toStdString();
        return err(call("wifi.connect", {{"slot", 1}}, 45000)).toStdString();
    }
    std::string detectZone() override { return res(call("firstboot.detect_zone", {}, 15000))["zone"].toString().toStdString(); }
    Files files() override {
        Files f; auto r = res(call("firstboot.files")); f.ready = r["ready"].toBool(); f.storage = r["storage"].toBool(true);
        for (auto v : r["items"].toArray()) { auto i = v.toObject(); f.items.push_back({i["id"].toString().toStdString(), i["mode"].toString().toStdString(), i["label"].toString().toStdString(), i["required"].toBool(), i["found"].toBool()}); }
        f.three = r["modes"].toObject()["3ds"].toObject()["ok"].toBool(true);
        for (auto v : r["homes"].toArray()) { auto h = v.toObject(); if (!h["enabled"].toBool(true)) f.off.push_back(h["label"].toString().toStdString()); }
        return f;
    }
    bool installed() override { return res(call("firstboot.status"))["installed"].toBool(); }
    bool startInstall() override { return err(call("firstboot.install")).isEmpty(); }
    InstallState install() override {
        InstallState s; auto r = res(call("firstboot.status")); auto p = r["progress"].toObject(); auto i = r["install"].toObject();
        s.running = !p.isEmpty(); s.pct = p["pct"].toInt(i["state"].toString() == "done" ? 100 : 0); s.label = p["label"].toString().toStdString();
        s.state = i["state"].toString().toStdString(); s.error = i["error"].toString().toStdString();
        if (r["installed"].toBool() && !s.running && s.state.empty()) { s.state = "done"; s.pct = 100; }   // finished before we looked (a restart in between)
        return s;
    }
    std::string complete(const std::string& l, const std::string& z, const std::string& st) override { return err(call("firstboot.complete", {{"language", QString::fromStdString(l)}, {"zone", QString::fromStdString(z)}, {"start", QString::fromStdString(st)}})).toStdString(); }
    std::string setCrashReports(const std::string& c) override { return err(call("settings.set", {{"key", "reports.auto"}, {"value", QString::fromStdString(c)}})).toStdString(); }
    void powerOff() override { call("power.off"); }
};

// ---------------- drawing ----------------
namespace {
using EternalOS::Style3ds;
QColor C(EternalOS::Rgba c) { return QColor(c.r, c.g, c.b, c.a); }
const QString kIconKey = QStringLiteral("currentColor");

void icon(QPainter& p, const std::string& id, QRectF r, const QColor& c) {
    for (const auto& i : kIcons) if (id == i.id) {
        QString s = QString::fromUtf8(i.svg); s.replace(kIconKey, c.name());
        QSvgRenderer svg(s.toUtf8()); if (svg.isValid()) svg.render(&p, r); return;
    }
}
void text(QPainter& p, const QString& t, QRectF r, int px, const QColor& c, int flags = Qt::AlignCenter, bool title = false, int weight = 400, bool wrap = false) {
    QFont f; f.setFamilies(QString::fromUtf8(title ? Style3ds().fontTitle : Style3ds().fontBody).split(QStringLiteral(", "))); f.setPixelSize(px); f.setWeight(static_cast<QFont::Weight>(weight));
    p.setFont(f); p.setPen(c);
    if (wrap) p.drawText(r, flags | Qt::TextWordWrap, t); else p.drawText(r, flags, QFontMetrics(f).elidedText(t, Qt::ElideRight, int(r.width())));
}
void pill(QPainter& p, QRectF r, double rad, const QColor& c) { p.setPen(Qt::NoPen); p.setBrush(c); p.drawRoundedRect(r, rad, rad); }
}  // namespace

class Screen : public QWidget {
public:
    enum Part { Top, Bottom, Both };
    Screen(Wizard& w, Part part, bool dark) : w_(w), part_(part), dark_(dark) { setFocusPolicy(Qt::StrongFocus); setAttribute(Qt::WA_AcceptTouchEvents, false); }
    void setDark(bool d) { dark_ = d; update(); }
    std::function<void()> onFirstPaint;

protected:
    void paintEvent(QPaintEvent*) override {
        QPainter p(this); p.setRenderHints(QPainter::Antialiasing | QPainter::TextAntialiasing | QPainter::SmoothPixmapTransform);
        const auto& pal = EternalOS::upstreamPalette(dark_); p.fillRect(rect(), C(pal.bg));
        const View v = w_.view(); const double dh = part_ == Both ? 480 : 240, dw = part_ == Bottom ? 320 : 400;
        sc_ = std::min(width() / dw, height() / dh); ox_ = (width() - dw * sc_) / 2; oy_ = (height() - dh * sc_) / 2;
        p.translate(ox_, oy_); p.scale(sc_, sc_);
        if (part_ != Bottom) { p.save(); p.setClipRect(QRectF(0, 0, 400, 240)); paintTop(p, v, pal); p.restore(); }
        if (part_ != Top) { p.save(); p.translate(part_ == Both ? 40 : 0, part_ == Both ? 240 : 0); p.setClipRect(QRectF(0, 0, 320, 240)); paintBottom(p, v, pal); p.restore(); }
        if (onFirstPaint) { auto f = std::move(onFirstPaint); onFirstPaint = nullptr; QTimer::singleShot(0, f); }
    }
    void keyPressEvent(QKeyEvent* e) override {
        switch (e->key()) {
        case Qt::Key_Up: w_.key(Key::Up); break; case Qt::Key_Down: w_.key(Key::Down); break; case Qt::Key_Left: w_.key(Key::Left); break; case Qt::Key_Right: w_.key(Key::Right); break;
        case Qt::Key_Return: case Qt::Key_Enter: w_.key(Key::A); break; case Qt::Key_Backspace: case Qt::Key_Escape: w_.key(Key::B); break; case Qt::Key_X: w_.key(Key::X); break;
        default: return;
        }
        refresh();
    }
    void mousePressEvent(QMouseEvent* e) override {
        if (part_ == Top) return;
        const double x = (e->position().x() - ox_) / sc_ - (part_ == Both ? 40 : 0), y = (e->position().y() - oy_) / sc_ - (part_ == Both ? 240 : 0);
        const View v = w_.view();
        for (const auto& t : v.tabs) { const QRectF r = tabRect(t, v); if (r.contains(x, y)) { w_.tab(t.key); refresh(); return; } }
        for (const auto& b : v.btns) if (QRectF(b.x, b.y, b.w, b.h).contains(x, y)) { w_.tap(b.i); refresh(); return; }
        if (!v.msg.empty()) { w_.tap(0); refresh(); }
    }
public:
    static void refresh();
    static std::vector<Screen*> all;

private:
    Wizard& w_; Part part_; bool dark_; double sc_ = 1, ox_ = 0, oy_ = 0;

    static QRectF tabRect(const Tab& t, const View& v) { const bool full = v.tabs.size() == 1 && t.pos == 'r'; return full ? QRectF(0, 214, 320, 26) : t.pos == 'l' ? QRectF(0, 216, 150, 24) : QRectF(170, 216, 150, 24); }

    void paintTop(QPainter& p, const View& v, const EternalOS::Palette& pal) {
        const QColor ink = C(pal.ink), soft = C(pal.inkSoft), icn = C(pal.icon), acc = C(pal.accentInk);
        // status bar: signal icon, step dots, time
        icon(p, "signal", {8, 0, 20, 20}, C(EternalOS::Rgb(0xB9A4F5)));
        text(p, QDateTime::currentDateTime().toString("M/d (ddd)  HH:mm"), {250, 0, 118, 20}, 12, soft, Qt::AlignRight | Qt::AlignVCenter, false, 500);
        icon(p, "full", {372, 0, 20, 20}, C(EternalOS::Rgb(0xB9A4F5)));
        if (v.step >= 0) for (int k = 0; k < v.steps; ++k) { p.setPen(Qt::NoPen); p.setBrush(k == v.step ? C(pal.violet) : k < v.step ? QColor(C(pal.icon).red(), C(pal.icon).green(), C(pal.icon).blue(), 150) : C(pal.surface3)); p.drawEllipse(QPointF(200 + (k - (v.steps - 1) / 2.0) * 11, 10), 3, 3); }
        if (v.top == View::Hero || v.top == View::Warn) {
            QRectF hero(17, 30, 366, 164); pill(p, hero, 14, C(pal.surface));
            QRadialGradient g(200, 30, 200); g.setColorAt(0, QColor(139, 92, 246, 56)); g.setColorAt(.6, Qt::transparent); p.setBrush(g); p.drawRoundedRect(hero, 14, 14);
            if (v.top == View::Hero) { icon(p, "mark", {150, 27, 100, 100}, ink); text(p, QString::fromStdString(v.title), {17, 128, 366, 30}, 24, ink, Qt::AlignCenter, true, 600); text(p, QString::fromStdString(v.body), {27, 158, 346, 18}, 12, soft); }
            else { icon(p, "warn", {178, 40, 44, 44}, acc); text(p, QString::fromStdString(v.title), {17, 92, 366, 30}, 24, ink, Qt::AlignCenter, true, 600); text(p, QString::fromStdString(v.body), {37, 124, 326, 56}, 12, soft, Qt::AlignHCenter | Qt::AlignTop, false, 400, true); }
            return;
        }
        // title row + dotted line + panel
        QFont tf; tf.setFamilies(QString::fromUtf8(Style3ds().fontTitle).split(QStringLiteral(", "))); tf.setPixelSize(20); tf.setWeight(QFont::DemiBold);
        const double tw = QFontMetrics(tf).horizontalAdvance(QString::fromStdString(v.title));
        icon(p, v.icon, {200 - (tw + 27) / 2, 28, 20, 20}, icn); text(p, QString::fromStdString(v.title), {200 - (tw + 27) / 2 + 27, 24, tw + 6, 28}, 20, ink, Qt::AlignLeft | Qt::AlignVCenter, true, 600);
        p.setPen(QPen(C(pal.line), 1)); p.drawLine(17, 58, 383, 58);
        const QRectF panel(17, 64, 366, 161); pill(p, panel, 12, C(pal.surface));
        if (v.top == View::Files) { double y = 72; for (const auto& r : v.rows) {
            if (r.header) { y += y > 80 ? 5 : 0; text(p, QString::fromStdString(r.text), {31, y, 60, 16}, 13, ink, Qt::AlignLeft | Qt::AlignVCenter, true, 600); text(p, QString::fromStdString(r.status), {64, y + 1, 120, 16}, 11, soft, Qt::AlignLeft | Qt::AlignVCenter); y += 17; }
            else { const QColor c = r.state == 0 ? icn : r.state == 1 ? ink : C(pal.inkDim); icon(p, r.state == 0 ? "ok" : r.state == 1 ? "no" : "dash", {39, y + 2.5, 14, 14}, c);
                text(p, QString::fromStdString(r.text), {59, y, 220, 19}, 12, ink, Qt::AlignLeft | Qt::AlignVCenter); text(p, QString::fromStdString(r.status), {270, y, 100, 19}, 11, r.state == 0 ? acc : r.state == 1 ? ink : soft, Qt::AlignRight | Qt::AlignVCenter, false, r.state == 2 ? 400 : 600); y += 19; } }
            return; }
        if (v.top == View::How) { double y = 76; for (size_t k = 0; k < v.how.size(); ++k) { const bool head = k == 0, note = k + 1 == v.how.size();
            const QString t = QString::fromStdString(v.how[k]); const QRectF r(31, y, 338, note ? 34 : 24); text(p, t, r, head ? 15 : note ? 11 : 13, head ? ink : note ? soft : ink, Qt::AlignLeft | Qt::AlignTop, head, head ? 600 : 400, true); y += head ? 24 : note ? 34 : (t.size() > 44 ? 34 : 22); } return; }
        // plain panel: body, body2 (bold), aside
        double y = 64 + 80.5 - (v.body2.empty() ? 0 : 30) - (v.aside.empty() ? 0 : 12);
        QRectF b(30, y - 30, 340, 60); text(p, QString::fromStdString(v.body), b, 15, ink, Qt::AlignCenter, false, 400, true);
        if (!v.body2.empty()) { const bool one = v.body2.find('\n') == std::string::npos; text(p, QString::fromStdString(v.body2), {30, y + 28, 340, one ? 26 : 40}, one ? 19 : 13, one ? ink : soft, Qt::AlignCenter, one, one ? 600 : 400, true); }
        if (!v.aside.empty()) text(p, QString::fromStdString(v.aside), {30, 186, 340, 22}, 13, soft, Qt::AlignCenter);
    }

    void paintBottom(QPainter& p, const View& v, const EternalOS::Palette& pal) {
        const QColor ink = C(pal.ink), soft = C(pal.inkSoft), dim = C(pal.inkDim), icn = C(pal.icon);
        if (!v.msg.empty()) text(p, QString::fromStdString(v.msg), {16, 36, 288, 140}, 16, ink, Qt::AlignCenter, false, 400, true);
        else {
            if (!v.label.empty()) text(p, QString::fromStdString(v.label), {0, v.btns.empty() ? 90 : 4, 320, 20}, v.btns.empty() ? 15 : 14, v.btns.empty() ? soft : ink, Qt::AlignCenter, true, 600);
            if (v.pages > 1) for (int k = 0; k < v.pages; ++k) { const double x = 160 + (k - (v.pages - 1) / 2.0) * 24 - 9; pill(p, {x, 6, 18, 18}, 9, k == v.page ? C(pal.violet) : C(pal.surface2)); text(p, QString::number(k + 1), {x, 6, 18, 18}, 11, k == v.page ? Qt::white : soft, Qt::AlignCenter, false, 600); }
            if (v.pct >= 0) { text(p, QString::fromStdString(v.label), {0, 78, 320, 20}, 16, ink, Qt::AlignCenter, true, 600); pill(p, {36, 104, 248, 14}, 7, C(pal.surface2)); pill(p, {36, 104, 248.0 * v.pct / 100, 14}, 7, C(pal.violet)); text(p, QString::number(v.pct) + "%", {0, 128, 320, 20}, 14, soft); }
            if (v.keyboard) { QRectF f(12, 2, 296, 28); pill(p, f, 10, C(pal.surface2)); text(p, QString::fromStdString(v.field), f.adjusted(12, 0, -12, 0), v.fieldEmpty ? 14 : 18, v.fieldEmpty ? dim : ink, Qt::AlignLeft | Qt::AlignVCenter); }
            for (const auto& b : v.btns) paintButton(p, b, b.i == v.focus, pal);
        }
        // tabs
        for (const auto& t : v.tabs) { const QRectF r = tabRect(t, v); const bool full = v.tabs.size() == 1 && t.pos == 'r'; const QColor tab = C(pal.tab), tink = C(pal.tabInk);
            QPainterPath pp; const double rad = 14; if (full) pp.addRoundedRect(r.adjusted(0, 0, 0, rad), rad, rad); else if (t.pos == 'l') pp.addRoundedRect(r.adjusted(-rad, 0, 0, rad), rad, rad); else pp.addRoundedRect(r.adjusted(0, 0, rad, rad), rad, rad);
            p.save(); p.setClipRect(r); p.fillPath(pp, tab); p.restore();
            const QString lab = QString::fromStdString(t.label); QFont f; f.setPixelSize(14); const double lw = QFontMetrics(f).horizontalAdvance(lab) + 22; const double x0 = r.center().x() - lw / 2;
            p.setPen(QPen(C(EternalOS::Rgb(0xB9A4F5)), 1.5)); p.setBrush(Qt::NoBrush); p.drawEllipse(QPointF(x0 + 8, r.center().y()), 8, 8); text(p, QString(QChar(t.key)), {x0, r.top() + 4, 16, 16}, 10, C(EternalOS::Rgb(0xB9A4F5)), Qt::AlignCenter, false, 700);
            text(p, lab, {x0 + 22, r.top(), lw, r.height()}, 14, tink, Qt::AlignLeft | Qt::AlignVCenter, false, 500); }
        (void)icn;
    }

    void paintButton(QPainter& p, const Button& b, bool focus, const EternalOS::Palette& pal) {
        const QRectF r(b.x, b.y, b.w, b.h); const QColor ink = C(pal.ink), soft = C(pal.inkSoft), dim = C(pal.inkDim), icn = C(pal.icon);
        QColor fill = C(pal.surface), tc = ink; double rad = 11; int fs = 14; bool title = false; int wt = 500;
        switch (b.kind) {
        case Kind::Primary: fill = b.dim ? C(pal.surface2) : C(pal.violet); tc = b.dim ? dim : C(pal.onViolet); rad = 14; fs = 19; title = true; wt = 600; break;
        case Kind::Opt: fill = b.chosen ? C(pal.violet) : C(pal.surface2); tc = b.chosen ? C(pal.onViolet) : soft; fs = 15; break;
        case Kind::Key: case Kind::KeyFn: fill = b.kind == Kind::Key ? C(pal.surface2) : C(pal.surface3); rad = 7; fs = b.kind == Kind::Key ? 15 : 12; break;
        case Kind::KeyGo: fill = C(pal.violet); tc = C(pal.onViolet); rad = 7; fs = 12; wt = 600; break;
        case Kind::Tile: rad = 12; break;
        default: break;
        }
        if (focus) { pill(p, r.adjusted(-4, -4, 4, 4), rad + 4, C(pal.focus)); pill(p, r.adjusted(-2, -2, 2, 2), rad + 2, C(pal.bg)); }
        pill(p, r, rad, fill);
        const QString t = QString::fromStdString(b.text);
        if (b.kind == Kind::Key || b.kind == Kind::KeyGo || (b.kind == Kind::KeyFn && (b.text == "space"))) { text(p, t, r, fs, tc, Qt::AlignCenter, false, wt); return; }
        if (b.kind == Kind::KeyFn) { icon(p, b.text, {r.center().x() - 8.5, r.center().y() - 8.5, 17, 17}, tc); return; }
        if (b.kind == Kind::Tile) { icon(p, b.icon, {r.center().x() - 12, r.top() + 8, 24, 24}, b.dim ? dim : icn); text(p, t, {r.left() + 4, r.top() + 34, r.width() - 8, 18}, 13, tc, Qt::AlignCenter, false, wt); return; }
        if (b.kind == Kind::Opt) { text(p, t, {r.left() + 14, r.top(), r.width() - 100, r.height()}, fs, tc, Qt::AlignLeft | Qt::AlignVCenter, false, b.chosen ? 600 : 500); text(p, QString::fromStdString(b.value), {r.right() - 130, r.top(), 116, r.height()}, 12, tc, Qt::AlignRight | Qt::AlignVCenter); return; }
        if (b.kind == Kind::Net) { icon(p, "wifi", {r.left() + 12, r.top() + 9, 18, 18}, icn); text(p, t, {r.left() + 39, r.top(), r.width() - 110, r.height()}, 15, tc, Qt::AlignLeft | Qt::AlignVCenter); text(p, QString::fromStdString(b.value), {r.right() - 60, r.top(), 48, r.height()}, 11, soft, Qt::AlignRight | Qt::AlignVCenter); if (!b.icon.empty()) icon(p, "lock", {r.right() - 80, r.top() + 10, 15, 15}, soft); return; }
        if (b.kind == Kind::Pill && !b.icon.empty()) { const QFont f; QFont ff; ff.setPixelSize(15); const double w = QFontMetrics(ff).horizontalAdvance(t) + 27; icon(p, b.icon, {r.center().x() - w / 2, r.center().y() - 9, 18, 18}, icn); text(p, t, {r.center().x() - w / 2 + 27, r.top(), w, r.height()}, 15, tc, Qt::AlignLeft | Qt::AlignVCenter, false, wt); (void)f; return; }
        if (b.kind == Kind::Primary && !b.icon.empty()) { QFont ff; ff.setPixelSize(19); const double w = QFontMetrics(ff).horizontalAdvance(t) + 28; icon(p, b.icon, {r.center().x() - w / 2, r.center().y() - 10, 20, 20}, b.dim ? dim : QColor(Qt::white)); text(p, t, {r.center().x() - w / 2 + 28, r.top(), w, r.height()}, fs, tc, Qt::AlignLeft | Qt::AlignVCenter, true, wt); return; }
        text(p, t, r, fs, tc, Qt::AlignCenter, title, wt);
    }
};
std::vector<Screen*> Screen::all;
void Screen::refresh() { for (auto* s : all) s->update(); }

int main(int argc, char** argv) {
    qputenv("QT_QPA_PLATFORM", qgetenv("QT_QPA_PLATFORM").isEmpty() ? QByteArray("wayland") : qgetenv("QT_QPA_PLATFORM"));
    QApplication app(argc, argv); QGuiApplication::setDesktopFileName("eternalos-firstboot");
    const QString m = app.arguments().value(1, "wizard"); const Mode mode = m == "install" ? Mode::Install : m == "missing" ? Mode::Missing : Mode::Wizard;
    SysbridgeBackend be;
    const bool dark = SysbridgeBackend::res(SysbridgeBackend::call("settings.get", {{"key", "ui.appearance"}}))["value"].toString("dark") != "light";
    Wizard wiz(be, mode);
    const auto screens = QGuiApplication::screens(); std::vector<std::unique_ptr<Screen>> wins;
    // first frame drawn: boot health marker (OTA mark_good, sysbridge/firstboot.py BootHealth) and the splash's fade request (the splash's own fade
    // otherwise waits for Azahar's log, which a setup screen never writes)
    auto first = [] { for (const char* n : {"/run/eternalos/firstboot-frame", "/run/eternalos/fade"}) { QFile f(n); f.open(QIODevice::WriteOnly); } };
    auto make = [&](Screen::Part part, const char* title, QScreen* on) {
        auto w = std::make_unique<Screen>(wiz, part, dark); w->setWindowTitle(title); Screen::all.push_back(w.get());
        if (on) { w->setScreen(on); w->setGeometry(on->geometry()); }
        w->showFullScreen(); return w;
    };
    if (screens.size() >= 2 || qEnvironmentVariableIsSet("ETERNALOS_TWO_WINDOWS")) {   // sway on two panels: one window each, placed by the sway rules on the title
        wins.push_back(make(Screen::Top, "top", nullptr)); wins.push_back(make(Screen::Bottom, "bottom", nullptr)); wins[0]->onFirstPaint = first;
    } else { wins.push_back(make(Screen::Both, "EternalOS setup", nullptr)); wins[0]->onFirstPaint = first; }
    wins.back()->setFocus();
    EvdevPad pad([&](Key k) { QMetaObject::invokeMethod(&app, [&, k] { wiz.key(k); Screen::refresh(); if (wiz.finished()) app.quit(); }, Qt::QueuedConnection); });
    QTimer t; t.setInterval(1000); QObject::connect(&t, &QTimer::timeout, [&] { wiz.tick(); Screen::refresh(); if (wiz.finished()) app.quit(); }); t.start();
    QTimer fin; fin.setInterval(100); QObject::connect(&fin, &QTimer::timeout, [&] { if (wiz.finished()) app.quit(); }); fin.start();
    return app.exec();
}
