// ds-os quick overlay: the row model. Pure and portable (no Qt, no Azahar, no drawing): rows come from sysbridge's `overlay.rows`
// (built from the schema's `quick` flags), input goes in as button/touch events, and what the frontend must do comes out as Effects.
// A melonDS build reuses this file as is; only the drawing and the Effect executor are per-emulator.
#pragma once
#include <algorithm>
#include <cmath>
#include <map>
#include <optional>
#include <string>
#include <vector>
#include "core/eternalos/overlay_json.h"
#include "core/eternalos/states_cheats.h"

namespace EternalOS {

struct Choice {
    std::string value, label;
    bool disabled = false; ///< shown greyed, cannot be picked (a home whose files are missing)
};

struct Row {
    std::string id, kind, label, icon, help, src, key, cmd, arg, confirm;
    std::vector<std::string> keys, read;
    std::vector<Choice> choices;
    int min = 0, max = 0, steps = 5;
    bool restart = false; ///< a setting that only takes effect after the game restarts (row_extras.h puts "Restart game to apply" under it)
};

struct RowSet {
    std::vector<Row> rows;
    std::vector<std::string> reserved;
};

/// Parses a whole `overlay.rows` reply line (or just its result object). nullopt if it is not an ok reply with rows.
inline std::optional<RowSet> ParseRows(const std::string& reply) {
    auto doc = ParseJson(reply);
    if (!doc || doc->t != JVal::T::Obj)
        return std::nullopt;
    const JVal* res = doc->Get("result") ? doc->Get("result") : &*doc;
    if (doc->Get("ok") && !doc->Bool("ok"))
        return std::nullopt;
    const JVal* arr = res->Get("rows");
    if (!arr || arr->t != JVal::T::Arr)
        return std::nullopt;
    RowSet out;
    auto strs = [](const JVal* v) {
        std::vector<std::string> r;
        if (v && v->t == JVal::T::Arr)
            for (const auto& x : v->a)
                if (x.t == JVal::T::Str)
                    r.push_back(x.s);
        return r;
    };
    for (const auto& j : arr->a) {
        Row r;
        r.id = j.Str("id");
        r.kind = j.Str("kind");
        r.label = j.Str("label");
        r.icon = j.Str("icon");
        r.help = j.Str("help");
        r.src = j.Str("src");
        r.key = j.Str("key");
        r.cmd = j.Str("cmd");
        r.arg = j.Str("arg");
        r.confirm = j.Str("confirm");
        r.keys = strs(j.Get("keys"));
        r.read = strs(j.Get("read"));
        r.min = j.Int("min");
        r.max = j.Int("max");
        r.steps = std::max(2, j.Int("steps", 5));
        r.restart = j.Bool("restart");
        if (const JVal* ch = j.Get("choices"))
            for (const auto& c : ch->a)
                r.choices.push_back({c.Str("value"), c.Str("label"), c.Bool("disabled")});
        if (!r.id.empty())
            out.rows.push_back(std::move(r));
    }
    out.reserved = strs(res->Get("reserved_keys"));
    if (out.rows.empty())
        return std::nullopt;
    return out;
}

/// What the frontend has to do after an input. `json` is the value already JSON-encoded (true, 50, "fill").
struct Effect {
    enum class Type {
        SetKey,  ///< sysbridge settings.set {key, json}
        SbCmd,   ///< sysbridge command `cmd`; with `arg` non-empty it carries {arg: json}
        Native,  ///< the emulator frontend does it: id = resume | state.save | state.load | fast.forward | screenshot | home.return | switch.system (json = the home, arg "save" = save a state first)
        Close,   ///< close the overlay and resume the game
    } type;
    std::string key, json, cmd, arg, id;
    int slot = 0;
};

using Slot = StateSlot; ///< used, when ("Today 14:05", filled by the frontend), thumb (png path or "")

enum class Input { Up, Down, Left, Right, A, B };

class OverlayModel {
public:
    static constexpr int kSlots = kUserSlots;
    enum class Mode { Rows, Choice, Slots, Cheats, Modal };

