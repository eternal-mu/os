// ds-os: the 3DS config service (CFG) answers the user's shared name, birthday and language live from sysbridge, and tells sysbridge when the user
// changes one in 3DS System Settings (docs/home-settings.md). Pure logic, header-only, host-tested by tests/azahar/cfg_live_test.cpp; the
// Azahar side is azahar/patches/0011-cfg-live.patch (a few lines in CFG::Module::GetConfigBlock and Interface::SetSystemConfig).
//
//   read  : sysbridge `homes.cfg` -> {"nickname","birthday":"M-D","lang_id"} with ONLY the fields the user set. A missing field, a refused or
//           missing sysbridge, or a malformed value leaves Azahar's own config block as it was (the file stays the fallback).
//   write : `homes.cfg_put` with just the field whose block the title changed, and only when the value really differs.
// Block ids and sizes match Service::CFG (cfg.h); the patch static_asserts them.
#pragma once
#include <cstdint>
#include <cstring>
#include <functional>
#include <mutex>
#include <optional>
#include <string>
#include <utility>

namespace EternalOS {

constexpr uint32_t kCfgUsernameBlock = 0x000A0000;
constexpr uint32_t kCfgBirthdayBlock = 0x000A0001;
constexpr uint32_t kCfgLanguageBlock = 0x000A0002;
constexpr uint32_t kCfgUsernameSize = 0x1C; ///< 10 UTF-16 units (20 bytes) + the ng-word fields Azahar keeps
constexpr size_t kCfgNameUnits = 10;
constexpr uint8_t kCfgMaxLanguageId = 11;

struct CfgLive {
    std::optional<std::u16string> name;
    std::optional<std::pair<uint8_t, uint8_t>> birthday; ///< month 1..12, day 1..31
    std::optional<uint8_t> language;                     ///< the 3DS SystemLanguage id, 0..11
    bool Any() const { return name || birthday || language; }
};

inline bool IsCfgLiveBlock(uint32_t id) {
    return id == kCfgUsernameBlock || id == kCfgBirthdayBlock || id == kCfgLanguageBlock;
}

namespace cfg_live_detail {

inline bool ValidName(const std::u16string& n) {
    if (n.empty() || n.size() > kCfgNameUnits)
        return false;
    for (size_t i = 0; i < n.size(); ++i) {
        const char16_t c = n[i];
        if (c < 0x20 || c == 0x7F)
            return false;
        if (c >= 0xD800 && c <= 0xDBFF) {
            if (i + 1 >= n.size() || n[i + 1] < 0xDC00 || n[i + 1] > 0xDFFF)
                return false;
            ++i;
        } else if (c >= 0xDC00 && c <= 0xDFFF) {
            return false;
        }
    }
    return true;
}

inline bool ValidBirthday(unsigned m, unsigned d) {
    return m >= 1 && m <= 12 && d >= 1 && d <= 31;
}

inline void SkipWs(const std::string& s, size_t& p) {
    while (p < s.size() && (s[p] == ' ' || s[p] == '\t' || s[p] == '\r' || s[p] == '\n'))
        ++p;
}

inline int Hex4(const std::string& s, size_t p) {
    if (p + 4 > s.size())
        return -1;
    int v = 0;
    for (size_t i = 0; i < 4; ++i) {
        const char c = s[p + i];
        v <<= 4;
        if (c >= '0' && c <= '9') v |= c - '0';
        else if (c >= 'a' && c <= 'f') v |= c - 'a' + 10;
        else if (c >= 'A' && c <= 'F') v |= c - 'A' + 10;
        else return -1;
    }
    return v;
}

inline void AppendCodePoint(std::u16string& out, uint32_t cp) {
    if (cp >= 0x10000) {
        cp -= 0x10000;
        out += static_cast<char16_t>(0xD800 + (cp >> 10));
        out += static_cast<char16_t>(0xDC00 + (cp & 0x3FF));
    } else {
        out += static_cast<char16_t>(cp);
    }
}

/// A JSON string at s[p] == '"' -> UTF-16 (\uXXXX escapes and raw UTF-8 both read). p moves past the closing quote. false on anything malformed.
inline bool ReadString(const std::string& s, size_t& p, std::u16string& out) {
    out.clear();
    if (p >= s.size() || s[p] != '"')
        return false;
    for (++p; p < s.size();) {
        const unsigned char c = static_cast<unsigned char>(s[p]);
        if (c == '"') {
            ++p;
            return true;
        }
        if (c == '\\') {
            if (p + 1 >= s.size())
                return false;
            const char e = s[p + 1];
            p += 2;
            switch (e) {
            case '"': out += u'"'; break;
            case '\\': out += u'\\'; break;
            case '/': out += u'/'; break;
            case 'b': out += u'\b'; break;
            case 'f': out += u'\f'; break;
            case 'n': out += u'\n'; break;
            case 'r': out += u'\r'; break;
            case 't': out += u'\t'; break;
            case 'u': {
                const int v = Hex4(s, p);
                if (v < 0)
                    return false;
                out += static_cast<char16_t>(v); // a surrogate pair arrives as two escapes: kept as units
                p += 4;
                break;
            }
            default: return false;
            }
        } else if (c < 0x80) {
            out += static_cast<char16_t>(c);
            ++p;
        } else {
            const int n = c >= 0xF0 ? 3 : c >= 0xE0 ? 2 : c >= 0xC0 ? 1 : -1;
            if (n < 0 || c > 0xF4 || p + static_cast<size_t>(n) >= s.size())
                return false;
            uint32_t cp = c & (0x3F >> n);
            for (int i = 1; i <= n; ++i) {
                const unsigned char cc = p + i < s.size() ? static_cast<unsigned char>(s[p + i]) : 0;
                if ((cc & 0xC0) != 0x80)
                    return false;
                cp = (cp << 6) | (cc & 0x3F);
            }
            if (cp > 0x10FFFF || (cp >= 0xD800 && cp <= 0xDFFF))
                return false;
            AppendCodePoint(out, cp);
            p += n + 1;
        }
    }
    return false;
}

inline bool SkipValue(const std::string& s, size_t& p, int depth = 0);

inline bool SkipContainer(const std::string& s, size_t& p, char open, char close, int depth) {
    if (depth > 8 || p >= s.size() || s[p] != open)
        return false;
    ++p;
    SkipWs(s, p);
    if (p < s.size() && s[p] == close) {
        ++p;
        return true;
    }
    for (;;) {
        SkipWs(s, p);
        if (open == '{') {
            std::u16string k;
            if (!ReadString(s, p, k))
                return false;
            SkipWs(s, p);
            if (p >= s.size() || s[p] != ':')
                return false;
            ++p;
        }
        if (!SkipValue(s, p, depth + 1))
            return false;
        SkipWs(s, p);
        if (p < s.size() && s[p] == ',') {
            ++p;
            continue;
        }
        if (p < s.size() && s[p] == close) {
            ++p;
            return true;
        }
        return false;
    }
}

inline bool SkipValue(const std::string& s, size_t& p, int depth) {
    SkipWs(s, p);
    if (p >= s.size())
        return false;
    if (s[p] == '"') {
        std::u16string tmp;
        return ReadString(s, p, tmp);
    }
    if (s[p] == '{')
        return SkipContainer(s, p, '{', '}', depth);
    if (s[p] == '[')
        return SkipContainer(s, p, '[', ']', depth);
    const size_t b = p;
    while (p < s.size() && s[p] != ',' && s[p] != '}' && s[p] != ']' && s[p] != ' ' && s[p] != '\n' && s[p] != '\r' && s[p] != '\t')
        ++p;
    return p > b;
}

/// Reads one {"nickname","birthday","lang_id"} object at s[p] == '{' into `out`; any other key is skipped, a value of the wrong kind or out of range is dropped alone.
inline bool ReadResult(const std::string& s, size_t& p, CfgLive& out) {
    if (p >= s.size() || s[p] != '{')
        return false;
    ++p;
    SkipWs(s, p);
    if (p < s.size() && s[p] == '}') {
        ++p;
        return true;
    }
    for (;;) {
        SkipWs(s, p);
        std::u16string key16;
        if (!ReadString(s, p, key16))
            return false;
        SkipWs(s, p);
        if (p >= s.size() || s[p] != ':')
            return false;
        ++p;
        SkipWs(s, p);
        std::string key;
        for (const char16_t c : key16) key += c < 0x80 ? static_cast<char>(c) : '?';
        if (p < s.size() && s[p] == '"' && (key == "nickname" || key == "birthday")) {
            std::u16string v;
            if (!ReadString(s, p, v))
                return false;
            if (key == "nickname") {
                if (ValidName(v)) out.name = v;
            } else {
                unsigned m = 0, d = 0;
                size_t i = 0;
                for (; i < v.size() && v[i] >= u'0' && v[i] <= u'9' && i < 3; ++i) m = m * 10 + (v[i] - u'0');
                const bool dash = i > 0 && i < v.size() && v[i] == u'-';
                size_t j = i + 1, digits = 0;
                for (; dash && j < v.size() && v[j] >= u'0' && v[j] <= u'9' && digits < 3; ++j, ++digits) d = d * 10 + (v[j] - u'0');
                if (dash && digits > 0 && j == v.size() && ValidBirthday(m, d))
                    out.birthday = std::make_pair(static_cast<uint8_t>(m), static_cast<uint8_t>(d));
            }
        } else if (p < s.size() && s[p] >= '0' && s[p] <= '9' && key == "lang_id") {
            unsigned v = 0;
            size_t digits = 0;
            for (; p < s.size() && s[p] >= '0' && s[p] <= '9' && digits < 4; ++p, ++digits) v = v * 10 + (s[p] - '0');
            if (v <= kCfgMaxLanguageId)
                out.language = static_cast<uint8_t>(v);
            if (p < s.size() && s[p] >= '0' && s[p] <= '9')
                return false;
        } else if (!SkipValue(s, p)) {
            return false;
        }
        SkipWs(s, p);
        if (p < s.size() && s[p] == ',') {
            ++p;
            continue;
        }
        if (p < s.size() && s[p] == '}') {
            ++p;
            return true;
        }
        return false;
    }
}

} // namespace cfg_live_detail

/// Parses sysbridge's reply to `homes.cfg`. `ok` (optional) says whether sysbridge answered {"ok":true}: false for an error reply, no reply or junk.
inline CfgLive ParseCfgLiveReply(const std::string& reply, bool* ok = nullptr) {
    using namespace cfg_live_detail;
    CfgLive out;
    bool is_ok = false, bad = false;
    size_t p = 0;
    SkipWs(reply, p);
    if (p < reply.size() && reply[p] == '{') {
        ++p;
        SkipWs(reply, p);
        for (; !bad && p < reply.size() && reply[p] != '}';) {
            std::u16string key16;
            if (!ReadString(reply, p, key16)) { bad = true; break; }
            SkipWs(reply, p);
            if (p >= reply.size() || reply[p] != ':') { bad = true; break; }
            ++p;
            SkipWs(reply, p);
            if (key16 == u"ok") {
                is_ok = reply.compare(p, 4, "true") == 0;
                bad = !SkipValue(reply, p);
            } else if (key16 == u"result" && p < reply.size() && reply[p] == '{') {
                CfgLive r;
                if (ReadResult(reply, p, r)) out = r;
                else bad = true;
            } else {
                bad = !SkipValue(reply, p);
            }
            SkipWs(reply, p);
            if (p < reply.size() && reply[p] == ',') { ++p; SkipWs(reply, p); }
        }
    } else {
        bad = true;
    }
    if (bad || !is_ok) {
        if (ok) *ok = false;
        return {};
    }
    if (ok) *ok = true;
    return out;
}

inline CfgLive ParseCfgLive(const std::string& reply) {
    return ParseCfgLiveReply(reply);
}

/// Overlays the live values on a config block read (`data` holds Azahar's own bytes). true when the block was changed. Other blocks, other sizes and
/// fields the user never set are left exactly as they are.
inline bool ApplyCfgLive(const CfgLive& live, uint32_t block_id, uint32_t size, void* data) {
    if (data == nullptr)
        return false;
    auto* b = static_cast<uint8_t*>(data);
    if (block_id == kCfgUsernameBlock && size == kCfgUsernameSize && live.name && cfg_live_detail::ValidName(*live.name)) {
        std::memset(b, 0, kCfgNameUnits * 2); // the ng-word fields after the name stay the file's
        for (size_t i = 0; i < live.name->size(); ++i) {
            b[2 * i] = static_cast<uint8_t>((*live.name)[i] & 0xFF);
            b[2 * i + 1] = static_cast<uint8_t>((*live.name)[i] >> 8);
        }
        return true;
    }
    if (block_id == kCfgBirthdayBlock && size == 2 && live.birthday) {
        b[0] = live.birthday->first;
        b[1] = live.birthday->second;
        return true;
    }
    if (block_id == kCfgLanguageBlock && size == 1 && live.language) {
        b[0] = *live.language;
        return true;
    }
    return false;
}

/// The `homes.cfg_put` line for a title's write of one config block, or "" when there is nothing to tell sysbridge: another block, a value the
/// 3DS would not hold, or no change from what the block held (`before`, as Azahar answered it).
inline std::string CfgPutLine(uint32_t block_id, const void* before, const void* after, uint32_t size) {
    using namespace cfg_live_detail;
    if (before == nullptr || after == nullptr)
        return {};
    const auto* o = static_cast<const uint8_t*>(before);
    const auto* n = static_cast<const uint8_t*>(after);
    static const char kHead[] = "{\"v\":1,\"cmd\":\"homes.cfg_put\",";
    if (block_id == kCfgUsernameBlock && size == kCfgUsernameSize) {
        if (std::memcmp(o, n, kCfgNameUnits * 2) == 0)
            return {};
        std::u16string name;
        for (size_t i = 0; i < kCfgNameUnits; ++i) {
            const char16_t c = static_cast<char16_t>(n[2 * i] | (n[2 * i + 1] << 8));
            if (c == 0)
                break;
            name += c;
        }
        if (!ValidName(name))
            return {};
        std::string line = std::string(kHead) + "\"nickname\":\"";
        for (const char16_t c : name) {
            if (c == u'"' || c == u'\\') {
                line += '\\';
                line += static_cast<char>(c);
            } else if (c >= 0x20 && c < 0x7F) {
                line += static_cast<char>(c);
            } else {
                static const char hex[] = "0123456789abcdef";
                line += "\\u";
                for (int s = 12; s >= 0; s -= 4) line += hex[(c >> s) & 0xF];
            }
        }
        return line + "\"}";
    }
    if (block_id == kCfgBirthdayBlock && size == 2) {
        if (std::memcmp(o, n, 2) == 0 || !ValidBirthday(n[0], n[1]))
            return {};
        return std::string(kHead) + "\"birthday\":\"" + std::to_string(n[0]) + "-" + std::to_string(n[1]) + "\"}";
    }
    if (block_id == kCfgLanguageBlock && size == 1) {
        if (o[0] == n[0] || n[0] > kCfgMaxLanguageId)
            return {};
        return std::string(kHead) + "\"lang_id\":" + std::to_string(n[0]) + "}";
    }
    return {};
}

/// The last `homes.cfg` answer, so a config read costs a socket round trip at most once a second, and a sysbridge that is down costs one try
/// every 5 s (the emulation thread is never stalled by it). A down or unreadable sysbridge answers nothing: Azahar's own config is used.
class CfgLiveCache {
public:
    static constexpr uint64_t kFreshMs = 1000;
    static constexpr uint64_t kRetryMs = 5000;

    CfgLive Get(uint64_t now_ms, const std::function<std::string()>& fetch) {
        std::lock_guard<std::mutex> lock(mutex_);
        if (have_ && now_ms >= at_ && now_ms - at_ < kFreshMs)
            return value_;
        if (down_ && now_ms >= down_at_ && now_ms - down_at_ < kRetryMs)
            return {};
        bool ok = false;
        CfgLive v = ParseCfgLiveReply(fetch(), &ok);
        if (ok) {
            value_ = v, have_ = true, at_ = now_ms, down_ = false;
            return value_;
        }
        value_ = {}, have_ = false, down_ = true, down_at_ = now_ms;
        return {};
    }

    /// After a put: the next read asks sysbridge at once.
    void Invalidate() {
        std::lock_guard<std::mutex> lock(mutex_);
        have_ = false;
        down_ = false;
    }

private:
    std::mutex mutex_;
    CfgLive value_;
    bool have_ = false, down_ = false;
    uint64_t at_ = 0, down_at_ = 0;
};

} // namespace EternalOS
