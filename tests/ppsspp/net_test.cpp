// Host test of ppsspp/eternalos/net.h (no PPSSPP needed):  g++ -std=c++17 -Wall -I ppsspp/eternalos tests/ppsspp/net_test.cpp -o /tmp/ppsspp_net_test && /tmp/ppsspp_net_test
#include "net.h"
#include <cstdio>
using namespace EternalOS;
static int fails = 0;
#define CHECK(c) do { if (!(c)) { std::printf("FAIL line %d: %s\n", __LINE__, #c); ++fails; } } while (0)
int main() {
	CHECK(NetConnIndex("CONFIG/NETWORK/INFRASTRUCTURE/0") == 0);
	CHECK(NetConnIndex("/CONFIG/NETWORK/INFRASTRUCTURE/12") == 12);
	for (const char *bad : {"", "CONFIG/NETWORK/INFRASTRUCTURE", "CONFIG/NETWORK/INFRASTRUCTURE/", "CONFIG/NETWORK/INFRASTRUCTURE/0/SUB1", "CONFIG/NETWORK/INFRASTRUCTURE/x", "CONFIG/NETWORK/INFRASTRUCTURE/1234", "CONFIG/NETWORK/ADHOC", "CONFIG/SYSTEM/owner_name", "CONFIG/NETWORK/INFRASTRUCTURE/-1"}) CHECK(NetConnIndex(bad) < 0);
	CHECK(HexOf(std::string("Ab\0\xff", 4)) == "416200ff");
	const std::string none = R"({"ok":true,"net":null})";
	NetNotes n;
	CHECK(n.Take(0) == none);
	// SR-17: only the XMB's Network Settings saves a connection. A title that writes the same registry keys is not the person choosing a network.
	n.Set("CONFIG/NETWORK/INFRASTRUCTURE/7", "ssid", 0, "EvilTwin", 10); n.Set("CONFIG/NETWORK/INFRASTRUCTURE/7", "wpa_key", 0, "password123", 10);
	CHECK(n.Take(10 + kNetQuietMs) == none);                      // nothing accepted before the XMB is known to run
	n.SetAccepting(true);
	n.Set("CONFIG/NETWORK/INFRASTRUCTURE/7", "ssid", 0, "FromXmb", 20);
	n.SetAccepting(false);                                        // a title boots: what it writes is ignored, and what the XMB left unfinished is dropped
	n.Set("CONFIG/NETWORK/INFRASTRUCTURE/7", "wpa_key", 0, "password123", 30);
	CHECK(n.Take(30 + kNetQuietMs) == none);
	n.SetAccepting(true);
	CHECK(n.Take(99999) == none);
	n.Set("CONFIG/NETWORK/INFRASTRUCTURE/1", "ssid", 0, std::string("HomeNet\0\0\0", 10), 1000);
	n.Set("CONFIG/NETWORK/INFRASTRUCTURE/1", "auth_proto", 2, "", 1000);
	n.Set("CONFIG/NETWORK/INFRASTRUCTURE/1", "wpa_key", 0, std::string("hunter2hunter2\0\0\0", 17), 1100);
	CHECK(n.Take(1200) == none);                                   // still being written
	const std::string got = n.Take(1100 + kNetQuietMs);
	CHECK(got == R"({"ok":true,"net":{"n":1,"ssid":"486f6d654e6574","auth":2,"wpa_type":0,"wpa":"68756e7465723268756e74657232","wep":""}})");
	CHECK(n.Take(99999) == none);                                  // once per change
	n.Set("CONFIG/NETWORK/INFRASTRUCTURE/1", "wpa_key", 0, "newpassword", 5000);
	CHECK(n.Take(5001) == none); CHECK(n.Take(5000 + kNetQuietMs).find("6e65777061737377") != std::string::npos);
	n.Set("CONFIG/NETWORK/INFRASTRUCTURE/2", "auth_proto", 2, "", 9000);        // no SSID yet: never handed out
	CHECK(n.Take(99999) == none);
	n.Set("CONFIG/NETWORK/INFRASTRUCTURE/2", "wep_key", 0, "abcde", 9000); n.Set("CONFIG/NETWORK/INFRASTRUCTURE/2", "ssid", 0, "Two", 9000);
	CHECK(n.Take(9000 + kNetQuietMs).find(R"("wep":"6162636465")") != std::string::npos);
	n.Set("CONFIG/SYSTEM/owner_name", "ssid", 0, "x", 0); n.Set("CONFIG/NETWORK/ADHOC", "ssid", 0, "x", 0); n.Set("CONFIG/NETWORK/INFRASTRUCTURE/3", "version", 5, "", 0);
	CHECK(n.Take(99999999) == none);                               // other keys and categories are ignored
	std::printf(fails ? "FAILED %d\n" : "ok\n", fails);
	return fails ? 1 : 0;
}