    // ---- data in
    void SetRows(RowSet rs) {
        rows_ = std::move(rs.rows);
        page_ = sel_ = 0;
        mode_ = Mode::Rows;
    }
    /// Current value as the text of its JSON scalar ("true", "50", "fill"). Rows with src=cmd are stored under their row id.
    void SetValue(const std::string& key, const std::string& v) { values_[key] = v; }
    const std::map<std::string, std::string>& Values() const { return values_; }
    std::string Value(const std::string& key) const {
        auto it = values_.find(key);
        return it == values_.end() ? std::string() : it->second;
    }
    void SetSlots(const std::vector<Slot>& s) { slots_ = s; slots_.resize(kSlots); }
    const std::vector<Slot>& Slots() const { return slots_; }
    /// Why loading a state is not allowed right now (RetroAchievements hardcore); "" = allowed. Greys "Load state" with this text.
    void SetLoadBlock(const std::string& reason) { load_block_ = reason; }
    /// The game's cheats and why they cannot be used ("" = they can: RetroAchievements is off). A block closes an open cheat list.
    void SetCheats(const std::vector<CheatItem>& c, const std::string& blocked) {
        cheats_ = c;
        cheat_block_ = blocked;
        if (mode_ == Mode::Cheats && (!blocked.empty() || c.empty()))
            mode_ = Mode::Rows;
        sub_sel_ = mode_ == Mode::Cheats ? std::min(sub_sel_, std::max(0, static_cast<int>(c.size()) - 1)) : sub_sel_;
    }
    const std::vector<CheatItem>& Cheats() const { return cheats_; }
    /// First visible cheat when `lines` fit on screen: the selection stays in view, moving the window only when it has to.
    int CheatsTop(int lines) const {
        if (lines <= 0 || mode_ != Mode::Cheats)
            return 0;
        const int n = static_cast<int>(cheats_.size());
        return std::clamp(sub_sel_ - lines + 1, 0, std::max(0, n - lines));
    }

    // ---- structure
    const std::vector<Row>& Rows() const { return rows_; }
    static std::vector<std::pair<int, int>> Pages(int n) {
        std::vector<std::pair<int, int>> p;
        const int per = n == 6 ? 3 : 4; // as in the approved mockup
        for (int i = 0; i < n; i += per)
            p.emplace_back(i, std::min(n, i + per));
        return p;
    }
    int PageCount() const { return static_cast<int>(Pages(static_cast<int>(rows_.size())).size()); }
    int Page() const { return page_; }
    /// Row indices on the current page.
    std::vector<int> PageRows() const {
        const auto p = Pages(static_cast<int>(rows_.size()));
        std::vector<int> r;
        if (page_ < static_cast<int>(p.size()))
            for (int i = p[page_].first; i < p[page_].second; ++i)
                r.push_back(i);
        return r;
    }
    Mode GetMode() const { return mode_; }
    int Selected() const { return mode_ == Mode::Rows ? RowAt(sel_) : sub_sel_; } ///< row index (Rows) or option index (Choice/Slots)
    int Focus() const { return sel_; }                                        ///< position on the page
    const Row* Active() const { return sub_row_ >= 0 ? &rows_[sub_row_] : nullptr; } ///< the row whose choices/slots are open
    const std::string& ModalText() const { return modal_text_; }
    bool ModalCancellable() const { return modal_cancel_; }

