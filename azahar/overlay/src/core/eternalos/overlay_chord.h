// ds-os quick overlay: the hotkey chord matcher. Pure and portable (no Qt, no Azahar): the frontend feeds it key tokens, it says
// whether the chord just fired and whether the key belongs to the overlay (and so must not reach the game).
//
// Tokens are lowercase key names: a keyboard key ("f12") or a controller button ("pad:guide"). A chord is tokens joined by '+'.
// `overlay.hotkey` is "default" (= the device profile's first reserved key) or a chord whose every token is one of the profile's
// reserved keys. A chord with any other token, or with a key the 3DS game sees, is refused: the overlay never steals a game key.
#pragma once
#include <algorithm>
#include <cctype>
#include <set>
#include <string>
#include <vector>

namespace EternalOS {

inline std::string LowerToken(std::string s) {
    for (char& c : s)
        c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    return s;
}

/// The keys a 3DS game (and HOME) sees, as keyboard letters/arrows and as controller button names. Never usable as a hotkey.
inline bool IsGameKey(const std::string& token) {
    static const std::set<std::string> game = {"a", "b", "x", "y", "up", "down", "left", "right", "l", "r", "zl", "zr", "start", "select", "home",
                                               "pad:a", "pad:b", "pad:x", "pad:y", "pad:up", "pad:down", "pad:left", "pad:right",
                                               "pad:l", "pad:r", "pad:zl", "pad:zr", "pad:start", "pad:select", "pad:home"};
    return game.count(LowerToken(token)) != 0;
}

struct ChordConfig {
    bool enabled = true;                  ///< overlay.enabled
    std::string hotkey = "default";       ///< overlay.hotkey
    std::vector<std::string> reserved;    ///< the device profile's reserved keys
};

/// The tokens of the active chord, or empty when there is none (not valid for this device).
inline std::vector<std::string> ResolveChord(const ChordConfig& c) {
    std::vector<std::string> res;
    for (const auto& r : c.reserved)
        if (!r.empty() && !IsGameKey(r))
            res.push_back(LowerToken(r));
    if (res.empty())
        return {};
    const std::string hk = LowerToken(c.hotkey);
    if (hk.empty() || hk == "default")
        return {res.front()};
    std::vector<std::string> out;
    size_t start = 0;
    for (;;) {
        const size_t plus = hk.find('+', start);
        const std::string tok = hk.substr(start, plus == std::string::npos ? std::string::npos : plus - start);
        if (tok.empty() || std::find(res.begin(), res.end(), tok) == res.end())
            return {};
        if (std::find(out.begin(), out.end(), tok) == out.end())
            out.push_back(tok);
        if (plus == std::string::npos)
            break;
        start = plus + 1;
    }
    return out;
}

class ChordMatcher {
public:
    enum class Result {
        Ignored,  ///< not ours (or the overlay is off): pass the key on
        Consumed, ///< a chord key: swallow it, nothing fires
        Fired,    ///< the chord was just completed
    };

    /// (Re-)reads the settings; call whenever sysbridge reports a change of overlay.enabled or overlay.hotkey.
    void Configure(const ChordConfig& c) {
        chord_ = c.enabled ? ResolveChord(c) : std::vector<std::string>{};
        held_.clear();
        latched_ = false;
    }
    const std::vector<std::string>& Chord() const { return chord_; }

    Result OnKey(const std::string& raw, bool pressed) {
        const std::string t = LowerToken(raw);
        if (std::find(chord_.begin(), chord_.end(), t) == chord_.end())
            return Result::Ignored;
        if (!pressed) {
            held_.erase(t);
            if (held_.size() < chord_.size())
                latched_ = false;
            return Result::Consumed;
        }
        held_.insert(t);
        if (held_.size() == chord_.size() && !latched_) {
            latched_ = true; // one fire per press of the whole chord; a held key does not repeat
            return Result::Fired;
        }
        return Result::Consumed;
    }

private:
    std::vector<std::string> chord_;
    std::set<std::string> held_;
    bool latched_ = false;
};

} // namespace EternalOS
