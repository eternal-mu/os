// Host-built test for the guest envelope (sb_guest.h): the one place a guest's line is marked as a guest's.
#include <cstdio>
#include <string>
#include "sb_guest.h"

static int fails = 0, runs = 0;
#define CHECK(c) do { ++runs; if (!(c)) { ++fails; std::printf("FAIL %s:%d  %s\n", __FILE__, __LINE__, #c); } } while (0)
using EternalOS::GuestEnvelope;

int main() {
    CHECK(GuestEnvelope("3ds", R"({"cmd":"ping"})") == R"({"via":"3ds","line":"{\"cmd\":\"ping\"}"})");
    CHECK(GuestEnvelope("ds", "x") == R"({"via":"ds","line":"x"})");
    CHECK(GuestEnvelope("ds", "") == R"({"via":"ds","line":""})");
    // a guest cannot break out of the string: quote, backslash, newline and every control byte are escaped
    const std::string evil = "{\"cmd\":\"ping\"}\",\"via\":\"native\",\"x\":\"";
    const std::string e = GuestEnvelope("3ds", evil);
    CHECK(e == R"({"via":"3ds","line":"{\"cmd\":\"ping\"}\",\"via\":\"native\",\"x\":\""})");
    CHECK(e.find('\n') == std::string::npos);
    CHECK(GuestEnvelope("ds", "a\nb\r\tc\\") == R"({"via":"ds","line":"a\nb\r\tc\\"})");
    CHECK(GuestEnvelope("ds", std::string("a\x01" "b\x1f", 4)) == R"({"via":"ds","line":"a\u0001b\u001f"})");
    CHECK(GuestEnvelope("ds", std::string("a\0b", 3)) == R"({"via":"ds","line":"a\u0000b"})");
    // exactly one JSON string value: after the opening of "line" every quote is escaped until the final one
    std::string all;
    for (int c = 1; c < 128; ++c) all += static_cast<char>(c);
    const std::string w = GuestEnvelope("3ds", all);
    CHECK(w.rfind(R"({"via":"3ds","line":")", 0) == 0 && w.substr(w.size() - 2) == "\"}");
    const std::string body = w.substr(21, w.size() - 23);
    bool esc = false, ok = true;
    for (char ch : body) {
        if (esc) esc = false;
        else if (ch == '\\') esc = true;
        else if (ch == '"' || static_cast<unsigned char>(ch) < 0x20) ok = false;
    }
    CHECK(ok && !esc);
    std::printf("sb_guest_test: %d checks, %d failed\n", runs, fails);
    return fails ? 1 : 0;
}