    // ---- derived values for drawing
    /// 0 = Load state greyed because there is nothing to load.
    std::string Disabled(const Row& r) const {
        const bool any = std::any_of(slots_.begin(), slots_.end(), [](const Slot& s) { return s.used; });
        if (r.id == "state.load" && !load_block_.empty())
            return load_block_;
        if ((r.id == "state.load" || r.id == "state.delete") && !any)
            return "Choose Save state first.";
        if (r.kind == "cheats")
            return !cheat_block_.empty() ? cheat_block_ : cheats_.empty() ? "No cheats for this game." : std::string();
        return {};
    }
    int SliderValue(const Row& r) const { return std::atoi(Value(r.key).c_str()); }
    int FirstLevel(const Row& r) const { return r.min == 0 ? 0 : 1; }
    int LevelValue(const Row& r, int level) const {
        level = std::clamp(level, FirstLevel(r), r.steps);
        if (r.min == 0)
            return static_cast<int>(std::lround(static_cast<double>(r.max) * level / r.steps));
        return static_cast<int>(std::lround(r.min + static_cast<double>(r.max - r.min) * (level - 1) / (r.steps - 1)));
    }
    int Level(const Row& r) const {
        const int v = SliderValue(r);
        int best = FirstLevel(r);
        for (int l = FirstLevel(r); l <= r.steps; ++l)
            if (std::abs(LevelValue(r, l) - v) < std::abs(LevelValue(r, best) - v))
                best = l;
        return best;
    }
    /// The right-hand text of a row ("ON", "Fill", ...); empty for rows that show none.
    std::string ValueText(const Row& r) const {
        if (r.kind == "toggle")
            return Value(r.src == "setting" ? r.key : r.id) == "true" ? "ON" : "OFF";
        if (r.kind == "cheats") {
            if (!cheat_block_.empty() || cheats_.empty())
                return cheat_block_.empty() ? std::string() : "Off";
            const auto on = std::count_if(cheats_.begin(), cheats_.end(), [](const CheatItem& c) { return c.on; });
            return std::to_string(on) + " on";
        }
        if (r.kind == "choice") {
            const std::string cur = Value(r.keys.empty() ? r.key : r.keys[0]);
            for (const auto& c : r.choices)
                if (c.value == cur)
                    return c.label;
        }
        return {};
    }
    /// The explanation on the top screen for the focused row or open list.
    std::string Describe() const {
        if (mode_ == Mode::Modal)
            return "Paused";
        if (mode_ == Mode::Cheats && sub_sel_ >= 0 && sub_sel_ < static_cast<int>(cheats_.size()))
            return cheats_[sub_sel_].name + " \xC2\xB7 " + (cheats_[sub_sel_].on ? "On" : "Off");
        if (mode_ == Mode::Slots) {
            const auto& s = slots_[sub_sel_];
            return "State " + std::to_string(sub_sel_ + 1) + " \xC2\xB7 " + (s.used ? s.when : std::string("Empty"));
        }
        if (mode_ == Mode::Choice && sub_sel_ >= 0) {
            const Row& a = rows_[sub_row_];
            if (a.src == "switch" && sub_sel_ < static_cast<int>(a.choices.size()) && a.choices[sub_sel_].disabled)
                return "Add its files in EternalOS Connect to use it.";
            return a.help;
        }
        const int i = RowAt(sel_);
        if (i < 0)
            return {};
        const Row& r = rows_[i];
        if (const std::string d = Disabled(r); !d.empty())
            return d;
        return r.help;
    }

    // ---- input
    std::vector<Effect> Press(Input in) {
        switch (mode_) {
        case Mode::Modal: return PressModal(in);
        case Mode::Choice:
        case Mode::Slots: return PressSub(in);
        case Mode::Cheats: return PressCheats(in);
        default: return PressRows(in);
        }
    }
    /// A tap on row `i` (index into Rows()) : focus it and activate. `dir` = -1/+1 for a slider's minus/plus, 0 otherwise.
    std::vector<Effect> TapRow(int i, int dir = 0) {
        if (mode_ != Mode::Rows || i < 0 || i >= static_cast<int>(rows_.size()))
            return {};
        const auto pr = PageRows();
        const auto it = std::find(pr.begin(), pr.end(), i);
        if (it == pr.end())
            return {};
        sel_ = static_cast<int>(it - pr.begin());
        if (rows_[i].kind == "slider")
            return dir ? Nudge(rows_[i], dir) : std::vector<Effect>{};
        return Activate();
    }
    void TapPage(int p) {
        if (mode_ == Mode::Rows && p >= 0 && p < PageCount()) {
            page_ = p;
            sel_ = 0;
        }
    }
    /// A tap on option `i` of the open choice/slot list selects it (A or OK applies).
    void TapOption(int i) {
        if (mode_ == Mode::Choice || mode_ == Mode::Slots || mode_ == Mode::Cheats) {
            const int n = mode_ == Mode::Slots ? kSlots : mode_ == Mode::Cheats ? static_cast<int>(cheats_.size()) : static_cast<int>(rows_[sub_row_].choices.size());
            if (i >= 0 && i < n)
                sub_sel_ = i;
        }
    }
    /// Swaps the rows for a fresh set (the home list arrived after the overlay opened). Position is kept; ignored while a list or notice is open.
    void ReplaceRows(RowSet rs) {
        if (mode_ != Mode::Rows)
            return;
        rows_ = std::move(rs.rows);
        page_ = std::min(page_, std::max(0, PageCount() - 1));
        sel_ = std::min(sel_, std::max(0, static_cast<int>(PageRows().size()) - 1));
    }
    /// Opens the overlay fresh (first page, nothing open).
    void Reset() {
        page_ = sel_ = 0;
        mode_ = Mode::Rows;
        sub_row_ = -1;
    }

private:
    std::vector<Row> rows_;
    std::vector<Slot> slots_ = std::vector<Slot>(kSlots);
    std::vector<CheatItem> cheats_;
    std::string load_block_, cheat_block_;
    std::map<std::string, std::string> values_;
    Mode mode_ = Mode::Rows;
    int page_ = 0, sel_ = 0, sub_row_ = -1, sub_sel_ = 0;
    std::string modal_text_;
    bool modal_cancel_ = false;
    std::vector<Effect> modal_ok_;
    Mode modal_back_ = Mode::Rows;

