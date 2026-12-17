// Host-built test for the live 3DS CFG answer (core/eternalos/cfg_live.h): the user's shared name, birthday and language answered from sysbridge's
// `homes.cfg`, and a System Settings change sent as `homes.cfg_put`. No Azahar needed.
#include <array>
#include <cstdio>
#include <cstring>
#include <string>
#include "cfg_live.h"

static int fails = 0, runs = 0;
#define CHECK(c) do { ++runs; if (!(c)) { ++fails; std::printf("FAIL %s:%d  %s\n", __FILE__, __LINE__, #c); } } while (0)
using namespace EternalOS;

static const char kAll[] = R"({"v":1,"id":1,"ok":true,"result":{"nickname":"Ada","birthday":"3-14","lang_id":2}})";

static std::array<uint8_t, 0x1C> NameBlock(const std::u16string& n, uint8_t tail = 0xEE) {
    std::array<uint8_t, 0x1C> b{};
    for (size_t i = 0; i < n.size(); ++i) { b[2 * i] = n[i] & 0xFF; b[2 * i + 1] = n[i] >> 8; }
    for (size_t i = 20; i < 0x1C; ++i) b[i] = tail;
    return b;
}

int main() {
    // ---- parse the reply
    {
        const CfgLive l = ParseCfgLive(kAll);
        CHECK(l.name && *l.name == u"Ada");
        CHECK(l.birthday && l.birthday->first == 3 && l.birthday->second == 14);
        CHECK(l.language && *l.language == 2);
    }
    CHECK(!ParseCfgLive(R"({"v":1,"ok":true,"result":{}})").Any());                              // the user set nothing
    CHECK(!ParseCfgLive(R"({"v":1,"ok":false,"error":"unavailable"})").Any());                     // sysbridge not up
    CHECK(!ParseCfgLive("").Any());
    CHECK(!ParseCfgLive("garbage").Any());
    CHECK(ParseCfgLive(R"({"ok":true,"result":{"nickname":"Ada","birthday":"3-14","lang_id":2}})").Any());  // "v" is optional
    {   // only one field
        const CfgLive l = ParseCfgLive(R"({"v":1,"ok":true,"result":{"lang_id":0}})");
        CHECK(!l.name && !l.birthday && l.language && *l.language == 0);
    }
    {   // JSON \u escapes (json.dumps default), a surrogate pair and an escaped quote
        const CfgLive l = ParseCfgLive(R"({"ok":true,"result":{"nickname":"\u00e9\ud83d\ude00\"x"}})");
        CHECK(l.name && *l.name == std::u16string(u"é\U0001F600\"x"));
    }
    {   // raw UTF-8 bytes too (a client that does not escape)
        const CfgLive l = ParseCfgLive("{\"ok\":true,\"result\":{\"nickname\":\"\xC3\xA9\xF0\x9F\x98\x80\"}}");
        CHECK(l.name && *l.name == std::u16string(u"é\U0001F600"));
    }
    // bad values are dropped alone, never half-applied
    CHECK(!ParseCfgLive(R"({"ok":true,"result":{"nickname":"abcdefghijk"}})").name);              // 11 units: the block holds 10
    CHECK(!ParseCfgLive(R"({"ok":true,"result":{"nickname":""}})").name);
    CHECK(!ParseCfgLive(R"({"ok":true,"result":{"nickname":"\ud83d"}})").name);                    // a lone surrogate
    CHECK(!ParseCfgLive(R"({"ok":true,"result":{"birthday":"13-1"}})").birthday);
    CHECK(!ParseCfgLive(R"({"ok":true,"result":{"birthday":"0-5"}})").birthday);
    CHECK(!ParseCfgLive(R"({"ok":true,"result":{"birthday":"3-32"}})").birthday);
    CHECK(!ParseCfgLive(R"({"ok":true,"result":{"birthday":"x"}})").birthday);
    CHECK(!ParseCfgLive(R"({"ok":true,"result":{"lang_id":12}})").language);
    CHECK(!ParseCfgLive(R"({"ok":true,"result":{"lang_id":-1}})").language);
    CHECK(!ParseCfgLive(R"({"ok":true,"result":{"lang_id":"fr"}})").language);
    {   // a name that carries a look-alike key must not be read as a field
        const CfgLive l = ParseCfgLive(R"({"ok":true,"result":{"nickname":"\"lang_id\": 3"}})");
        CHECK(!l.language);
    }
    CHECK(kCfgUsernameBlock == 0x000A0000 && kCfgBirthdayBlock == 0x000A0001 && kCfgLanguageBlock == 0x000A0002);

    // ---- overlay the live values on a config block read
    {
        const CfgLive l = ParseCfgLive(kAll);
        auto nb = NameBlock(u"Old");
        CHECK(ApplyCfgLive(l, kCfgUsernameBlock, 0x1C, nb.data()));
        CHECK(nb[0] == 'A' && nb[1] == 0 && nb[2] == 'd' && nb[4] == 'a' && nb[6] == 0 && nb[7] == 0 && nb[18] == 0);   // zero padded
        CHECK(nb[20] == 0xEE && nb[27] == 0xEE);                                                      // the rest of the block is the file's
        uint8_t bd[2] = {1, 1};
        CHECK(ApplyCfgLive(l, kCfgBirthdayBlock, 2, bd) && bd[0] == 3 && bd[1] == 14);
        uint8_t lg = 1;
        CHECK(ApplyCfgLive(l, kCfgLanguageBlock, 1, &lg) && lg == 2);
    }
    {   // not shared fields stay the file's
        const CfgLive l = ParseCfgLive(R"({"ok":true,"result":{"lang_id":4}})");
        auto nb = NameBlock(u"Old");
        const auto before = nb;
        CHECK(!ApplyCfgLive(l, kCfgUsernameBlock, 0x1C, nb.data()) && nb == before);
        uint8_t bd[2] = {5, 6};
        CHECK(!ApplyCfgLive(l, kCfgBirthdayBlock, 2, bd) && bd[0] == 5 && bd[1] == 6);
        uint8_t lg = 1;
        CHECK(ApplyCfgLive(l, kCfgLanguageBlock, 1, &lg) && lg == 4);
    }
    {   // another block, or a read of another size, is never touched
        const CfgLive l = ParseCfgLive(kAll);
        uint8_t buf[0x30]; std::memset(buf, 0x55, sizeof(buf));
        CHECK(!ApplyCfgLive(l, 0x00050005, 4, buf) && buf[0] == 0x55);
        CHECK(!ApplyCfgLive(l, kCfgUsernameBlock, 0x10, buf) && buf[0] == 0x55);
        CHECK(!ApplyCfgLive(l, kCfgUsernameBlock, 0x30, buf) && buf[0] == 0x55);
        CHECK(!ApplyCfgLive(l, kCfgBirthdayBlock, 1, buf) && buf[0] == 0x55);
        CHECK(!ApplyCfgLive(l, kCfgLanguageBlock, 2, buf) && buf[0] == 0x55);
        CHECK(!ApplyCfgLive(l, kCfgLanguageBlock, 1, nullptr));
        CHECK(!ApplyCfgLive(CfgLive{}, kCfgLanguageBlock, 1, buf) && buf[0] == 0x55);
    }
    CHECK(IsCfgLiveBlock(kCfgUsernameBlock) && IsCfgLiveBlock(kCfgBirthdayBlock) && IsCfgLiveBlock(kCfgLanguageBlock) && !IsCfgLiveBlock(0x00050005));

    // ---- a System Settings write -> the one line for the store
    {
        const auto o = NameBlock(u"Old"), n = NameBlock(u"Adaé");
        CHECK(CfgPutLine(kCfgUsernameBlock, o.data(), n.data(), 0x1C) == std::string("{\"v\":1,\"cmd\":\"homes.cfg_put\",\"nickname\":\"Ada\\u00e9\"}"));
        const auto same = NameBlock(u"Old", 0x11);                                                    // only the tail differs: not a name change
        CHECK(CfgPutLine(kCfgUsernameBlock, o.data(), same.data(), 0x1C).empty());
        const auto emoji = NameBlock(u"\U0001F600");
        CHECK(CfgPutLine(kCfgUsernameBlock, o.data(), emoji.data(), 0x1C) == std::string("{\"v\":1,\"cmd\":\"homes.cfg_put\",\"nickname\":\"\\ud83d\\ude00\"}"));
        const auto quote = NameBlock(u"a\"b\\c");
        CHECK(CfgPutLine(kCfgUsernameBlock, o.data(), quote.data(), 0x1C) == R"({"v":1,"cmd":"homes.cfg_put","nickname":"a\"b\\c"})");
        const auto empty = NameBlock(u"");
        CHECK(CfgPutLine(kCfgUsernameBlock, o.data(), empty.data(), 0x1C).empty());                   // never an empty name
        auto lone = NameBlock(u"x"); lone[2] = 0x3D; lone[3] = 0xD8;                                  // a lone high surrogate
        CHECK(CfgPutLine(kCfgUsernameBlock, o.data(), lone.data(), 0x1C).empty());
        auto ctl = NameBlock(u"x"); ctl[2] = 0x07;                                                    // a control character
        CHECK(CfgPutLine(kCfgUsernameBlock, o.data(), ctl.data(), 0x1C).empty());
        auto full = NameBlock(u"abcdefghij");                                                         // exactly 10 units: no terminator in the block
        CHECK(CfgPutLine(kCfgUsernameBlock, o.data(), full.data(), 0x1C) == R"({"v":1,"cmd":"homes.cfg_put","nickname":"abcdefghij"})");
    }
    {
        const uint8_t o[2] = {1, 1}, n[2] = {12, 31}, bad[2] = {13, 1}, zero[2] = {0, 0};
        CHECK(CfgPutLine(kCfgBirthdayBlock, o, n, 2) == R"({"v":1,"cmd":"homes.cfg_put","birthday":"12-31"})");
        CHECK(CfgPutLine(kCfgBirthdayBlock, o, o, 2).empty());
        CHECK(CfgPutLine(kCfgBirthdayBlock, o, bad, 2).empty());
        CHECK(CfgPutLine(kCfgBirthdayBlock, o, zero, 2).empty());
        const uint8_t o2 = 1, n2 = 5, junk = 12;
        CHECK(CfgPutLine(kCfgLanguageBlock, &o2, &n2, 1) == R"({"v":1,"cmd":"homes.cfg_put","lang_id":5})");
        CHECK(CfgPutLine(kCfgLanguageBlock, &o2, &o2, 1).empty());
        CHECK(CfgPutLine(kCfgLanguageBlock, &o2, &junk, 1).empty());
        CHECK(CfgPutLine(0x00050005, &o2, &n2, 1).empty());                                          // any other block: nothing is sent
        CHECK(CfgPutLine(kCfgLanguageBlock, &o2, &n2, 2).empty());                                   // a size that is not the block's
        CHECK(CfgPutLine(kCfgLanguageBlock, nullptr, &n2, 1).empty());
    }

    // ---- the cache: one round trip a second, a quiet backoff when sysbridge is down
    {
        CfgLiveCache c; int calls = 0; std::string reply = kAll;
        auto fetch = [&] { ++calls; return reply; };
        CHECK(c.Get(1000, fetch).Any() && calls == 1);
        CHECK(c.Get(1500, fetch).Any() && calls == 1);                                                // fresh: no round trip
        CHECK(c.Get(2100, fetch).Any() && calls == 2);                                                // a second old: asked again
        reply = R"({"v":1,"ok":true,"result":{"lang_id":3}})";
        c.Invalidate();                                                                               // after a put, the next read asks at once
        const CfgLive l = c.Get(2200, fetch);
        CHECK(calls == 3 && !l.name && l.language && *l.language == 3);
    }
    {
        CfgLiveCache c; int calls = 0;
        auto down = [&] { ++calls; return std::string(R"({"v":1,"ok":false,"error":"unavailable"})"); };
        CHECK(!c.Get(1000, down).Any() && calls == 1);                                                // falls back to Azahar's own config
        CHECK(!c.Get(3000, down).Any() && calls == 1);                                                // not asked again for 5 s: the emulation thread is not stalled
        CHECK(!c.Get(6100, down).Any() && calls == 2);
        auto up = [&] { ++calls; return std::string(kAll); };
        CHECK(c.Get(12000, up).Any() && calls == 3);                                                  // sysbridge came up: answered live from then on
        auto down2 = [&] { ++calls; return std::string(); };
        CHECK(!c.Get(13200, down2).Any() && calls == 4);                                              // and goes away again: back to the file, no stale answer
        CHECK(!c.Get(13300, up).Any() && calls == 4);
    }
    {   // a clock that goes backwards is not a reason to keep an old answer or to ask every call
        CfgLiveCache c; int calls = 0;
        auto up = [&] { ++calls; return std::string(kAll); };
        c.Get(10000, up); c.Get(5000, up);
        CHECK(calls == 2);
    }

    std::printf("cfg_live_test: %d checks, %d failed\n", runs, fails);
    return fails ? 1 : 0;
}
