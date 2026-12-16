// ds-os: just enough JSON reading for sysbridge's one-line replies (flat scalar fields after "result"). Unit-tested on the host.
#pragma once
#include <cstdlib>
#include <optional>
#include <string>
#include <string_view>

namespace EternalOS {

/// The raw scalar after `"key":` (string without quotes, or number/true/false text). nullopt when the key is absent.
inline std::optional<std::string> Field(std::string_view json, std::string_view key) {
    const std::string needle = "\"" + std::string(key) + "\"";
    size_t p = json.find(needle);
    if (p == std::string_view::npos)
        return std::nullopt;
    p = json.find(':', p + needle.size());
    if (p == std::string_view::npos)
        return std::nullopt;
    ++p;
    while (p < json.size() && (json[p] == ' ' || json[p] == '\t'))
        ++p;
    if (p >= json.size())
        return std::nullopt;
    if (json[p] == '"') {
        std::string out;
        for (++p; p < json.size() && json[p] != '"'; ++p) {
            if (json[p] == '\\' && p + 1 < json.size())
                ++p;
            out += json[p];
        }
        return out;
    }
    size_t e = p;
    while (e < json.size() && json[e] != ',' && json[e] != '}' && json[e] != ' ')
        ++e;
    return std::string(json.substr(p, e - p));
}

} // namespace EternalOS