    int RowAt(int pos) const {
        const auto pr = PageRows();
        return pos >= 0 && pos < static_cast<int>(pr.size()) ? pr[pos] : -1;
    }
    static std::string Num(int v) { return std::to_string(v); }

    std::vector<Effect> Nudge(const Row& r, int dir) {
        const int v = r.id == "audio.volume"
                          ? std::clamp(SliderValue(r) + dir * LevelValue(r, 1), r.min, r.max)
                          : LevelValue(r, Level(r) + dir);
        values_[r.key] = Num(v); // optimistic: the frontend confirms on its next read
        return {{Effect::Type::SetKey, r.key, Num(v), {}, {}, {}, 0}};
    }
    void Open(Mode m, int row, int sel) {
        mode_ = m;
        sub_row_ = row;
        sub_sel_ = sel;
    }
    /// `back` = where Cancel (B) returns to; OK returns to the rows unless there is nothing to do (a notice).
    void OpenModal(std::string text, bool cancel, std::vector<Effect> ok, Mode back = Mode::Rows) {
        modal_back_ = back;
        modal_text_ = std::move(text);
        modal_cancel_ = cancel;
        modal_ok_ = std::move(ok);
        mode_ = Mode::Modal;
    }
    std::vector<Effect> Activate() {
        const int i = RowAt(sel_);
        if (i < 0)
            return {};
        const Row& r = rows_[i];
        if (!Disabled(r).empty())
            return {};
        if (r.kind == "primary")
            return {{Effect::Type::Close, {}, {}, {}, {}, "resume", 0}};
        if (r.kind == "slider")
            return {};
        if (r.kind == "cheats") {
            Open(Mode::Cheats, i, 0);
            return {};
        }
        if (r.kind == "slots") {
            int first = 0;
            if (r.id == "state.load")
                while (first < kSlots - 1 && !slots_[first].used)
                    ++first;
            Open(Mode::Slots, i, first);
            return {};
        }
        if (r.kind == "choice") {
            int cur = 0;
            const std::string v = Value(r.keys.empty() ? r.key : r.keys[0]);
            for (size_t c = 0; c < r.choices.size(); ++c)
                if (r.choices[c].value == v)
                    cur = static_cast<int>(c);
            if (r.src == "switch") { // no current value: start on the first home that can be picked
                cur = 0;
                while (cur + 1 < static_cast<int>(r.choices.size()) && r.choices[cur].disabled)
                    ++cur;
            }
            Open(Mode::Choice, i, cur);
            return {};
        }
        std::vector<Effect> eff = Fire(r);
        if (r.kind == "action" && !r.confirm.empty()) {
            OpenModal(r.confirm, true, std::move(eff));
            return {};
        }
        return eff;
    }
    /// The effects of switching a toggle or running an action row.
    std::vector<Effect> Fire(const Row& r) {
        if (r.kind == "toggle") {
            const std::string key = r.src == "setting" ? r.key : r.id;
            const bool on = Value(key) != "true";
            values_[key] = on ? "true" : "false";
            const std::string js = on ? "true" : "false";
            if (r.src == "setting")
                return {{Effect::Type::SetKey, r.key, js, {}, {}, {}, 0}};
            if (r.src == "cmd")
                return {{Effect::Type::SbCmd, {}, js, r.cmd, r.arg, {}, 0}};
            return {{Effect::Type::Native, {}, js, {}, {}, r.id, 0}};
        }
        if (r.src == "cmd")
            return {{Effect::Type::SbCmd, {}, {}, r.cmd, {}, {}, 0}};
        // a native action that ends the session (Return to HOME) closes the overlay after the frontend has handled it
        return {{Effect::Type::Native, {}, {}, {}, {}, r.id, 0}};
    }
    std::vector<Effect> Accept() {
        const Row& r = rows_[sub_row_];
        if (mode_ == Mode::Choice) {
            const Choice& c = r.choices[sub_sel_];
            if (r.src == "switch") { // a greyed home does nothing; any other asks first, then the frontend (saves a state if arg == "save" and) switches
                if (c.disabled)
                    return {};
                OpenModal("Switch to " + c.label + "?\n" + r.confirm, true, {{Effect::Type::Native, {}, c.value, {}, r.arg, "switch.system", 0}}, Mode::Choice);
                return {};
            }
            std::vector<Effect> eff;
            for (const auto& k : r.keys.empty() ? std::vector<std::string>{r.key} : r.keys) {
                values_[k] = c.value;
                eff.push_back({Effect::Type::SetKey, k, "\"" + c.value + "\"", {}, {}, {}, 0});
            }
            mode_ = Mode::Rows;
            return eff;
        }
        const bool load = r.id == "state.load", del = r.id == "state.delete";
        const Slot& s = slots_[sub_sel_];
        Effect e{Effect::Type::Native, {}, {}, {}, {}, r.id, sub_sel_ + 1};
        if ((load || del) && !s.used) {
            OpenModal("Choose a state with a date.", false, {}, Mode::Slots);
            return {};
        }
        if (del) { // destructive: always asks, and the frontend deletes only this slot
            OpenModal("Delete state " + Num(sub_sel_ + 1) + "?\nThis cannot be undone.", true, {e}, Mode::Slots);
            return {};
        }
        if (s.used) {
            OpenModal(load ? "Load state " + Num(sub_sel_ + 1) + "?\nUnsaved progress will be lost."
                           : "Replace state " + Num(sub_sel_ + 1) + "?",
                      true, load ? std::vector<Effect>{e, {Effect::Type::Close, {}, {}, {}, {}, "resume", 0}} : std::vector<Effect>{e},
                      Mode::Slots);
            return {};
        }
        mode_ = Mode::Rows;
        return {e};
    }
    std::vector<Effect> PressModal(Input in) {
        if (in != Input::A && in != Input::B)
            return {};
        std::vector<Effect> ok;
        if (in == Input::A)
            ok = std::move(modal_ok_);
        const bool accepted = in == Input::A && !ok.empty();
        mode_ = accepted ? Mode::Rows : modal_back_;
        modal_ok_.clear();
        return ok;
    }
    /// Cheat list: up/down move, A switches the cheat live (the list stays open), B goes back.
    std::vector<Effect> PressCheats(Input in) {
        const int n = static_cast<int>(cheats_.size());
        if (n == 0 || !cheat_block_.empty()) {
            mode_ = Mode::Rows;
            return {};
        }
        if (in == Input::Up || in == Input::Down) {
            sub_sel_ = std::clamp(sub_sel_ + (in == Input::Down ? 1 : -1), 0, n - 1);
        } else if (in == Input::A) {
            CheatItem& c = cheats_[sub_sel_];
            c.on = !c.on; // optimistic, the frontend persists it
            return {{Effect::Type::Native, {}, c.on ? "true" : "false", {}, {}, "cheat.toggle", sub_sel_ + 1}};
        } else if (in == Input::B) {
            mode_ = Mode::Rows;
        }
        return {};
    }
    std::vector<Effect> PressSub(Input in) {
        const int n = mode_ == Mode::Slots ? kSlots : static_cast<int>(rows_[sub_row_].choices.size());
        if (in == Input::Up || in == Input::Down) {
            sub_sel_ = std::clamp(sub_sel_ + (in == Input::Down ? 1 : -1), 0, n - 1);
        } else if (in == Input::A) {
            return Accept();
        } else if (in == Input::B) {
            mode_ = Mode::Rows;
        }
        return {};
    }
    std::vector<Effect> PressRows(Input in) {
        const int i = RowAt(sel_);
        const int n = static_cast<int>(PageRows().size());
        switch (in) {
        case Input::A: return Activate();
        case Input::B: return {{Effect::Type::Close, {}, {}, {}, {}, "resume", 0}};
        case Input::Left:
        case Input::Right: {
            const int d = in == Input::Right ? 1 : -1;
            if (i >= 0 && rows_[i].kind == "slider")
                return Nudge(rows_[i], d);
            const int p = std::clamp(page_ + d, 0, PageCount() - 1);
            if (p != page_) {
                page_ = p;
                sel_ = 0;
            }
            return {};
        }
        case Input::Down:
            if (sel_ + 1 >= n && page_ < PageCount() - 1) {
                ++page_;
                sel_ = 0;
            } else {
                sel_ = std::min(n - 1, sel_ + 1);
            }
            return {};
        case Input::Up:
            if (sel_ == 0 && page_ > 0) {
                --page_;
                sel_ = static_cast<int>(PageRows().size()) - 1;
            } else {
                sel_ = std::max(0, sel_ - 1);
            }
            return {};
        }
        return {};
    }
};

} // namespace EternalOS
