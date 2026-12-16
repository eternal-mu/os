// ds-os: a small JSON reader for sysbridge replies that carry arrays (overlay.rows). Pure, host-tested; mini_json.h stays the flat-scalar one.
#pragma once
#include <cstdlib>
#include <optional>
#include <string>
#include <string_view>
#include <tuple>
#include <utility>
#include <vector>

namespace EternalOS {

struct JVal {
    enum class T { Null, Bool, Num, Str, Arr, Obj } t = T::Null;
    bool b = false;
    double n = 0;
    std::string s;
    std::vector<JVal> a;
    std::vector<std::string> keys; ///< object members, in order (kept apart from `vals`: std::vector<JVal> may hold the incomplete type)
    std::vector<JVal> vals;

    const JVal* Get(std::string_view key) const {
        for (size_t i = 0; i < keys.size(); ++i)
            if (keys[i] == key)
                return &vals[i];
        return nullptr;
    }
    std::string Str(std::string_view key, std::string def = {}) const {
        const JVal* v = Get(key);
        return v && v->t == T::Str ? v->s : def;
    }
    int Int(std::string_view key, int def = 0) const {
        const JVal* v = Get(key);
        return v && v->t == T::Num ? static_cast<int>(v->n) : def;
    }
    bool Bool(std::string_view key, bool def = false) const {
        const JVal* v = Get(key);
        return v && v->t == T::Bool ? v->b : def;
    }
};

namespace detail {
struct Parser {
    std::string_view in;
    size_t p = 0;
    int depth = 0;
    void Ws() {
        while (p < in.size() && (in[p] == ' ' || in[p] == '\t' || in[p] == '\n' || in[p] == '\r'))
            ++p;
    }
    static void Utf8(std::string& out, unsigned c) {
        if (c < 0x80) {
            out += static_cast<char>(c);
        } else if (c < 0x800) {
            out += static_cast<char>(0xC0 | (c >> 6));
            out += static_cast<char>(0x80 | (c & 0x3F));
        } else {
            out += static_cast<char>(0xE0 | (c >> 12));
            out += static_cast<char>(0x80 | ((c >> 6) & 0x3F));
            out += static_cast<char>(0x80 | (c & 0x3F));
        }
    }
    bool Str(std::string& out) {
        if (p >= in.size() || in[p] != '"')
            return false;
        for (++p; p < in.size(); ++p) {
            char c = in[p];
            if (c == '"') {
                ++p;
                return true;
            }
            if (c != '\\') {
                out += c;
                continue;
            }
            if (++p >= in.size())
                return false;
            switch (in[p]) {
            case 'n': out += '\n'; break;
            case 't': out += '\t'; break;
            case 'r': out += '\r'; break;
            case 'b': out += '\b'; break;
            case 'f': out += '\f'; break;
            case 'u': {
                if (p + 4 >= in.size())
                    return false;
                Utf8(out, static_cast<unsigned>(std::strtoul(std::string(in.substr(p + 1, 4)).c_str(), nullptr, 16)));
                p += 4;
                break;
            }
            default: out += in[p];
            }
        }
        return false;
    }
    bool Value(JVal& v) {
        Ws();
        if (p >= in.size() || ++depth > 32)
            return false;
        struct Leave {
            int& d;
            ~Leave() { --d; }
        } leave{depth};
        const char c = in[p];
        if (c == '"') {
            v.t = JVal::T::Str;
            return Str(v.s);
        }
        if (c == '{') {
            v.t = JVal::T::Obj;
            ++p;
            Ws();
            if (p < in.size() && in[p] == '}') {
                ++p;
                return true;
            }
            for (;;) {
                Ws();
                std::string k;
                JVal x;
                if (!Str(k))
                    return false;
                Ws();
                if (p >= in.size() || in[p++] != ':' || !Value(x))
                    return false;
                v.keys.push_back(std::move(k));
                v.vals.push_back(std::move(x));
                Ws();
                if (p < in.size() && in[p] == ',') {
                    ++p;
                    continue;
                }
                if (p < in.size() && in[p] == '}') {
                    ++p;
                    return true;
                }
                return false;
            }
        }
        if (c == '[') {
            v.t = JVal::T::Arr;
            ++p;
            Ws();
            if (p < in.size() && in[p] == ']') {
                ++p;
                return true;
            }
            for (;;) {
                JVal x;
                if (!Value(x))
                    return false;
                v.a.push_back(std::move(x));
                Ws();
                if (p < in.size() && in[p] == ',') {
                    ++p;
                    continue;
                }
                if (p < in.size() && in[p] == ']') {
                    ++p;
                    return true;
                }
                return false;
            }
        }
        for (const auto& [word, kind, val] : {std::tuple{"true", JVal::T::Bool, true}, {"false", JVal::T::Bool, false},
                                              {"null", JVal::T::Null, false}}) {
            const std::string_view w = word;
            if (in.substr(p, w.size()) == w) {
                v.t = kind;
                v.b = val;
                p += w.size();
                return true;
            }
        }
        char* end = nullptr;
        const std::string num(in.substr(p, 32));
        v.n = std::strtod(num.c_str(), &end);
        if (end == num.c_str())
            return false;
        v.t = JVal::T::Num;
        p += static_cast<size_t>(end - num.c_str());
        return true;
    }
};
} // namespace detail

/// Parses one JSON document; nullopt on any syntax error (callers treat that as "sysbridge unavailable").
inline std::optional<JVal> ParseJson(std::string_view text) {
    detail::Parser ps{text};
    JVal v;
    if (!ps.Value(v))
        return std::nullopt;
    ps.Ws();
    return ps.p == text.size() ? std::optional<JVal>(std::move(v)) : std::nullopt;
}

} // namespace EternalOS
