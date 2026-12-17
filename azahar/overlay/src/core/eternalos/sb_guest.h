// ds-os: the envelope a guest's sysbridge line travels in. A guest is code running inside an emulator (a 3DS title through eos:sb, a DS/DSi ROM through
// melonDS's mailbox); sysbridge refuses some requests from it (sysbridge/guestpolicy.py). The guest's text goes in as ONE JSON string, so nothing in it
// can add or change the "via" key. Header-only: melonDS carries the same file (melonds/build.sh copies core/eternalos).
#pragma once
#include <cstdio>
#include <string>

namespace EternalOS {

/// {"via":"<channel>","line":"<line, JSON-escaped>"}. `channel` is "3ds" or "ds".
inline std::string GuestEnvelope(const char* channel, const std::string& line) {
    std::string out = std::string("{\"via\":\"") + channel + "\",\"line\":\"";
    for (const char ch : line) {
        const unsigned char c = static_cast<unsigned char>(ch);
        if (c == '"' || c == '\\') {
            out += '\\';
            out += ch;
        } else if (c == '\n') {
            out += "\\n";
        } else if (c == '\r') {
            out += "\\r";
        } else if (c == '\t') {
            out += "\\t";
        } else if (c < 0x20) {
            char buf[8];
            std::snprintf(buf, sizeof(buf), "\\u%04x", c);
            out += buf;
        } else {
            out += ch;
        }
    }
    return out + "\"}";
}

} // namespace EternalOS
